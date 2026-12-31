"""Where voice models live, and whether this machine can hold them."""

from __future__ import annotations

import os
from pathlib import Path

MODELS_DIR = Path(os.getenv("VOICE_MODELS_DIR") or "data/voice-models")
SPEAK_DIR = MODELS_DIR / "pocket-tts"
LISTEN_DIR = MODELS_DIR / "sense-voice"
CAST_DIR = Path(__file__).resolve().parent / "cast"
TONE_WEIGHTS = Path(__file__).resolve().parent / "tone.npz"

SPEAK_FILES = (
    "lm_flow.int8.onnx",
    "lm_main.int8.onnx",
    "encoder.onnx",
    "decoder.int8.onnx",
    "text_conditioner.onnx",
    "vocab.json",
    "token_scores.json",
)
LISTEN_FILES = ("model.int8.onnx", "tokens.txt")


def installed(folder: Path, files: tuple[str, ...]) -> bool:
    return all((folder / name).is_file() for name in files)


def memory_limit_mb() -> int | None:
    """Memory this process may use: the container limit when there is one."""
    for path in ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory/memory.limit_in_bytes"):
        try:
            raw = Path(path).read_text().strip()
        except OSError:
            continue
        if raw.isdigit() and int(raw) < 1 << 50:
            return int(raw) >> 20
    try:
        return (os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")) >> 20
    except (ValueError, OSError, AttributeError):
        return None
