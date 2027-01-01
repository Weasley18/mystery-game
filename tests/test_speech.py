"""Emotion-tagged speech parsing: the text a voice is given, and when."""

import pytest

from app.agents.counsel_agent import _DEFLECTION, stream_counsel
from app.speech import SegmentStream, segments_from_text, strip_tags, tagged_text
from app.tts.emotion import Emotion
from tests.fixtures import make_case

SPEECH = (
    "[grave] She was alone with him at nine. [indignant:3] And she lied about it! "
    "[measured] The ledger proves the debt. Mr. Harrington kept every page."
)


def test_tags_become_emotions_and_never_reach_the_text():
    parts = segments_from_text(SPEECH)
    assert [(p.emotion, p.intensity) for p in parts] == [
        (Emotion.GRAVE, 2),
        (Emotion.INDIGNANT, 3),
        (Emotion.MEASURED, 2),
    ]
    assert parts[0].text == "She was alone with him at nine."
    assert parts[2].text == "The ledger proves the debt. Mr. Harrington kept every page."


@pytest.mark.parametrize("size", [1, 3, 11, 400])
def test_chunk_size_does_not_change_the_result(size):
    stream, parts = SegmentStream(), []
    for start in range(0, len(SPEECH), size):
        parts += stream.feed(SPEECH[start : start + size])
    parts += stream.close()
    assert [p.text for p in parts] == [p.text for p in segments_from_text(SPEECH)]


def test_first_sentence_is_released_before_the_speech_ends():
    stream = SegmentStream()
    early = list(stream.feed("[grave] She was alone with him at nine. [ind"))
    assert [p.text for p in early] == ["She was alone with him at nine."]


def test_model_ignoring_the_format_still_speaks():
    parts = segments_from_text("[pauses] Look at the ledger. *hushed* It names her.")
    assert " ".join(p.text for p in parts) == "Look at the ledger. It names her."
    assert parts[0].emotion == Emotion.MEASURED
    assert parts[-1].emotion == Emotion.HUSHED


def test_untagged_text_is_one_measured_speech():
    parts = segments_from_text("The vial was hers. The debt was hers.")
    assert {p.emotion for p in parts} == {Emotion.MEASURED}


def test_round_trip_for_model_history():
    parts = segments_from_text(SPEECH)
    again = segments_from_text(tagged_text(parts))
    assert [(p.text, p.emotion, p.intensity) for p in again] == [
        (p.text, p.emotion, p.intensity) for p in parts
    ]
    assert "[" not in strip_tags(SPEECH)


async def _stream(monkeypatch, text):
    async def fake(messages, *, role="prosecution"):
        for word in text.split(" "):
            yield word + " "

    monkeypatch.setattr("app.agents.counsel_agent.stream_counsel_llm", fake)
    return [
        s
        async for s in stream_counsel(
            make_case(), "prosecution", mode="argue", conversation=[]
        )
    ]


async def test_streaming_stops_at_a_leak(monkeypatch):
    parts = await _stream(
        monkeypatch, "[grave] Consider the wine. [grave] My private brief says more. Never heard."
    )
    assert parts[0].text == "Consider the wine."
    assert parts[-1].text == _DEFLECTION
    assert not any("private brief" in p.text or "Never heard" in p.text for p in parts)


async def test_solution_cannot_leak_one_sentence_at_a_time(monkeypatch):
    first = make_case()["solution"].split(". ")[1] + "."
    parts = await _stream(monkeypatch, f"[grave] Listen well. [grave] {first}")
    assert parts[-1].text == _DEFLECTION


async def test_juror_tone_reaches_counsel(monkeypatch):
    seen = {}

    async def fake(messages, *, role="prosecution"):
        seen["system"] = messages[0]["content"]
        yield "[sympathetic] I hear you."

    monkeypatch.setattr("app.agents.counsel_agent.stream_counsel_llm", fake)
    async for _ in stream_counsel(
        make_case(), "defense", mode="qa", conversation=[], player_text="Why?", tone="angry"
    ):
        pass
    assert "sounds angry" in seen["system"]
