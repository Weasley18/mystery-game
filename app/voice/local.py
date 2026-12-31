"""Pocket TTS on the CPU, with one reference recording per character and emotion."""

from __future__ import annotations

import json
import logging
import os
import threading
from typing import Callable

import numpy as np

from app.tts.emotion import Emotion
from app.voice.paths import CAST_DIR, SPEAK_DIR

log = logging.getLogger(__name__)

SAMPLE_RATE = 24_000
# Without a run-up the model often swallows the first word ("Justice has" came out
# as "S says"). A dash it does not read aloud, and a pause at the end of the
# reference, took clear first words from 11 in 24 to 30 in 32.
_RUN_UP = "\u2014 "
_PAUSE = np.zeros(SAMPLE_RATE // 2, np.float32)

# Fine loudness trim on top of the per-clip calibration.
_INTENSITY_GAIN_DB = {1: -2.0, 2: 0.0, 3: 1.5}


class LocalVoice:
    name = "local"
    sample_rate = SAMPLE_RATE

    def __init__(self, threads: int | None = None) -> None:
        import sherpa_onnx

        self._sherpa = sherpa_onnx
        self._cast: dict = json.loads((CAST_DIR / "cast.json").read_text("utf-8"))
        self._references: dict[tuple[str, str], np.ndarray] = {}
        self._lock = threading.Lock()
        pocket = sherpa_onnx.OfflineTtsPocketModelConfig(
            lm_flow=str(SPEAK_DIR / "lm_flow.int8.onnx"),
            lm_main=str(SPEAK_DIR / "lm_main.int8.onnx"),
            encoder=str(SPEAK_DIR / "encoder.onnx"),
            decoder=str(SPEAK_DIR / "decoder.int8.onnx"),
            text_conditioner=str(SPEAK_DIR / "text_conditioner.onnx"),
            vocab_json=str(SPEAK_DIR / "vocab.json"),
            token_scores_json=str(SPEAK_DIR / "token_scores.json"),
            voice_embedding_cache_capacity=80,
        )
        config = sherpa_onnx.OfflineTtsConfig(
            model=sherpa_onnx.OfflineTtsModelConfig(
                pocket=pocket,
                num_threads=threads or min(4, os.cpu_count() or 2),
                provider="cpu",
            )
        )
        if not config.validate():
            raise RuntimeError("the speaking model did not load; rerun app.voice.setup")
        self._tts = sherpa_onnx.OfflineTts(config)

    def voices(self) -> list[str]:
        return sorted(self._cast["voices"])

    def _reference(self, voice: str, emotion: str) -> tuple[np.ndarray, dict]:
        voices = self._cast["voices"]
        entry = voices.get(voice) or voices[self._cast["fallback"]]
        name = voice if voice in voices else self._cast["fallback"]
        take = entry["takes"].get(emotion) or entry["takes"]["measured"]
        key = (name, take["file"])
        samples = self._references.get(key)
        if samples is None:
            import soundfile

            samples, rate = soundfile.read(CAST_DIR / take["file"], dtype="float32")
            if rate != SAMPLE_RATE:
                raise RuntimeError(f"{take['file']} must be {SAMPLE_RATE} Hz")
            samples = self._references[key] = np.concatenate([samples, _PAUSE])
        return samples, take

    def playback_rate(self, voice: str, emotion: Emotion) -> int:
        """Sample rate to play a line at.

        Each take carries a small tape-speed shift: grave lines run slower and
        lower, urgent ones quicker and higher. Doing it at playback costs
        nothing and leaves no processing artefacts.
        """
        _, take = self._reference(voice, emotion.value)
        return round(SAMPLE_RATE * float(take.get("speed", 1.0)))

    def speak(
        self,
        text: str,
        voice: str,
        emotion: Emotion,
        intensity: int,
        on_audio: Callable[[bytes], None],
        should_stop: Callable[[], bool] = lambda: False,
    ) -> None:
        """Blocking. Calls `on_audio` with 16-bit PCM as soon as each piece exists.

        Raises `Interrupted` if `should_stop` turns true part way through.
        """
        reference, take = self._reference(voice, emotion.value)
        generation = self._sherpa.GenerationConfig()
        generation.reference_audio = reference
        generation.reference_sample_rate = SAMPLE_RATE
        generation.num_steps = int(take.get("steps", 4))
        gain = 10 ** (
            (take.get("gain_db", 0.0) + _INTENSITY_GAIN_DB.get(intensity, 0.0)) / 20
        )
        shaper = _Shaper(gain, on_audio)

        stopped = False

        def progress(samples, _progress) -> int:
            nonlocal stopped
            if should_stop():
                stopped = True
                return 0
            shaper.push(np.asarray(samples, dtype=np.float32))
            return 1

        with self._lock:
            self._tts.generate(_RUN_UP + text, generation, callback=progress)
        if stopped:
            from app.voice.service import Interrupted

            raise Interrupted
        shaper.finish()


class _Shaper:
    """Trims lead-in silence, applies gain with a soft limiter, fades the ends."""

    _FADE = int(SAMPLE_RATE * 0.012)
    _MAX_LEAD = int(SAMPLE_RATE * 0.8)
    _TAIL = int(SAMPLE_RATE * 0.35)

    def __init__(self, gain: float, emit: Callable[[bytes], None]) -> None:
        self._gain = gain
        self._emit = emit
        self._started = False
        self._lead = 0
        self._tail = np.zeros(0, np.float32)

    def push(self, samples: np.ndarray) -> None:
        samples = samples.copy()
        if not self._started:
            loud = np.flatnonzero(np.abs(samples) > 0.012)
            if not len(loud) and self._lead < self._MAX_LEAD:
                self._lead += len(samples)
                return
            start = max(0, int(loud[0]) - int(SAMPLE_RATE * 0.03)) if len(loud) else 0
            samples = samples[start:]
            ramp = min(self._FADE, len(samples))
            samples[:ramp] *= np.linspace(0, 1, ramp, dtype=np.float32)
            self._started = True
        # Always hold a little back so trailing silence can be cut at the end.
        joined = np.concatenate([self._tail, samples])
        keep = min(self._TAIL, len(joined))
        self._write(joined[: len(joined) - keep])
        self._tail = joined[len(joined) - keep:]

    def finish(self) -> None:
        tail = self._tail
        loud = np.flatnonzero(np.abs(tail) > 0.01)
        end = min(len(tail), (int(loud[-1]) if len(loud) else 0) + int(SAMPLE_RATE * 0.09))
        tail = tail[:end].copy()
        ramp = min(self._FADE * 4, len(tail))
        if ramp:
            tail[-ramp:] *= np.linspace(1, 0, ramp, dtype=np.float32)
        self._write(tail)

    def _write(self, samples: np.ndarray) -> None:
        if not len(samples):
            return
        shaped = np.tanh(samples * self._gain * 0.9) / 0.9  # unity gain, soft peaks
        self._emit((np.clip(shaped, -1, 1) * 32767).astype("<i2").tobytes())
