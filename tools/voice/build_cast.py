"""Give a character one voice that can carry every emotion.

    python tools/voice/build_cast.py vale EARS/p100 --encoder pocket-tts/encoder.onnx
    python tools/voice/build_cast.py judge EARS/p097 --encoder ... --speed 0.97

The speaking model imitates the recording it is given: both who is speaking and how.
Giving it a different recording per emotion therefore gives a different person per
emotion. So every emotion here is an acted excerpt *joined to the same base recording*
of the same actor and, where that is not enough, blended with the base on every frame
(`hold`, see `app/voice/pocket.py`). The tool first settles the base and the random
seed, then tries excerpts and ways of combining them, and keeps the one that is most
recognisably in that emotion while speaker-recognition models still hear one person.

For scale: on the same measure real actors score 53 to 84% against their own calm
voice when they act these emotions.

Writes app/voice/cast/<name>.npz and updates cast.json.

Needs, on top of requirements.txt: onnx, scipy, pyworld, sherpa-onnx, and two speaker
models from github.com/k2-fsa/sherpa-onnx/releases/tag/speaker-recongition-models.
Speakers come from EARS (CC BY-NC 4.0).
"""

from __future__ import annotations

import argparse
import itertools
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
from app.voice.local import spoken_form  # noqa: E402
from app.voice.paths import CAST_DIR, SPEAK_DIR  # noqa: E402
from app.voice.pocket import FRAME, SAMPLE_RATE, Pocket  # noqa: E402

