"""Turn a counsel model's token stream into speakable, emotion-tagged segments.

The model is asked to open every sentence with a delivery tag such as
``[indignant:3]``. Tokens arrive in arbitrary chunks, so this parser holds text
back only until a sentence is certainly finished and then releases it, which is
what lets a voice start while the rest of the speech is still being written.

It never raises on bad model output: a missing or unknown tag keeps the previous
emotion, and stray stage directions are dropped rather than read aloud.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, Iterator

from app.tts.emotion import Emotion, is_emotion_label
from app.tts.ssml import Segment, sanitize, split_sentences

__all__ = [
    "SegmentStream",
    "TAG_INSTRUCTIONS",
    "strip_tags",
    "tagged_text",
    "segments_from_text",
]

TAG_INSTRUCTIONS = """\
DELIVERY: your words are spoken aloud by an actor. Begin EVERY sentence with one
tag in square brackets naming how it is said, optionally with a strength 1-3:
[measured] [confident] [indignant] [scornful] [grave] [urgent] [sympathetic]
[hushed] [triumphant] [rattled]. Example: [grave] She was alone with him.
[indignant:3] And she lied about it!
Let the emotion move with the argument and use at least two different tags.
Write plain spoken English: short sentences, no markdown, no lists, no stage
directions, and never mention the tags.
"""

# "[indignant:3]" - also tolerates "(grave)" and "*hushed*" when they open a sentence.
_TAG = re.compile(r"\[\s*([A-Za-z][A-Za-z _-]{2,24})\s*(?::\s*([1-3]))?\s*\]")
_LOOSE_TAG = re.compile(r"^\s*[(*]\s*([A-Za-z][A-Za-z _-]{2,24})\s*(?::\s*([1-3]))?\s*[)*]\s*")
_BRACKETED = re.compile(r"\[[^\]]{0,60}\]")

# Later sentences that share an emotion are joined up to this length: the voice
# phrases better with context, and there are fewer seams between clips.
_JOIN_CHARS = 150

_MARK = "\u2063"  # invisible separator, never produced by the model


@dataclass
class _Tag:
    emotion: Emotion = Emotion.MEASURED
    intensity: int = 2


def strip_tags(text: str) -> str:
    """Text as the jury reads it."""
    return sanitize(_BRACKETED.sub(" ", text or ""))


def tagged_text(segments: Iterable[Segment]) -> str:
    """Text as the model should see its own past turns, so it keeps tagging."""
    return " ".join(f"[{s.emotion.value}:{s.intensity}] {s.text}" for s in segments)


class SegmentStream:
    """Feed text in, get finished `Segment`s out."""

    def __init__(self) -> None:
        self._buffer = ""
        self._tag = _Tag()
        self._held: Segment | None = None
        self._released = 0

    def feed(self, chunk: str) -> Iterator[Segment]:
        self._buffer += chunk
        yield from self._drain(final=False)

    def close(self) -> Iterator[Segment]:
        yield from self._drain(final=True)
        if self._held is not None:
            yield self._release(self._held)
            self._held = None

    # -- internals -------------------------------------------------------- #

    def _drain(self, *, final: bool) -> Iterator[Segment]:
        while True:
            match = _TAG.search(self._buffer)
            if match:
                yield from self._sentences(self._buffer[: match.start()], final=True)
                self._apply(match.group(1), match.group(2))
                self._buffer = self._buffer[match.end():]
                continue
            break

        if final:
            yield from self._sentences(self._buffer, final=True)
            self._buffer = ""
            return

        # An unclosed "[" may be a tag still arriving: keep it in the buffer.
        cut = self._buffer.rfind("[")
        ready, waiting = (
            (self._buffer[:cut], self._buffer[cut:]) if cut >= 0 else (self._buffer, "")
        )
        ready = _BRACKETED.sub(" ", ready)
        if waiting:
            # A tag always follows a finished sentence.
            yield from self._sentences(ready, final=True)
            self._buffer = waiting
            return
        # The marker shows whether the splitter accepts the final full stop:
        # "nine. |" ends a sentence, "Mr. |" does not.
        *finished, rest = split_sentences(ready + _MARK) or [_MARK]
        for sentence in finished:
            yield from self._sentence(sentence)
        self._buffer = rest.removesuffix(_MARK)

    def _sentences(self, text: str, *, final: bool) -> Iterator[Segment]:
        for sentence in split_sentences(_BRACKETED.sub(" ", text)):
            yield from self._sentence(sentence)

    def _sentence(self, sentence: str) -> Iterator[Segment]:
        loose = _LOOSE_TAG.match(sentence)
        if loose and is_emotion_label(loose.group(1)):
            self._apply(loose.group(1), loose.group(2))
            sentence = sentence[loose.end():]
        sentence = sanitize(sentence).strip("*_ ")
        if not re.search(r"\w", sentence):
            return
        segment = Segment(
            text=sentence, emotion=self._tag.emotion, intensity=self._tag.intensity
        )
        if self._released == 0 and self._held is None:
            yield self._release(segment)  # the opening line never waits
            return
        held = self._held
        if held is None:
            self._held = segment
            return
        same = held.emotion == segment.emotion and held.intensity == segment.intensity
        if same and len(held.text) + len(segment.text) < _JOIN_CHARS:
            held.text = f"{held.text} {segment.text}"
            return
        yield self._release(held)
        self._held = segment

    def _release(self, segment: Segment) -> Segment:
        self._released += 1
        return segment

    def _apply(self, label: str, intensity: str | None) -> None:
        if not is_emotion_label(label):
            return  # "[pauses]" and friends: drop it, keep the current emotion
        self._tag = _Tag(
            emotion=Emotion.coerce(label, self._tag.emotion),
            intensity=int(intensity) if intensity else 2,
        )


def segments_from_text(text: str) -> list[Segment]:
    stream = SegmentStream()
    return [*stream.feed(text), *stream.close()]
