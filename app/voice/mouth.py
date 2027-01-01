"""How each word of a line is said, for the characters' lips and hands.

`shapes_for("The money!")` -> `["ta", "pAni"]`: one string per word as it stands in
the text, one letter per mouth shape. A capital marks the stressed vowel, which is
where gestures land.

    p  p b m      t  th        c  ch j sh    r  r er    i  ee i y
    f  f v        d  t d       s  s z        a  ah a    o  aw oh
                  k  k g       n  n l ng     e  e       u  oo w
"""

from __future__ import annotations

import gzip
import re
from functools import lru_cache
from pathlib import Path

_DICTIONARY = Path(__file__).parent / "said.txt.gz"

_ONES = (
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
    "fifteen sixteen seventeen eighteen nineteen"
).split()
_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()
_SCALES = ((10**9, "billion"), (10**6, "million"), (1000, "thousand"), (100, "hundred"))
_ORDINALS = {
    "one": "first", "two": "second", "three": "third", "five": "fifth", "eight": "eighth",
    "nine": "ninth", "twelve": "twelfth",
}
_SIGNS = {"$": "dollars", "£": "pounds", "€": "euros", "%": "percent", "&": "and"}
_SHORT = {"dr": "doctor", "mr": "mister", "mrs": "missus", "ms": "miz", "st": "saint"}

# For names and inventions the dictionary does not have. Longest match first.
_SPELLING = [
    ("tion", "cn"), ("sion", "cn"), ("ight", "aid"), ("ough", "o"), ("tch", "c"), ("sch", "sk"),
    ("th", "t"), ("sh", "c"), ("ch", "c"), ("ph", "f"), ("wh", "u"), ("ck", "k"), ("ng", "n"),
    ("qu", "ku"), ("kn", "n"), ("wr", "r"), ("oo", "u"), ("ee", "i"), ("ea", "i"), ("ie", "i"),
    ("ei", "e"), ("ai", "e"), ("ay", "ei"), ("ou", "au"), ("ow", "o"), ("oa", "o"), ("oi", "oi"),
    ("oy", "oi"), ("au", "o"), ("aw", "o"), ("ew", "u"), ("ue", "u"), ("er", "r"), ("ir", "r"),
    ("ur", "r"), ("ar", "ar"), ("or", "or"), ("a", "a"), ("e", "e"), ("i", "i"), ("o", "o"),
    ("u", "a"), ("y", "i"), ("b", "p"), ("p", "p"), ("m", "p"), ("f", "f"), ("v", "f"),
    ("t", "d"), ("d", "d"), ("n", "n"), ("l", "n"), ("r", "r"), ("k", "k"), ("g", "k"),
    ("c", "k"), ("x", "ks"), ("q", "k"), ("s", "s"), ("z", "s"), ("j", "c"), ("w", "u"), ("h", ""),
]  # fmt: skip


def shapes_for(text: str) -> list[str]:
    """One string per run of non-space characters in `text`."""
    return ["".join(map(_said, _words(token))) for token in text.split()]


def _words(token: str) -> list[str]:
    """What is read aloud for one token: `$50,000` -> fifty thousand dollars."""
    words: list[str] = []
    after = [_SIGNS[sign] for sign in token if sign in _SIGNS]
    for number, letters in re.findall(r"(\d[\d,]*)|([^\W\d_]+(?:['’][^\W\d_]+)*)", token):
        if number:
            words += _number(int(number.replace(",", "")))
        elif words and letters.lower() in ("st", "nd", "rd", "th") and re.search(r"\d", token):
            words[-1] = _ordinal(words[-1])
        else:
            word = letters.lower().replace("’", "'")
            words.append(_SHORT.get(word, word))
    return words + after


def _number(value: int) -> list[str]:
    if value < 20:
        return [_ONES[value]]
    if value < 100:
        rest = [_ONES[value % 10]] if value % 10 else []
        return [_TENS[value // 10], *rest]
    if 1100 <= value < 2000 and value % 100 > 9:  # a year
        return _number(value // 100) + _number(value % 100)
    for size, name in _SCALES:
        if value >= size:
            rest = _number(value % size) if value % size else []
            return [*_number(min(value // size, 999)), name, *rest]
    return []


def _ordinal(word: str) -> str:
    if word in _ORDINALS:
        return _ORDINALS[word]
    return word[:-1] + "ieth" if word.endswith("y") else word + "th"


@lru_cache(1)
def _dictionary() -> str:
    return gzip.decompress(_DICTIONARY.read_bytes()).decode("ascii")


@lru_cache(4096)
def _said(word: str) -> str:
    found = _look_up(word)
    if found is None and word.endswith("'s"):
        stem = _said(word[:-2])
        found = stem + "s"
    if found is None:
        for ending, sound in (("ing", "in"), ("ed", "d"), ("es", "s"), ("ly", "ni"), ("s", "s")):
            if word.endswith(ending) and len(word) > len(ending) + 2:
                stem = word[: -len(ending)]
                known = _look_up(stem) or _look_up(stem + "e")
                if known:
                    return known + sound
    return found if found is not None else _spelled(word)


def _look_up(word: str) -> str | None:
    # One string and a scan: a dict of this size would hold 20 MB for a few lookups a second.
    if not word.isascii():
        return None
    text = _dictionary()
    at = text.find(f"\n{word} ")
    if at < 0:
        return None
    begin = at + len(word) + 2
    return text[begin : text.index("\n", begin)]


def _spelled(word: str) -> str:
    rest = re.sub("[^a-z]", "", word)
    if len(rest) > 3 and rest.endswith("e"):
        rest = rest[:-1]
    said = ""
    while rest:
        letters, sound = next(rule for rule in _SPELLING if rest.startswith(rule[0]))
        said += sound if not said.endswith(sound) else ""
        rest = rest[len(letters) :]
    first = re.search("[aeiou]", said)
    if first:
        said = said[: first.start()] + first.group().upper() + said[first.end() :]
    return said
