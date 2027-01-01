"""Hear a juror: what they said, and how they said it.

SenseVoice transcribes the clip. Its built-in emotion label answers "unknown"
for most natural English speech, so tone is read by a small linear classifier
over the model's own special-token scores plus prosody (pitch movement, loudness
swing, brightness, pace, pauses). `tools/voice/train_tone.py` rebuilds the weights.
"""

from __future__ import annotations

import io
import threading
from dataclasses import dataclass

import numpy as np

from app.voice.paths import LISTEN_DIR, TONE_WEIGHTS

RATE = 16_000
MAX_SECONDS = 25
_SPECIAL = slice(24884, 25055)  # language, emotion and event tokens
_ENGLISH, _WITH_PUNCTUATION = 4, 14

TONES = {
    "ANG": "angry",
    "DIS": "disgusted",
    "FEA": "anxious",
    "HAP": "upbeat",
    "NEU": "calm",
    "SAD": "sad",
}
# Below this the tone is reported as "calm": a wrong guess is worse than none.
MIN_CONFIDENCE = 0.5


class ListenError(ValueError):
    """The clip could not be used."""


@dataclass(frozen=True)
class Heard:
    text: str
    tone: str
    confidence: float
    seconds: float


class Listener:
    def __init__(self, threads: int = 2) -> None:
        import onnxruntime

        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = threads
        self._session = onnxruntime.InferenceSession(
            str(LISTEN_DIR / "model.int8.onnx"), options, providers=["CPUExecutionProvider"]
        )
        meta = self._session.get_modelmeta().custom_metadata_map
        self._shift = np.array(meta["neg_mean"].split(","), dtype=np.float32)
        self._scale = np.array(meta["inv_stddev"].split(","), dtype=np.float32)
        with (LISTEN_DIR / "tokens.txt").open(encoding="utf-8") as lines:
            self._tokens = [line.rstrip("\n").rsplit(" ", 1)[0] for line in lines]
        weights = np.load(TONE_WEIGHTS)
        self._weights, self._bias = weights["W"], weights["b"]
        self._classes = [str(c) for c in weights["classes"]]
        self._lock = threading.Lock()

    def hear(self, wav: bytes) -> Heard:
        samples = read_wav(wav)
        with self._lock:
            features, logits = self.features(samples)
        scores = self._weights @ features + self._bias
        odds = np.exp(scores - scores.max())
        odds /= odds.sum()
        best = int(odds.argmax())
        confidence = float(odds[best])
        tone = TONES[self._classes[best]] if confidence >= MIN_CONFIDENCE else "calm"
        return Heard(
            text=self._decode(logits),
            tone=tone,
            confidence=round(confidence, 3),
            seconds=round(len(samples) / RATE, 2),
        )

    def features(self, samples: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        samples = samples / max(1e-4, float(np.percentile(np.abs(samples), 99.8))) * 0.5
        mel = _filterbank(samples)
        stacked = (_stack(mel) + self._shift) * self._scale
        logits = self._session.run(
            None,
            {
                "x": stacked[None].astype(np.float32),
                "x_length": np.array([len(stacked)], np.int32),
                "language": np.array([_ENGLISH], np.int32),
                "text_norm": np.array([_WITH_PUNCTUATION], np.int32),
            },
        )[0][0]
        vector = np.concatenate([logits[:4, _SPECIAL].reshape(-1), _prosody(samples, mel, logits)])
        return np.nan_to_num(vector), logits

    def _decode(self, logits: np.ndarray) -> str:
        pieces, previous = [], -1
        for token in logits.argmax(1):
            if token != previous and token != 0:
                piece = self._tokens[token]
                if not piece.startswith("<|"):
                    pieces.append(piece)
            previous = token
        return "".join(pieces).replace("\u2581", " ").lstrip(" ,.").rstrip()


def read_wav(data: bytes) -> np.ndarray:
    import soundfile

    try:
        samples, rate = soundfile.read(io.BytesIO(data), dtype="float32", always_2d=True)
    except Exception as exc:
        raise ListenError("not a readable recording") from exc
    samples = samples.mean(1)
    if rate != RATE:
        length = int(len(samples) * RATE / rate)
        samples = np.interp(
            np.linspace(0, len(samples) - 1, max(1, length)), np.arange(len(samples)), samples
        ).astype(np.float32)
    samples = samples[: RATE * MAX_SECONDS]
    if len(samples) < RATE * 0.3 or float(np.abs(samples).max()) < 0.004:
        raise ListenError("nothing audible in the recording")
    return samples


def _filterbank(samples: np.ndarray) -> np.ndarray:
    import kaldi_native_fbank as knf

    options = knf.FbankOptions()
    options.frame_opts.dither = 0
    options.frame_opts.window_type = "hamming"
    options.frame_opts.samp_freq = RATE
    options.frame_opts.snip_edges = False
    options.mel_opts.num_bins = 80
    bank = knf.OnlineFbank(options)
    bank.accept_waveform(RATE, (samples * 32768).tolist())
    bank.input_finished()
    return np.stack([bank.get_frame(i) for i in range(bank.num_frames_ready)])


def _stack(mel: np.ndarray, width: int = 7, step: int = 6) -> np.ndarray:
    frames = int(np.ceil(len(mel) / step))
    padded = np.vstack([np.repeat(mel[:1], (width - 1) // 2, 0), mel])
    short = max(0, (frames - 1) * step + width - len(padded))
    padded = np.vstack([padded, np.repeat(padded[-1:], short, 0)])
    return np.stack([padded[i * step : i * step + width].reshape(-1) for i in range(frames)])


def _pitch(samples: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Autocorrelation pitch track: (hertz, periodicity, loudness) every 10 ms."""
    size, hop = 640, 160
    count = (len(samples) - size) // hop
    if count <= 2:
        return np.zeros(1), np.zeros(1), np.zeros(1)
    window = np.hanning(size)
    frames = np.lib.stride_tricks.sliding_window_view(samples, size)[::hop][:count] * window
    frames = frames - frames.mean(1, keepdims=True)
    auto = np.fft.irfft(np.abs(np.fft.rfft(frames, 1280, axis=1)) ** 2, axis=1)[:, :size]
    own = np.fft.irfft(np.abs(np.fft.rfft(window, 1280)) ** 2)[:size]
    auto = auto / np.maximum(auto[:, :1], 1e-9) / np.maximum(own / own[0], 0.05)
    low, high = RATE // 450, RATE // 65
    lags = auto[:, low:high]
    peak = lags.argmax(1)
    return RATE / (peak + low), lags[np.arange(count), peak], np.sqrt((frames**2).mean(1))


def _prosody(samples: np.ndarray, mel: np.ndarray, logits: np.ndarray) -> np.ndarray:
    hertz, periodic, loud = _pitch(samples)
    active = loud > max(np.percentile(loud, 95) * 0.08, 1e-5)
    voiced = (periodic > 0.55) & active
    n = int(voiced.sum())
    if n < 5:
        return np.zeros(18, np.float32)
    octave = np.log2(hertz[voiced])
    median = np.median(octave)
    swing = octave - median
    level = 20 * np.log10(loud[active] + 1e-6)
    speaking = (
        np.interp(np.linspace(0, 1, len(mel)), np.linspace(0, 1, len(active)), active) > 0.5
    )
    spoken = mel[speaking] if speaking.sum() > 3 else mel
    band = spoken.mean(0)
    where = np.where(active)[0]
    span = where[-1] - where[0] + 1
    jumps = np.diff(octave)
    jumps = jumps[np.abs(jumps) < 0.2]
    changes = (np.diff(logits.argmax(1), prepend=0) != 0).sum()
    edge = max(3, n // 5)
    return np.array(
        [
            median,
            swing.std(),
            np.percentile(swing, 95) - np.percentile(swing, 5),
            np.percentile(swing, 95),
            swing[-edge:].mean(),
            swing[:edge].mean(),
            np.abs(jumps).mean() if len(jumps) else 0,
            level.std(),
            np.percentile(level, 95) - np.percentile(level, 10),
            np.polyfit(np.arange(80), band, 1)[0],
            band[50:].mean() - band[5:25].mean(),
            band[25:50].mean() - band[5:25].mean(),
            periodic[voiced].mean(),
            n / max(1, active.sum()),
            1 - active[where[0] : where[-1] + 1].mean(),
            changes / max(0.3, span / 100),
            spoken.std(0)[5:25].mean(),
            spoken.std(0)[50:].mean(),
        ],
        np.float32,
    )
