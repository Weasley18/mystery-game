"""Turn the CMU Pronouncing Dictionary into the mouth-shape dictionary.

    python tools/voice/build_said.py cmudict.dict

github.com/cmusphinx/cmudict (BSD-2-Clause) -> app/voice/said.txt.gz
"""

from __future__ import annotations

import gzip
import re
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parents[2] / "app/voice/said.txt.gz"
SHAPES = {
    "P": "p", "B": "p", "M": "p", "F": "f", "V": "f", "TH": "t", "DH": "t", "T": "d", "D": "d",
    "K": "k", "G": "k", "NG": "n", "N": "n", "L": "n", "CH": "c", "JH": "c", "SH": "c", "ZH": "c",
    "S": "s", "Z": "s", "R": "r", "ER": "r", "HH": "", "W": "u", "Y": "i",
    "AA": "a", "AE": "a", "AH": "a", "AY": "ai", "AW": "au", "EH": "e", "EY": "ei", "IH": "i",
    "IY": "i", "AO": "o", "OW": "ou", "OY": "oi", "UH": "u", "UW": "u",
}  # fmt: skip


def main() -> None:
    lines = [""]
    for entry in Path(sys.argv[1]).read_text("utf-8").splitlines():
        word, *sounds = entry.split(" #")[0].split()
        if not re.fullmatch(r"[a-z']+", word):  # "read(2)" and the like: first one wins
            continue
        said = ""
        for sound in sounds:
            shape = SHAPES[sound.rstrip("012")]
            if sound.endswith("1"):
                shape = shape[0].upper() + shape[1:]
            if shape and not (said and said[-1] == shape[0]):
                said += shape
        lines.append(f"{word} {said}")
    OUT.write_bytes(gzip.compress("\n".join([*lines, ""]).encode("ascii"), 9, mtime=0))
    print(len(lines) - 1, "words,", OUT.stat().st_size // 1024, "KB")


if __name__ == "__main__":
    main()
