"""Give a character a voice: one reference excerpt per emotion.

    python tools/voice/build_cast.py vale EARS/p100
    python tools/voice/build_cast.py judge EARS/p097 --speed 0.97

The speaking model follows the delivery of the recording it is given. For each
emotion this tries the most expressive excerpts of the actor's performance,
speaks test lines with them, and keeps the one that is clear (checked by the
listening model) and most recognisably in that emotion. Loudness is matched
between takes. Writes app/voice/cast/<name>_<emotion>.ogg and cast.json.

Speakers come from EARS (CC BY-NC 4.0). Needs scipy on top of requirements.txt.
"""

from __future__ import annotations

import argparse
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
from app.voice.local import _PAUSE, _RUN_UP, SAMPLE_RATE, LocalVoice  # noqa: E402
from app.voice.paths import CAST_DIR  # noqa: E402

# emotion: (recordings, tones that count as a hit, tape speed, loudness dBFS, test line)
PLAN = {
    "measured": (["sentences_01_regular", "emo_neutral_sentences"], "NEU", 1.0, -20, "The ledger lists the loans, and none of them was repaid."),
    "confident": (["emo_pride_sentences"], "NEU HAP", 1.02, -19, "The facts are on our side, and the facts do not change."),
    "indignant": (["emo_anger_sentences"], "ANG", 1.05, -17.5, "She sat at his table owing him a fortune, and she lied about it!"),
    "scornful": (["emo_disgust_sentences"], "DIS ANG", 0.98, -19.5, "And we are asked to believe in a stranger at the window. Really?"),
    "grave": (["emo_disappointment_sentences", "emo_sadness_sentences"], "SAD", 0.945, -21, "A man is dead. Nothing we say today will bring him back."),
    "urgent": (["emo_fear_sentences", "emo_distress_sentences"], "FEA ANG", 1.06, -17.5, "There was a footprint beneath that window! Why has nobody told you?"),
    "sympathetic": (["emo_sadness_sentences", "emo_guilt_sentences"], "SAD", 0.975, -21, "I understand why this troubles you. It should trouble all of us."),
    "hushed": (["sentences_01_whisper", "emo_serenity_sentences"], "SAD NEU", 0.96, -23.5, "Think about the silence in that study. Just the two of them."),
    "triumphant": (["emo_extasy_sentences", "emo_amusement_sentences"], "HAP", 1.045, -18, "And there it is! The one thing they hoped you would never see!"),
    "rattled": (["emo_distress_sentences", "emo_embarassment_sentences"], "FEA", 1.05, -19, "I do not know how that got there. Nobody told me about it!"),
}
PLAIN_LINE = "She was alone with him in the study that night. Nobody else had the key."


def load(path: Path) -> np.ndarray:
    samples, rate = soundfile.read(path, dtype="float32", always_2d=True)
    ratio = Fraction(SAMPLE_RATE, rate)
    samples = resample_poly(samples.mean(1), ratio.numerator, ratio.denominator).astype("f")
    return samples / np.abs(samples).max() * 0.9


def excerpts(samples: np.ndarray):
    """Stretches of 4 to 8 seconds that start and end in a pause."""
    level = np.sqrt(np.convolve(samples**2, np.ones(1200) / 1200, "same"))[::240]
    quiet = level < max(level.max() * 0.045, 1e-4)
    edges = np.flatnonzero(np.diff(quiet.astype(int), prepend=0, append=0))
    cuts = [0, *(int((a + b) // 2 * 240) for a, b in zip(edges[::2], edges[1::2]) if b - a > 18), len(samples)]
    found = [samples[a:b] for i, a in enumerate(cuts) for b in cuts[i + 1:] if 3.6 <= (b - a) / SAMPLE_RATE <= 8.5]
    return found or [samples[: SAMPLE_RATE * 8]]


class Judge:
    def __init__(self) -> None:
        self.ears = Listener()

    def score(self, samples: np.ndarray, wanted: str, text: str | None = None) -> tuple[float, float]:
        """(chance the tone is one of `wanted`, word error rate)"""
        features, logits = self.ears.features(resample_poly(samples, 2, 3).astype("f"))
        odds = self.ears._weights @ features + self.ears._bias
        odds = np.exp(odds - odds.max())
        odds /= odds.sum()
        hit = sum(odds[self.ears._classes.index(tone)] for tone in wanted.split())
        return float(hit), word_errors(text, self.ears._decode(logits)) if text else 0.0


def word_errors(said: str, heard: str) -> float:
    a, b = (re.sub(r"[^a-z' ]", " ", t.lower()).split() for t in (said, heard))
    row = np.arange(len(b) + 1)
    for i, x in enumerate(a, 1):
        last, row[0] = row.copy(), i
        for j, y in enumerate(b, 1):
            row[j] = min(last[j] + 1, row[j - 1] + 1, last[j - 1] + (x != y))
    return row[-1] / max(1, len(a))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name")
    parser.add_argument("speaker", type=Path)
    parser.add_argument("--speed", type=float, default=1.0, help="below 1 is slower and deeper")
    args = parser.parse_args()

    voice, judge = LocalVoice(), Judge()

    def speak(reference: np.ndarray, text: str, speed: float) -> np.ndarray:
        config = voice._sherpa.GenerationConfig()
        config.reference_audio = np.concatenate([reference, _PAUSE])
        config.reference_sample_rate, config.num_steps = SAMPLE_RATE, 4
        samples = np.array(voice._tts.generate(_RUN_UP + text, config).samples, dtype="f")
        ratio = Fraction(1 / speed).limit_denominator(60)
        return resample_poly(samples, ratio.numerator, ratio.denominator).astype("f")

    takes = {}
    for emotion, (recordings, wanted, speed, loudness, line) in PLAN.items():
        speed = round(speed * args.speed, 3)
        candidates = []
        for recording in recordings:
            ranked = sorted(excerpts(load(args.speaker / f"{recording}.wav")), key=lambda e: -judge.score(e, wanted)[0])
            candidates += ranked[:2]
        best = None
        for reference in candidates:
            reference = reference / np.abs(reference).max() * 0.85
            spoken = [(speak(reference, text, speed), text) for text in (line, PLAIN_LINE)]
            hits, errors = zip(*(judge.score(samples, wanted, text) for samples, text in spoken))
            total = np.mean(hits) - 2.2 * max(0, np.mean(errors) - 0.03)
            if best is None or total > best[0]:
                level = np.mean([np.sqrt((s[np.abs(s) > 0.012] ** 2).mean()) for s, _ in spoken])
                best = (total, reference, float(level), np.mean(hits), np.mean(errors))
        _, reference, level, hit, errors = best
        file = f"{args.name}_{emotion}.ogg"
        soundfile.write(CAST_DIR / file, reference, SAMPLE_RATE, format="OGG", subtype="VORBIS")
        gain = float(np.clip(loudness - 20 * np.log10(level), -12, 14))
        takes[emotion] = {"file": file, "gain_db": round(gain, 1), "speed": speed}
        print(f"{emotion:12} recognised {hit:.0%}, word errors {errors:.0%}", flush=True)

    index = CAST_DIR / "cast.json"
    cast = json.loads(index.read_text("utf-8"))
    cast["voices"][args.name] = {"speaker": f"EARS {args.speaker.name}", "takes": takes}
    index.write_text(json.dumps(cast, indent=1) + "\n", "utf-8")


if __name__ == "__main__":
    main()
