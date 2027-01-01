"""Teach the browser to hear mouth shapes, so lips can follow the actual sound.

    python tools/voice/train_lips.py jobs.json wav/

`jobs.json` lists a few hundred `{"text": ..., "who": "vale", "emo": "grave"}`; they
are spoken into `wav/0.wav` and so on if not there yet. Nobody labels anything: the recogniser the game already uses finds
each word, mouth shapes start evenly spread inside their word, and a small network
and a Viterbi alignment then improve each other a few times.

Writes frontend/src/voice/lips.json, read by frontend/src/voice/align.js. The feature
code below and the one in align.js must stay the same.
"""

from __future__ import annotations

import base64
import json
import re
import sys
from fractions import Fraction
from pathlib import Path

import numpy as np
import soundfile
from scipy.signal import resample_poly

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from app.voice.listen import Listener  # noqa: E402
from app.voice.mouth import shapes_for  # noqa: E402

OUT = Path(__file__).resolve().parents[2] / "frontend/src/voice/lips.json"
CLASSES = "-ptfdkcsnraeiou"  # "-" is silence and breath
BANDS, LOW, HIGH = 20, 80.0, 9000.0
AROUND = (-5, -3, -1, 0, 1, 3, 5)  # frames of context
HIDDEN = 64
ROUNDS = 4


def edges() -> np.ndarray:
    mel = np.linspace(*(1127 * np.log(1 + f / 700) for f in (LOW, HIGH)), BANDS + 2)
    return 700 * (np.exp(mel / 1127) - 1)


