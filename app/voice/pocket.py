"""Pocket TTS, run directly in onnxruntime.

Running the loop here rather than through a packaged engine gives three things:

* A character's whole recording shapes the voice. The published encoder keeps only
  the first 1.04 seconds of whatever it is given, far too little to hold an
  identity, so voices are prepared offline with a repaired one (`tools/voice`).
* Sound comes out after a few frames instead of after the whole sentence.
* The randomness is fixed per character, which steadies the voice further.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Iterator

import numpy as np

SAMPLE_RATE = 24_000
FRAME = 1920  # samples per step: 80 ms
_LATENT = 32
_WIDTH = 1024
_SLOTS = 1000  # the model's memory: voice, text and speech share it
_STEPS = 4
_TEMPERATURE = 0.7
_END_LOGIT = -4.0
_FRAMES_AFTER_END = 3
_FIRST_PIECE, _PIECE = 4, 6

_DTYPES = {"tensor(float)": np.float32, "tensor(int64)": np.int64, "tensor(bool)": np.bool_}


class Pocket:
    def __init__(self, folder: Path, threads: int) -> None:
        import onnxruntime as ort

        def load(name: str, threads: int):
            options = ort.SessionOptions()
            options.intra_op_num_threads = threads
            options.inter_op_num_threads = 1
            return ort.InferenceSession(
                str(folder / name), options, providers=["CPUExecutionProvider"]
            )

        self._value = ort.OrtValue.ortvalue_from_numpy
        self._speech = load("lm_main.int8.onnx", threads)
        self._decoder = load("decoder.int8.onnx", threads)
        # Tiny models: handing work to other threads costs more than it saves.
        self._flow = load("lm_flow.int8.onnx", 1)
        self._words = load("text_conditioner.onnx", 1)
        self._speech_out = [o.name for o in self._speech.get_outputs()]
        self._decoder_out = [o.name for o in self._decoder.get_outputs()]
        self._tokenizer = _Tokenizer(
            json.loads((folder / "vocab.json").read_text("utf-8")),
            json.loads((folder / "token_scores.json").read_text("utf-8")),
        )

    def speak(
        self,
        voice: np.ndarray,
        text: str,
        seed: int,
        base: np.ndarray | None = None,
        hold: float = 0.0,
    ) -> Iterator[np.ndarray]:
        """Yields pieces of audio. `voice` is [frames, 1024] from the voice encoder.

        With `hold` above 0 the line is read twice in step, once in `voice` and once
        in `base`, and every frame is drawn from a blend of the two. That keeps a
        shouting character recognisable, for about half as much work again.
        """
        random = np.random.default_rng(seed)
        tokens = np.array([self._tokenizer(text)], np.int64)
        words = self._words.run(None, {"token_ids": tokens})[0]
        no_text = np.zeros((1, 0, _WIDTH), np.float32)
        no_sound = np.zeros((1, 0, _LATENT), np.float32)

        readings = [(1.0 - hold, voice)]
        if base is not None and hold > 0:
            readings.append((hold, base))
        shares = [share for share, _ in readings]
        memories = []
        for _, prompt in readings:
            memory = self._blank(self._speech, ("sequence", "text_embeddings"))
            _, _, memory = self._step(memory, no_sound, prompt[None].astype(np.float32))
            _, _, memory = self._step(memory, no_sound, words)
            memories.append(memory)
        sound = self._blank(self._decoder, ("latent",))

        room = _SLOTS - max(len(prompt) for _, prompt in readings) - words.shape[1] - 2
        longest = min(room, 40 + 12 * tokens.shape[1])  # a runaway voice stops here
        frame = np.full((1, 1, _LATENT), np.nan, np.float32)  # "nothing said yet"
        waiting: list[np.ndarray] = []
        size, last = _FIRST_PIECE, None
        for index in range(longest):
            shape, end = np.zeros((1, _WIDTH), np.float32), 0.0
            for i, share in enumerate(shares):
                part, ending, memories[i] = self._step(memories[i], frame, no_text)
                shape += share * part
                end += share * ending
            if last is None and end > _END_LOGIT:
                last = index + _FRAMES_AFTER_END
            noise = random.standard_normal((1, _LATENT)) * _TEMPERATURE**0.5
            latent = self._draw(shape, noise.astype(np.float32))
            frame = latent[None]
            waiting.append(latent)
            finished = last is not None and index >= last
            if len(waiting) >= size or finished or index == longest - 1:
                audio, sound = self._decode(sound, np.concatenate(waiting)[None])
                waiting, size = [], _PIECE
                yield audio
            if finished:
                return

    def _blank(self, session, skip: tuple[str, ...]) -> dict:
        blank = {}
        for entry in session.get_inputs():
            if entry.name in skip:
                continue
            shape = [size if isinstance(size, int) else 0 for size in entry.shape]
            dtype = _DTYPES[entry.type]
            make = np.ones if dtype is np.bool_ else np.zeros
            blank[entry.name] = self._value(make(shape, dtype))
        return blank

    def _step(self, memory: dict, sequence: np.ndarray, text: np.ndarray):
        out = self._speech.run_with_ort_values(
            self._speech_out,
            {"sequence": self._value(sequence), "text_embeddings": self._value(text), **memory},
        )
        return out[0].numpy(), float(out[1].numpy()[0, 0]), dict(zip(memory, out[2:]))

    def _draw(self, shape: np.ndarray, latent: np.ndarray) -> np.ndarray:
        for step in range(_STEPS):
            begin = np.full((1, 1), step / _STEPS, np.float32)
            end = np.full((1, 1), (step + 1) / _STEPS, np.float32)
            moved = self._flow.run(None, {"c": shape, "s": begin, "t": end, "x": latent})[0]
            latent = latent + moved / _STEPS
        return latent

    def _decode(self, sound: dict, latents: np.ndarray):
        out = self._decoder.run_with_ort_values(
            self._decoder_out, {"latent": self._value(latents), **sound}
        )
        return out[0].numpy()[0, 0], dict(zip(sound, out[1:]))


class _Tokenizer:
    """SentencePiece unigram: the split of the text with the best total score."""

    _SPACE = "\u2581"
    _UNKNOWN = -20.0

    def __init__(self, vocabulary: dict[str, int], scores: dict[str, float]) -> None:
        self._ids = vocabulary
        self._scores = scores
        self._longest = max(map(len, vocabulary))

    def __call__(self, text: str) -> list[int]:
        text = self._SPACE + " ".join(text.split()).replace(" ", self._SPACE)
        best: list[tuple[float, int, list[int]]] = [(0.0, 0, [])]
        for end in range(1, len(text) + 1):
            single = text[end - 1]
            options = [
                (
                    best[end - 1][0] + self._UNKNOWN,
                    end - 1,
                    [self._ids[f"<0x{byte:02X}>"] for byte in single.encode()],
                )
            ]
            for start in range(max(0, end - self._longest), end):
                piece = text[start:end]
                if piece in self._ids:
                    score = best[start][0] + self._scores[piece]
                    options.append((score, start, [self._ids[piece]]))
            best.append(max(options, key=lambda option: option[0]))
        ids: list[int] = []
        at = len(text)
        while at:
            _, start, piece = best[at]
            ids = piece + ids
            at = start
        return ids
