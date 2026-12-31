"""Rebuild app/voice/tone.npz, the classifier that reads a juror's tone of voice.

    python tools/voice/train_tone.py --crema CREMA-D/AudioWAV --ears EARS

CREMA-D (ODbL): 91 actors, neutral sentences, six emotions.
EARS (CC BY-NC 4.0): 107 speakers, acted and free-form emotional speech.
Accuracy is reported only on speakers the model was not trained on.
Needs scikit-learn and scipy on top of requirements.txt.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from app.voice.listen import RATE, Listener, read_wav  # noqa: E402
from app.voice.paths import TONE_WEIGHTS  # noqa: E402

CLASSES = ["ANG", "DIS", "FEA", "HAP", "NEU", "SAD"]
EARS = {
    "anger": "ANG", "disgust": "DIS", "fear": "FEA", "distress": "FEA", "extasy": "HAP",
    "amusement": "HAP", "adoration": "HAP", "neutral": "NEU", "sadness": "SAD", "disappointment": "SAD",
}


def like_a_laptop_mic(samples, rng):
    """Narrow band, tilted, a small room and some noise."""
    from scipy.signal import butter, sosfilt

    band = butter(2, [rng.uniform(60, 250), rng.uniform(3600, 7600)], "band", fs=RATE, output="sos")
    samples = sosfilt(band, samples)
    length = int(RATE * rng.uniform(0.05, 0.25))
    room = rng.normal(size=length) * np.exp(-np.linspace(0, 7, length))
    room[0] = rng.uniform(6, 20)
    samples = np.convolve(samples, room / np.abs(room).max())[: len(samples)]
    noise = rng.normal(size=len(samples))
    noise *= np.sqrt((samples**2).mean() / (noise**2).mean() + 1e-12) / 10 ** (rng.uniform(12, 35) / 20)
    return (samples + noise).astype(np.float32)


def clips(crema: Path, ears: Path):
    """(samples, label, speaker, corpus)"""
    for path in sorted(crema.glob("*.wav")):
        speaker, _, label, _ = path.stem.split("_")
        yield read_wav(path.read_bytes()), label, f"crema-{speaker}", "CREMA-D"
    for path in sorted(ears.glob("p*/emo_*.wav")):
        _, emotion, kind = path.stem.split("_")
        if emotion not in EARS or kind not in ("sentences", "freeform"):
            continue
        samples = read_wav(path.read_bytes())
        for start in range(0, max(1, len(samples) - RATE * 2), RATE * 4):
            yield samples[start : start + RATE * 4], EARS[emotion], path.parent.name, f"EARS {kind}"


def main() -> None:
    from sklearn.linear_model import LogisticRegression
    from sklearn.model_selection import GroupKFold
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--crema", type=Path, required=True)
    parser.add_argument("--ears", type=Path, required=True)
    args = parser.parse_args()

    listener, rng = Listener(), np.random.default_rng(0)
    rows, labels, speakers, corpora = [], [], [], []
    for samples, label, speaker, corpus in clips(args.crema, args.ears):
        if float(np.abs(samples).max()) < 0.004:
            continue
        for version in [samples] + ([like_a_laptop_mic(samples, rng)] if rng.random() < 0.4 else []):
            rows.append(listener.features(version)[0])
            labels.append(label)
            speakers.append(speaker)
            corpora.append(corpus)
    x, y, who, corpus = np.array(rows), np.array(labels), np.array(speakers), np.array(corpora)

    def fit(chosen):
        model = make_pipeline(
            StandardScaler(), LogisticRegression(C=0.004, max_iter=2500, class_weight="balanced")
        )
        return model.fit(x[chosen], y[chosen])

    guess = np.empty(len(y), dtype=object)
    for train, test in GroupKFold(4).split(x, y, who):
        guess[test] = fit(train).predict(x[test])
    for name in sorted(set(corpora)):
        part = corpus == name
        print(f"{name}: {np.mean(guess[part] == y[part]):.1%} on unseen speakers ({part.sum()} clips)")

    scaler, model = (step for _, step in fit(np.arange(len(y))).steps)
    np.savez_compressed(
        TONE_WEIGHTS,
        W=(model.coef_ / scaler.scale_).astype("f"),
        b=(model.intercept_ - (model.coef_ * scaler.mean_ / scaler.scale_).sum(1)).astype("f"),
        classes=np.array([str(c) for c in model.classes_]),
    )
    print("saved", TONE_WEIGHTS)


if __name__ == "__main__":
    main()