def listen(samples: np.ndarray, rate: int) -> np.ndarray:
    """Loudness of 20 bands every 10 ms, as [frames, 20]."""
    size = round(rate * 0.025)
    length = 1 << int(np.ceil(np.log2(size)))
    window = 0.5 - 0.5 * np.cos(2 * np.pi * (np.arange(size) + 0.5) / size)
    frames = int(len(samples) / rate * 100)
    padded = np.pad(samples, (size // 2, size))
    starts = np.round(np.arange(frames) * rate / 100).astype(int)
    cut = padded[starts[:, None] + np.arange(size)] * window
    power = np.abs(np.fft.rfft(cut, length)) ** 2 / (window**2).sum()
    hertz = np.arange(power.shape[1]) * rate / length
    f = edges()
    up = (hertz[None] - f[:-2, None]) / (f[1:-1] - f[:-2])[:, None]
    down = (f[2:, None] - hertz[None]) / (f[2:] - f[1:-1])[:, None]
    bank = np.clip(np.minimum(up, down), 0, None)
    bank /= np.maximum(bank.sum(1, keepdims=True), 1e-9)
    return np.log10(power @ bank.T + 1e-9).astype(np.float32)


def context(bands: np.ndarray) -> np.ndarray:
    index = np.arange(len(bands))
    return np.concatenate([bands[np.clip(index + k, 0, len(bands) - 1)] for k in AROUND], 1)


def chain(text: str) -> tuple[list[int], list[int]]:
    """(mouth shapes, word each belongs to) with optional silences between words."""
    shapes, words = [0], [-1]
    for number, said in enumerate(shapes_for(text)):
        for letter in said.lower():
            shapes.append(CLASSES.index(letter))
            words.append(number)
        if said:
            shapes.append(0)
            words.append(-1)
    return shapes, words


def align(scores: np.ndarray, shapes: list[int]) -> np.ndarray:
    """Most likely state for every frame. Silences may be skipped."""
    emit = scores[:, shapes]
    states = len(shapes)
    best = np.full(states, -1e9)
    best[0], best[1] = emit[0, 0], emit[0, 1]
    came = np.zeros((len(scores), states), np.int8)
    optional = np.array([shape == 0 for shape in shapes])
    for t in range(1, len(scores)):
        step = np.r_[-1e9, best[:-1]] - 1.5
        jump = np.r_[-1e9, -1e9, np.where(optional[1:-1], best[:-2], -1e9)] - 1.5
        options = np.stack([best, step, jump])
        came[t] = options.argmax(0)
        best = options.max(0) + emit[t]
    state = states - 1 if best[-1] >= best[-2] else states - 2
    path = np.zeros(len(scores), int)
    for t in range(len(scores) - 1, -1, -1):
        path[t] = state
        state -= came[t, state]
    return path


def word_times(ears: Listener, samples: np.ndarray, rate: int, text: str) -> list[float | None]:
    """CTC alignment by the recogniser, run three times 20 ms apart for finer steps."""
    ids_of = {token: i for i, token in enumerate(ears._tokens)}
    ratio = Fraction(16_000, rate).limit_denominator(1000)
    sound = resample_poly(samples, ratio.numerator, ratio.denominator).astype(np.float32)
    plain = [re.sub("[^a-z']", "", w.lower().replace("’", "'")) for w in text.split()]
    ids, owner = [], []
    for number, word in enumerate(plain):
        rest = "\u2581" + word if word else ""
        while rest:
            size = next((n for n in range(len(rest), 0, -1) if rest[:n] in ids_of), None)
            if size:
                ids.append(ids_of[rest[:size]])
                owner.append(number)
            rest = rest[size or 1 :]
    found = []
    for shift in range(3):
        quiet = np.full(shift * 320, 1e-5, np.float32)
        logits = ears.features(np.concatenate([quiet, sound, np.full(3200, 1e-5, np.float32)]))[1][4:]
        odds = logits - logits.max(1, keepdims=True)
        odds -= np.log(np.exp(odds).sum(1, keepdims=True))
        states = 2 * len(ids) + 1
        emit = np.empty((len(odds), states))
        emit[:, 0::2], emit[:, 1::2] = odds[:, [0]], odds[:, ids]
        best = np.full(states, -1e9)
        best[:2] = emit[0, :2]
        came = np.zeros((len(odds), states), np.int8)
        repeat = np.array([k % 2 and k > 1 and ids[k // 2] == ids[k // 2 - 1] for k in range(states)], bool)
        for t in range(1, len(odds)):
            jump = np.r_[-1e9, -1e9, best[:-2]]
            jump[0::2] = -1e9
            jump[repeat] = -1e9
            options = np.stack([best, np.r_[-1e9, best[:-1]], jump])
            came[t] = options.argmax(0)
            best = options.max(0) + emit[t]
        state = states - 1 if best[-1] > best[-2] else states - 2
        first: dict[int, int] = {}
        for t in range(len(odds) - 1, -1, -1):
            if state % 2:
                first[owner[state // 2]] = t
            state -= came[t, state]
        found.append({word: t * 0.06 - shift * 0.02 for word, t in first.items()})
    return [float(np.mean([f[k] for f in found])) if all(k in f for f in found) else None for k in range(len(plain))]


def first_guess(onsets, text: str, frames: int, loud: np.ndarray) -> np.ndarray | None:
    shapes, words = chain(text)
    known = [(k, t) for k, t in enumerate(onsets) if t is not None]
    if len(known) < sum(bool(s) for s in shapes_for(text)):
        return None
    path = np.zeros(frames, int)
    quiet = loud < loud.max() - 1.6
    for place, (word, start) in enumerate(known):
        states = [i for i, w in enumerate(words) if w == word]
        a = int(start * 100)
        b = int(known[place + 1][1] * 100) if place + 1 < len(known) else frames
        end = b
        while end > a + 4 and quiet[min(end, frames) - 1]:
            end -= 1
        for k, state in enumerate(states):
            path[a + (end - a) * k // len(states) : a + (end - a) * (k + 1) // len(states)] = state
        path[end:b] = states[-1] + 1
    return path


def speak_missing(jobs: list[dict], folder: Path) -> None:
    missing = [i for i in range(len(jobs)) if not (folder / f"{i}.wav").is_file()]
    if not missing:
        return
    from app.tts.emotion import Emotion
    from app.voice.local import LocalVoice

    voice = LocalVoice()
    folder.mkdir(parents=True, exist_ok=True)
    for i in missing:
        pieces: list[bytes] = []
        voice.speak(jobs[i]["text"], jobs[i]["who"], Emotion(jobs[i]["emo"]), 2, pieces.append)
        sound = np.frombuffer(b"".join(pieces), "<i2")
        soundfile.write(folder / f"{i}.wav", sound, voice.playback_rate(jobs[i]["who"]))


def main() -> None:
    from sklearn.neural_network import MLPClassifier

    jobs, folder, ears = json.loads(Path(sys.argv[1]).read_text()), Path(sys.argv[2]), Listener()
    speak_missing(jobs, folder)
    takes = []
    for i, job in enumerate(jobs):
        samples, rate = soundfile.read(folder / f"{i}.wav", dtype="float32")
        bands = listen(samples, rate)
        onsets = word_times(ears, samples, rate, job["text"])
        path = first_guess(onsets, job["text"], len(bands), bands.max(1))
        if path is not None:
            takes.append({"bands": bands, "shapes": np.array(chain(job["text"])[0]), "path": path, "onsets": onsets, "text": job["text"]})
    print(len(takes), "takes,", sum(len(t["bands"]) for t in takes) // 100, "seconds")
    held = takes[::8]
    learn = [t for i, t in enumerate(takes) if i % 8]
    random = np.random.default_rng(0)
    for turn in range(ROUNDS):
        x = np.concatenate([context(t["bands"] + random.uniform(-0.6, 0.6)) for t in learn for _ in range(2)])
        y = np.concatenate([t["shapes"][t["path"]] for t in learn for _ in range(2)])
        middle, spread = x.mean(0), x.std(0)
        net = MLPClassifier((HIDDEN,), alpha=2e-3, batch_size=512, max_iter=14, random_state=turn, learning_rate_init=2e-3)
        net.fit((x - middle) / spread, y)
        prior = np.log(np.bincount(y, minlength=len(CLASSES)) / len(y) + 1e-6)
        w1, w2 = net.coefs_
        b1, b2 = net.intercepts_
        w1 = w1 / spread[:, None]
        b1 = b1 - middle @ w1

        def score(bands):
            out = np.maximum(context(bands) @ w1 + b1, 0) @ w2 + b2
            out -= out.max(1, keepdims=True)
            return out - np.log(np.exp(out).sum(1, keepdims=True)) - 0.7 * prior

        right = np.mean(np.concatenate([score(t["bands"]).argmax(1) == t["shapes"][t["path"]] for t in held]))
        for t in takes:
            t["path"] = align(score(t["bands"]), list(t["shapes"]))
        gaps = []
        for t in held:
            owner = np.array(chain(t["text"])[1])
            for word, onset in enumerate(t["onsets"]):
                if onset is not None and (owner[t["path"]] == word).any():
                    gaps.append(np.argmax(owner[t["path"]] == word) * 0.01 - onset)
        gaps = np.array(gaps) - np.median(gaps)
        print(f"round {turn + 1}: shape heard right {right:.0%}, words off by {np.median(np.abs(gaps)) * 1000:.0f} ms typically, {np.percentile(np.abs(gaps), 90) * 1000:.0f} ms at worst (1 in 10)", flush=True)

    def pack(values: np.ndarray) -> dict:
        scale = float(np.abs(values).max()) / 32767
        whole = np.round(np.asarray(values) / scale).astype("<i2")
        return {"scale": scale, "values": base64.b64encode(whole.tobytes()).decode()}

    OUT.write_text(json.dumps({
        "classes": CLASSES, "bands": BANDS, "low": LOW, "high": HIGH, "around": AROUND, "hidden": HIDDEN,
        "w1": pack(w1), "b1": pack(b1), "w2": pack(w2), "b2": pack(b2 - 0.7 * prior),
    }) + "\n")
    print("wrote", OUT, OUT.stat().st_size // 1024, "KB")


if __name__ == "__main__":
    main()
