"""Find the moments in each motion-capture clip when a gesture lands.

    python tools/stage/strokes.py

People stop a gesture's stroke on the word they stress. To do the same, the stage has
to know where the strokes in the recordings are, and where the hands are at any time,
so it can slip from one clip to another without the arms jumping.

Reads frontend/public/stage/anims.* and one character for the skeleton, and writes
frontend/public/stage/strokes.json:

    { clip: { "hits": [[seconds, strength 0..1], ...], "hands": base64 } }

`hands` holds six signed bytes per frame: left and right hand in the chest's frame,
in units of 1 cm.
"""

from __future__ import annotations

import base64
import json
import struct
from pathlib import Path

import numpy as np

STAGE = Path(__file__).resolve().parents[2] / "frontend/public/stage"


def skeleton(path: Path) -> dict[str, dict]:
    data = path.read_bytes()
    length = struct.unpack_from("<I", data, 12)[0]
    nodes = json.loads(data[20 : 20 + length])["nodes"]
    bones = {}
    for i, node in enumerate(nodes):
        bones[node.get("name", str(i))] = {
            "at": np.array(node.get("translation", [0, 0, 0]), float),
            "turn": np.array(node.get("rotation", [0, 0, 0, 1]), float),
            "parent": None,
        }
    for i, node in enumerate(nodes):
        for child in node.get("children", []):
            bones[nodes[child].get("name", str(child))]["parent"] = node.get("name", str(i))
    return bones


def multiply(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    ax, ay, az, aw = np.moveaxis(a, -1, 0)
    bx, by, bz, bw = np.moveaxis(b, -1, 0)
    return np.stack([
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
        aw * bw - ax * bx - ay * by - az * bz,
    ], -1)


def rotate(q: np.ndarray, v: np.ndarray) -> np.ndarray:
    u, w = q[..., :3], q[..., 3:]
    t = 2 * np.cross(u, v)
    return v + w * t + np.cross(u, t)


def smooth(values: np.ndarray, width: int) -> np.ndarray:
    kernel = np.hanning(width + 2)[1:-1]
    kernel /= kernel.sum()
    padded = np.pad(values, ((width // 2, width // 2), (0, 0)), "edge")
    return np.stack([np.convolve(padded[:, k], kernel, "valid") for k in range(values.shape[1])], 1)


def main() -> None:
    bones = skeleton(STAGE / "cast/vale.glb")
    head = json.loads((STAGE / "anims.json").read_text())
    data = (STAGE / "anims.bin").read_bytes()
    names, rate = head["bones"], head["fps"]
    slot = {name: i for i, name in enumerate(names)}
    found = {}
    for clip, info in head["clips"].items():
        frames = info["frames"]
        turns = np.frombuffer(data, "<i2", frames * len(names) * 4, info["offset"])
        turns = turns.reshape(frames, len(names), 4) / 32767.0
        done: dict[str, tuple[np.ndarray, np.ndarray]] = {}

        def world(name: str) -> tuple[np.ndarray, np.ndarray]:
            if name not in done:
                bone = bones[name]
                turn = turns[:, slot[name]] if name in slot else np.tile(bone["turn"], (frames, 1))
                place = np.tile(bone["at"], (frames, 1))
                if bone["parent"]:
                    p, q = world(bone["parent"])
                    place, turn = p + rotate(q, place), multiply(q, turn)
                done[name] = place, turn / np.linalg.norm(turn, axis=1, keepdims=True)
            return done[name]

        chest, chest_turn = world(next(n for n in bones if n.endswith("Spine2")))
        back = chest_turn * [-1, -1, -1, 1]
        hands = []
        for side in "LR":
            place, _ = world(next(n for n in bones if n.endswith(f"{side} Hand")))
            hands.append(rotate(back, place - chest))
        hands = np.concatenate(hands, 1) / 100  # the characters are modelled in centimetres

        moving = smooth(hands, 3)
        speed = np.maximum(*(np.linalg.norm(np.gradient(moving[:, k : k + 3], axis=0), axis=1) * rate for k in (0, 3)))
        speed = smooth(speed[:, None], 3)[:, 0]
        least = max(0.12, 0.35 * np.percentile(speed, 97))
        hits = []
        for t in range(2, frames - 3):
            if speed[t] < least or speed[t] < speed[t - 2 : t + 3].max():
                continue
            # The stroke lands where the hand has lost most of its speed.
            end = t
            while end < frames - 1 and speed[end] > speed[t] * 0.4 and end - t < 7:
                end += 1
            if hits and end / rate - hits[-1][0] < 0.25:
                if speed[t] > hits[-1][1]:
                    hits[-1] = [end / rate, speed[t]]
                continue
            hits.append([end / rate, speed[t]])
        top = np.percentile([s for _, s in hits], 90) if hits else 1
        found[clip] = {
            "hits": [[round(t, 2), round(float(min(1, s / top)), 2)] for t, s in hits],
            "hands": base64.b64encode(np.clip(np.round(hands * 100), -127, 127).astype(np.int8).tobytes()).decode(),
        }
        if clip.startswith("talk"):
            gaps = np.diff([t for t, _ in hits])
            print(f"{clip:18} {len(hits):2} strokes, {np.median(gaps):.2f} s apart, fastest {max(s for _, s in hits):.1f} m/s, "
                  f"hands reach {np.abs(hands).max():.2f} m")
    (STAGE / "strokes.json").write_text(json.dumps(found, separators=(",", ":")) + "\n")
    print((STAGE / "strokes.json").stat().st_size // 1024, "KB")


if __name__ == "__main__":
    main()