SPEAKER_MODELS = ("wespeaker_en_voxceleb_resnet34_LM.onnx", "nemo_en_titanet_large.onnx")
PAUSE = np.zeros(SAMPLE_RATE // 2, np.float32)

# emotion: (recordings, tones that count as a hit, loudness dBFS, test line)
PLAN = {
    "measured": ((), "NEU", -20, "The ledger lists the loans, and none of them was repaid."),
    "confident": (("emo_pride", "emo_interest", "emo_contentment"), "NEU HAP", -19, "The facts are on our side, and the facts do not change."),
    "indignant": (("emo_anger", "sentences_01_loud", "emo_disgust"), "ANG", -17.5, "She sat at his table owing him a fortune, and she lied about it!"),
    "scornful": (("emo_disgust", "emo_anger"), "DIS ANG", -19.5, "And we are asked to believe in a stranger at the window. Really?"),
    "grave": (("emo_disappointment", "emo_sadness", "emo_guilt"), "SAD", -21, "A man is dead. Nothing we say today will bring him back."),
    "urgent": (("emo_fear", "emo_distress", "emo_amazement"), "FEA ANG", -17.5, "There was a footprint beneath that window! Why has nobody told you?"),
    "sympathetic": (("emo_sadness", "emo_guilt", "emo_adoration"), "SAD", -21, "I understand why this troubles you. It should trouble all of us."),
    "hushed": (("sentences_01_whisper", "emo_serenity", "emo_sadness"), "SAD NEU", -23.5, "Think about the silence in that study. Just the two of them."),
    "triumphant": (("emo_extasy", "emo_amusement", "emo_amazement"), "HAP", -18, "And there it is! The one thing they hoped you would never see!"),
    "rattled": (("emo_distress", "emo_fear", "emo_embarassment"), "FEA", -19, "I do not know how that got there. Nobody told me about it!"),
}
PLAIN = (
    "She was alone with him in the study that night. Nobody else had the key.",
    "Look at the ledger again. Every one of those loans went unpaid, and he knew it.",
    "I have nothing further to add, and I will leave the rest to you.",
)
# How an excerpt (e) and seconds of the base are joined (the end weighs most), and how
# much of every frame comes from the base.
LAYOUTS = ((("e", 4.0), 0.0), (("e", 7.0), 0.0), ((5.0, "e"), 0.0), (("e",), 0.25), (("e",), 0.4), (("e", 4.0), 0.2))
CLEARLY_THE_SAME = 0.82  # no credit beyond this: emotion matters more from there on
COMFORTABLE_SHIFT = 4.0  # semitones a speaker may move before it sounds like someone else


def load(path: Path) -> np.ndarray:
    samples, rate = soundfile.read(path, dtype="float32", always_2d=True)
    ratio = Fraction(SAMPLE_RATE, rate)
    return level(resample_poly(samples.mean(1), ratio.numerator, ratio.denominator))


def level(samples: np.ndarray, decibels: float = -21) -> np.ndarray:
    loud = np.sqrt((samples[np.abs(samples) > np.abs(samples).max() * 0.02] ** 2).mean())
    return np.clip(samples * 10 ** (decibels / 20) / loud, -0.98, 0.98).astype(np.float32)


def excerpts(samples: np.ndarray, shortest: float, longest: float) -> list[np.ndarray]:
    """Stretches that start and end in a pause."""
    loud = np.sqrt(np.convolve(samples**2, np.ones(1200) / 1200, "same"))[::240]
    quiet = loud < max(loud.max() * 0.045, 1e-4)
    edges = np.flatnonzero(np.diff(quiet.astype(int), prepend=0, append=0))
    gaps = [(a + b) // 2 * 240 for a, b in zip(edges[::2], edges[1::2]) if b - a > 18]
    cuts = [0, *map(int, gaps), len(samples)]
    found = [
        samples[a:b]
        for i, a in enumerate(cuts)
        for b in cuts[i + 1:]
        if shortest <= (b - a) / SAMPLE_RATE <= longest
    ]
    return found or [samples[: int(SAMPLE_RATE * longest)]]


class Encoder:
    """The published voice encoder, without the step that crops it to 1.04 seconds."""

    def __init__(self, path: Path) -> None:
        import onnx
        import onnxruntime

        graph = (model := onnx.load(path)).graph
        cropped = next(node for node in graph.node if node.op_type == "Pad").output[0]
        for node in graph.node:
            for i, name in enumerate(node.input):
                if name == cropped:
                    node.input[i] = "audio"
        project = next(node for node in graph.node if "latents" in node.output)
        needed, kept = {"latents"}, []
        for node in reversed(graph.node):
            if needed & set(node.output):
                kept.append(node)
                needed |= set(node.input)
        del graph.node[:]
        graph.node.extend(reversed(kept))
        weights = next(w for w in graph.initializer if w.name == project.input[1])
        self.space = onnx.numpy_helper.to_array(weights)
        graph.output.append(onnx.ValueInfoProto(name=project.input[0]))
        self._narrow = project.input[0]
        self._session = onnxruntime.InferenceSession(
            model.SerializeToString(), providers=["CPUExecutionProvider"]
        )

    def __call__(self, samples: np.ndarray) -> np.ndarray:
        samples = np.concatenate([samples, PAUSE])
        samples = np.pad(samples, (0, -len(samples) % FRAME))
        return self._session.run([self._narrow], {"audio": samples[None, None]})[0][0]


class Judge:
    """Who is speaking, in what tone, how high, and how clearly."""

    def __init__(self, models: Path) -> None:
        import sherpa_onnx

        self._ears = Listener()
        self._who = [
            sherpa_onnx.SpeakerEmbeddingExtractor(
                sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(models / name))
            )
            for name in SPEAKER_MODELS
        ]

    def identity(self, samples: np.ndarray) -> list[np.ndarray]:
        samples = resample_poly(samples, 2, 3).astype(np.float32)
        found = []
        for model in self._who:
            stream = model.create_stream()
            stream.accept_waveform(16_000, samples)
            stream.input_finished()
            vector = np.array(model.compute(stream))
            found.append(vector / np.linalg.norm(vector))
        return found

    def pitch(self, samples: np.ndarray) -> float:
        import pyworld

        samples = resample_poly(samples, 2, 3).astype(np.float64)
        track, times = pyworld.dio(samples, 16_000, f0_floor=65, f0_ceil=500, frame_period=10)
        track = pyworld.stonemask(samples, track, times, 16_000)
        track = track[track > 0]
        return float(np.median(track)) if len(track) > 5 else float("nan")

    def tone(self, samples: np.ndarray, wanted: str, text: str = "") -> tuple[float, float]:
        """(chance the tone is one of `wanted`, word error rate)"""
        features, logits = self._ears.features(resample_poly(samples, 2, 3).astype("f"))
        odds = self._ears._weights @ features + self._ears._bias
        odds = np.exp(odds - odds.max())
        odds /= odds.sum()
        hit = sum(odds[self._ears._classes.index(tone)] for tone in wanted.split())
        return float(hit), word_errors(text, self._ears._decode(logits)) if text else 0.0


def word_errors(said: str, heard: str) -> float:
    a, b = (re.sub(r"[^a-z' ]", " ", t.lower()).split() for t in (said, heard))
    row = np.arange(len(b) + 1)
    for i, x in enumerate(a, 1):
        last, row[0] = row.copy(), i
        for j, y in enumerate(b, 1):
            row[j] = min(last[j] + 1, row[j - 1] + 1, last[j - 1] + (x != y))
    return row[-1] / max(1, len(a))


def alike(a: list[np.ndarray], b: list[np.ndarray]) -> float:
    return float(np.mean([x @ y for x, y in zip(a, b)]))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name")
    parser.add_argument("speaker", type=Path)
    parser.add_argument("--encoder", type=Path, required=True)
    parser.add_argument("--speaker-models", type=Path, default=Path("."))
    parser.add_argument("--speed", type=float, default=1.0, help="below 1 is slower and deeper")
    parser.add_argument("--threads", type=int, default=2)
    parser.add_argument("--only", nargs="+", choices=sorted(PLAN), metavar="EMOTION",
                        help="search again for these, wider, and keep the rest")
    args = parser.parse_args()

    pocket, encoder = Pocket(SPEAK_DIR, args.threads), Encoder(args.encoder)
    judge = Judge(args.speaker_models)

    def speak(voice: np.ndarray, text: str, seed: int, hold: float = 0.0) -> np.ndarray:
        base = voices["measured"] @ encoder.space if hold else None
        pieces = pocket.speak(voice @ encoder.space, spoken_form(text), seed, base, hold)
        return np.concatenate(list(pieces))

    # 1. The base: the calm recording that holds the actor's identity best.
    calm = [load(args.speaker / f"{name}.wav") for name in ("sentences_01_regular", "emo_neutral_sentences")]
    actor = judge.identity(np.concatenate(calm))
    calm_pitch = judge.pitch(calm[0])
    bases = []
    for recording in calm:
        options = excerpts(recording, 8.0, 12.0)
        bases += sorted(options, key=lambda e: -alike(judge.identity(e), actor))[:2]

    def steadiness(voice: np.ndarray, seed: int) -> float:
        lines = (PLAN["measured"][3], *PLAIN)
        spoken = [speak(voice, text, seed) for text in lines]
        heard = [judge.identity(y) for y in spoken]
        between = np.mean([alike(a, b) for a, b in itertools.combinations(heard, 2)])
        errors = np.mean([judge.tone(y, "NEU", text)[1] for y, text in zip(spoken, lines)])
        return float(np.mean([alike(h, actor) for h in heard]) + between - 3 * errors)

    base = max(bases, key=lambda samples: steadiness(encoder(samples), 7))
    voices = {"measured": encoder(base)}
    seed = max(range(1, 7), key=lambda s: steadiness(voices["measured"], s))

    plain = [speak(voices["measured"], text, seed) for text in PLAIN]
    home = [np.mean(v, 0) for v in zip(*map(judge.identity, plain))]
    home = [v / np.linalg.norm(v) for v in home]
    ceiling = float(np.mean([alike(judge.identity(y), home) for y in plain]))
    register = float(np.nanmedian([judge.pitch(y) for y in plain]))
    print(f"{args.name}: seed {seed}, {register:.0f} Hz, like the actor "
          f"{np.mean([alike(judge.identity(y), actor) for y in plain]):.2f}", flush=True)

    # 2. Each emotion: an acted excerpt joined to that base.
    # Each piece is encoded once and joined afterwards, so the base is not just the
    # same recording in every emotion but the very same numbers.
    lengths = {part for layout, _ in LAYOUTS for part in layout if part != "e"}
    pieces = {
        length: encoder(min(
            excerpts(base, length * 0.7, length * 1.3),
            key=lambda e: abs(len(e) / SAMPLE_RATE - length),
        ))
        for length in lengths
    }

    def join(layout: tuple, excerpt: np.ndarray) -> np.ndarray:
        return np.concatenate([excerpt if part == "e" else pieces[part] for part in layout])

    gains, holds = {}, {}
    if args.only:
        entry = json.loads((CAST_DIR / "cast.json").read_text("utf-8"))["voices"][args.name]
        if entry["seed"] != seed:
            raise SystemExit("the base came out differently; cast this character in full")
        gains, holds = dict(entry["gain_db"]), dict(entry["hold"])
        with np.load(CAST_DIR / f"{args.name}.npz") as file:
            voices |= {
                e: (file[e] * file["_span"] / 255 + file["_low"]).astype(np.float32)
                for e in PLAN if e not in args.only
            }
    for emotion, (recordings, wanted, loudness, line) in PLAN.items():
        if args.only and emotion not in args.only:
            continue

        def audition(voice: np.ndarray, hold: float = 0.0):
            lines = (line, PLAIN[0])
            spoken = [speak(voice, text, seed, hold) for text in lines]
            tones = [judge.tone(y, wanted, text) for y, text in zip(spoken, lines)]
            hit, errors = np.mean(tones, 0)
            same = np.mean([alike(judge.identity(y), home) for y in spoken]) / ceiling
            heights = [h for h in map(judge.pitch, spoken) if h == h]  # a whisper has none
            shift = 12 * np.log2(np.mean(heights) / register) if heights else 0.0
            loud = np.mean([np.sqrt((y[np.abs(y) > 0.012] ** 2).mean()) for y in spoken])
            score = (
                1.2 * hit + 3.5 * min(same, CLEARLY_THE_SAME)
                - 0.1 * max(0.0, abs(shift) - COMFORTABLE_SHIFT)
                - 2.2 * max(0.0, errors - 0.03)
            )
            return score, voice, hold, hit, same, shift, errors, float(loud)

        if not recordings:
            best = audition(voices["measured"])
        else:
            pool = []
            for rank, name in enumerate(recordings):
                file = f"{name}.wav" if name.startswith("sentences") else f"{name}_sentences.wav"
                if (args.speaker / file).is_file():
                    found = excerpts(load(args.speaker / file), 3.5, 7.0)
                    found = found[:: max(1, len(found) // (24 if args.only else 10))]
                    found.sort(key=lambda e: (
                        0.06 * max(0.0, abs(12 * np.log2(judge.pitch(e) / calm_pitch)) - COMFORTABLE_SHIFT)
                        - judge.tone(e, wanted)[0]
                    ))
                    pool += found[: 3 if args.only else 1 if rank else 2]
            first = sorted(
                ((audition(join(LAYOUTS[0][0], e)), e) for e in map(encoder, pool)), key=lambda r: -r[0][0]
            )
            tried = [result for result, _ in first]
            turns = (LAYOUTS[1:],) * 3 if args.only else (LAYOUTS[1:], LAYOUTS[3:4])
            for (_, excerpt), layouts in zip(first, turns):
                tried += [audition(join(layout, excerpt), hold) for layout, hold in layouts]
            best = max(tried, key=lambda result: result[0])
        _, voices[emotion], holds[emotion], hit, same, shift, errors, loud = best
        gains[emotion] = round(float(np.clip(loudness - 20 * np.log10(loud), -12, 14)), 1)
        print(f"  {emotion:12} same voice {same:.0%}, recognised {hit:.0%}, "
              f"pitch {shift:+.1f}, word errors {errors:.0%}, hold {holds[emotion]}", flush=True)

    # 3. Eight bits per value are plenty.
    everything = np.concatenate(list(voices.values()))
    low, high = everything.min(0), everything.max(0)
    span = np.maximum(high - low, 1e-6)
    packed = {e: np.round((v - low) / span * 255).astype(np.uint8) for e, v in voices.items()}
    np.savez_compressed(
        CAST_DIR / f"{args.name}.npz",
        _low=low.astype(np.float32), _span=span.astype(np.float32), **packed,
    )
    np.save(CAST_DIR / "voice_space.npy", encoder.space.astype(np.float16))
    entry = {"speaker": f"EARS {args.speaker.name}", "speed": args.speed, "seed": seed,
             "gain_db": gains, "hold": {e: hold for e, hold in holds.items() if hold}}
    index = CAST_DIR / "cast.json"
    cast = json.loads(index.read_text("utf-8"))
    cast["voices"][args.name] = entry
    index.write_text(json.dumps(cast, indent=1) + "\n", "utf-8")


if __name__ == "__main__":
    main()
