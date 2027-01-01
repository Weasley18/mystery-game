"""Download the free voice models (about 260 MB, once).

    python -m app.voice.setup
"""

from __future__ import annotations

import argparse
import shutil
import sys
import tarfile
import tempfile
from pathlib import Path

import httpx

from app.voice.paths import (
    LISTEN_DIR,
    LISTEN_FILES,
    SPEAK_DIR,
    SPEAK_FILES,
    installed,
)

_RELEASES = "https://github.com/k2-fsa/sherpa-onnx/releases/download"
PACKS = {
    "speaking": (
        f"{_RELEASES}/tts-models/sherpa-onnx-pocket-tts-int8-2026-01-26.tar.bz2",
        SPEAK_DIR,
        SPEAK_FILES,
    ),
    "listening": (
        f"{_RELEASES}/asr-models/"
        "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17.tar.bz2",
        LISTEN_DIR,
        LISTEN_FILES,
    ),
}


def fetch(name: str, *, force: bool = False) -> None:
    url, folder, files = PACKS[name]
    if installed(folder, files) and not force:
        print(f"{name}: already installed in {folder}")
        return
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder.parent) as scratch:
        archive = Path(scratch) / "pack.tar.bz2"
        with httpx.stream("GET", url, follow_redirects=True, timeout=60) as response:
            response.raise_for_status()
            total = int(response.headers.get("content-length") or 0)
            done, shown = 0, -1
            with archive.open("wb") as out:
                for chunk in response.iter_bytes(1 << 20):
                    out.write(chunk)
                    done += len(chunk)
                    percent = done * 100 // total if total else 0
                    if percent // 10 != shown:
                        shown = percent // 10
                        print(f"{name}: {percent}%", flush=True)
        wanted = {*files, "LICENSE", "README.md"}
        with tarfile.open(archive) as tar:
            for member in tar:
                # Only known file names, written by us: no paths from the archive.
                base = Path(member.name).name
                if member.isfile() and base in wanted:
                    source = tar.extractfile(member)
                    with (folder / base).open("wb") as target:
                        shutil.copyfileobj(source, target)
    if not installed(folder, files):
        raise SystemExit(f"{name}: the download is missing files, try again with --force")
    print(f"{name}: installed in {folder}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", choices=sorted(PACKS))
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    for name in [args.only] if args.only else PACKS:
        fetch(name, force=args.force)


if __name__ == "__main__":
    sys.exit(main())
