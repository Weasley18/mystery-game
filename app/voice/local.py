"""The cast: one fixed voice per character, which carries every emotion."""

from __future__ import annotations

import json
import os
import re
import threading
from typing import Callable

import numpy as np

from app.tts.emotion import Emotion
from app.voice.paths import CAST_DIR, SPEAK_DIR
from app.voice.pocket import SAMPLE_RATE, Pocket

_SPELLED_OUT = {"Dr.": "Doctor", "No.": "Number"}
_SHORT = re.compile(r"\bDr\.(?= [A-Z])|\bNo\.(?= \d)")

# Fine loudness trim on top of the per-emotion calibration.
_INTENSITY_GAIN_DB = {1: -2.0, 2: 0.0, 3: 1.5}


class Cast:
    """Every character's voice, in the form the speaking model takes.

    Each emotion's entry joins an acted excerpt with the *same* base recording of
    the same person. The excerpt sets the delivery; the base holds the identity.
    `tools/voice/build_cast.py` makes these files.
    """

    def __init__(self) -> None:
        index = json.loads((CAST_DIR / "cast.json").read_text("utf-8"))
        self.voices: dict[str, dict] = index["voices"]
        self._fallback: str = index["fallback"]
        self._space = np.load(CAST_DIR / "voice_space.npy").astype(np.float32)
        self._loaded: dict[str, dict[str, np.ndarray]] = {}

    def entry(self, voice: str) -> dict:
        return self.voices.get(voice) or self.voices[self._fallback]

    def voice(self, voice: str, emotion: str) -> np.ndarray:
        name = voice if voice in self.voices else self._fallback
        if name not in self._loaded:
            with np.load(CAST_DIR / f"{name}.npz") as file:
                self._loaded[name] = {key: file[key] for key in file.files}
        stored = self._loaded[name]
        take = stored.get(emotion, stored[Emotion.MEASURED.value])
        return (take * stored["_span"] / 255 + stored["_low"]) @ self._space


class LocalVoice:
    name = "local"
    sample_rate = SAMPLE_RATE

    def __init__(self, threads: int | None = None) -> None:
        self._cast = Cast()
        self._pocket = Pocket(SPEAK_DIR, threads or min(4, os.cpu_count() or 2))
        self._lock = threading.Lock()

    def voices(self) -> list[str]:
        return sorted(self._cast.voices)

    def playback_rate(self, voice: str) -> int:
        """Sample rate to play a character at; below 24 kHz is slower and deeper.

        It belongs to the character, never to the emotion: a few percent changes
        the apparent size of the throat, and with it who seems to be speaking.
        """
        return round(SAMPLE_RATE * float(self._cast.entry(voice).get("speed", 1.0)))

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
        entry = self._cast.entry(voice)
        trim = entry["gain_db"].get(emotion.value, 0.0) + _INTENSITY_GAIN_DB.get(intensity, 0.0)
        shaper = _Shaper(10 ** (trim / 20), on_audio)
        hold = entry.get("hold", {}).get(emotion.value, 0.0)
        reading = self._pocket.speak(
            self._cast.voice(voice, emotion.value),
            spoken_form(text),
            entry["seed"],
            base=self._cast.voice(voice, Emotion.MEASURED.value) if hold else None,
            hold=hold,
        )
        with self._lock:
            for piece in reading:
                if should_stop():
                    from app.voice.service import Interrupted

                    raise Interrupted
                shaper.push(piece)
        shaper.finish()


def spoken_form(text: str) -> str:
    """What the model is given to read. Captions keep the original."""
    text = _SHORT.sub(lambda match: _SPELLED_OUT[match.group()], text.strip())
    if text and text[-1].isalnum():
        text += "."
    return text


class _Shaper:
    """Starts a line where its speech starts, evens its level, fades the ends.

    The model likes to breathe before it talks, sometimes for over a second. On
    screen that is a character moving their lips and hands to nothing.
    """

    _FADE = int(SAMPLE_RATE * 0.012)
    _MAX_LEAD = int(SAMPLE_RATE * 2.5)
    _TAIL = int(SAMPLE_RATE * 0.35)

    def __init__(self, gain: float, emit: Callable[[bytes], None]) -> None:
        self._gain = gain
        self._emit = emit
        self._started = False
        self._lead = np.zeros(0, np.float32)
        self._tail = np.zeros(0, np.float32)

    def push(self, samples: np.ndarray) -> None:
        samples = samples.copy()
        if not self._started:
            self._lead = np.concatenate([self._lead, samples])
            start = speech_start(self._lead * self._gain)
            if start is None:
                if len(self._lead) < self._MAX_LEAD:
                    return
                start = 0
            self._start(start)
            return
        # Always hold a little back so trailing silence can be cut at the end.
        joined = np.concatenate([self._tail, samples])
        keep = min(self._TAIL, len(joined))
        self._write(joined[: len(joined) - keep])
        self._tail = joined[len(joined) - keep:]

    def _start(self, at: int) -> None:
        self._started = True
        samples, self._lead = self._lead[at:].copy(), self._lead[:0]
        ramp = min(self._FADE, len(samples))
        samples[:ramp] *= np.linspace(0, 1, ramp, dtype=np.float32)
        self.push(samples)

    def finish(self) -> None:
        if not self._started and len(self._lead):  # never clearly voiced: a whisper
            self._start(0)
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


def speech_start(samples: np.ndarray) -> int | None:
    """Where the first word begins, or None if it has not been heard yet.

    Breath is noise; a word soon has a vowel, which is periodic. So find the first
    steady vowel, then step back over the consonants in front of it to the quietest
    moment before them.
    """
    size, hop = int(SAMPLE_RATE * 0.04), int(SAMPLE_RATE * 0.01)
    count = (len(samples) - size) // hop + 1
    if count < 4:
        return None
    frames = np.lib.stride_tricks.sliding_window_view(samples, size)[::hop][:count]
    loud = np.sqrt((frames**2).mean(1))
    window = np.hanning(size)
    spectrum = np.abs(np.fft.rfft((frames - frames.mean(1, keepdims=True)) * window, 2048)) ** 2
    repeat = np.fft.irfft(spectrum)[:, : size // 2]
    own = np.fft.irfft(np.abs(np.fft.rfft(window, 2048)) ** 2)[: size // 2]
    repeat = repeat / np.maximum(repeat[:, :1], 1e-9) / (own / own[0])
    pitch = repeat[:, SAMPLE_RATE // 450 : SAMPLE_RATE // 65].max(1)
    vowel = (pitch > 0.5) & (loud > 0.045)
    steady = np.flatnonzero(vowel[:-3] & vowel[1:-2] & vowel[2:-1] & vowel[3:])
    if not len(steady):
        return None
    first = int(steady[0])
    before = max(0, first - 30)  # "str" and the like take up to a quarter of a second
    quietest = before + int(loud[before : first + 1].argmin())
    return max(0, (quietest - 4) * hop)
