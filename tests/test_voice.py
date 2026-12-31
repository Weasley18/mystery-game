"""Voice service: ordering, streaming, caching and fallbacks, with a fake engine."""

import asyncio
import io
import json
import wave

import numpy as np
import pytest

from app.tts.emotion import Emotion
from app.voice import service as voice_service
from app.voice.paths import CAST_DIR
from app.voice.service import (
    IDLE,
    LIVE,
    LIVE_OPENING,
    SOON,
    Interrupted,
    Line,
    VoiceService,
    VoiceUnavailable,
    priority_of,
)

pytest.importorskip("soundfile")


class FakeSpeaker:
    def playback_rate(self, voice, emotion):
        return 22_680

    def __init__(self, gate=None):
        self.spoken = []
        self.gate = gate

    def speak(self, text, voice, emotion, intensity, on_audio, should_stop=lambda: False):
        self.spoken.append(text)
        if text == "broken":
            raise RuntimeError("no voice")
        tone = (np.sin(np.arange(4800) / 9) * 9000).astype("<i2").tobytes()
        on_audio(tone)
        if self.gate:
            self.gate.wait(5)
        if should_stop():
            raise Interrupted
        on_audio(tone)


class FakeRedis:
    def __init__(self):
        self.data = {}

    async def set(self, key, value, ex=None):
        self.data[key] = value

    async def get(self, key):
        return self.data.get(key)


@pytest.fixture
async def service(monkeypatch):
    redis = FakeRedis()
    monkeypatch.setattr("app.redis_state.get_redis", lambda: redis)
    monkeypatch.setattr(voice_service, "_choose", lambda: ("local", False))
    made = VoiceService()
    made._speaker = FakeSpeaker()
    made.redis = redis
    await made.start()
    yield made
    await made.stop()


def line(text, emotion="grave"):
    return Line(text, "vale", emotion, 2)


async def _read(body):
    return body if isinstance(body, bytes) else b"".join([piece async for piece in body])


async def _finished(service, key):
    while not service._clips[key].done:
        await asyncio.sleep(0.005)


async def test_first_listener_streams_and_later_ones_get_mp3(service):
    import threading

    service._speaker.gate = threading.Event()
    key = service.say(line("She was alone with him."))
    media_type, headers, body = await service.open(key)
    assert media_type == "audio/pcm"
    assert headers["X-Sample-Rate"] == "22680"
    first = await anext(body)
    assert len(first) == 9600
    service._speaker.gate.set()
    assert len(await _read(body)) == 9600
    await _finished(service, key)
    media_type, _, body = await service.open(key)
    assert media_type == "audio/mpeg"
    assert len(body) > 500
    assert service._speaker.spoken == ["She was alone with him."]


async def test_the_same_line_is_only_voiced_once(service):
    keys = {service.say(line("Order.")), service.say(line("Order."))}
    assert len(keys) == 1
    assert service.say(line("Order.", "indignant")) not in keys


async def test_live_lines_overtake_prepared_ones(service):
    import threading

    service._speaker.gate = threading.Event()
    service.say(line("now playing"), LIVE)
    await asyncio.sleep(0.05)
    service.say(line("opening, just in case"), IDLE)
    service.say(line("next argument"), SOON)
    last = service.say(line("answer to a juror"), LIVE)
    service._speaker.gate.set()
    await _finished(service, last)
    for key in list(service._clips):
        await _finished(service, key)
    assert service._speaker.spoken == [
        "now playing",
        "answer to a juror",
        "next argument",
        "opening, just in case",
    ]


async def test_an_urgent_line_interrupts_a_prepared_one(service):
    import threading

    gate = service._speaker.gate = threading.Event()
    prepared = service.say(line("next argument, second line"), SOON)
    await asyncio.sleep(0.05)
    answer = service.say(line("answer to a juror"), LIVE_OPENING)
    gate.set()
    await _finished(service, answer)
    await _finished(service, prepared)
    assert service._speaker.spoken == [
        "next argument, second line",
        "answer to a juror",
        "next argument, second line",
    ]
    assert len(service._clips[prepared].pcm) == 2  # nothing left over from the first try


async def test_skipped_lines_are_dropped_but_can_come_back(service):
    import threading

    gate = service._speaker.gate = threading.Event()
    service.say(line("now playing"), LIVE_OPENING)
    await asyncio.sleep(0.05)
    skipped = service.say(line("nobody will hear this"), LIVE)
    service.drop([skipped, None])
    last = service.say(line("the next speaker"), LIVE)
    gate.set()
    await _finished(service, last)
    await asyncio.sleep(0.02)
    assert "nobody will hear this" not in service._speaker.spoken
    _, _, body = await service.open(skipped)
    assert await _read(body)


def test_the_next_opening_line_goes_before_later_lines():
    order = [priority_of(0, live=True), priority_of(0, live=False), priority_of(4, live=True), priority_of(4, live=False)]
    assert order == sorted(order)


async def test_a_clip_survives_a_restart(service):
    key = service.say(line("Exhibit A."))
    await _finished(service, key)
    service._clips.clear()
    _, _, body = await service.open(key)
    assert await _read(body)


async def test_failures_are_reported_not_hung(service):
    key = service.say(line("broken"))
    with pytest.raises(VoiceUnavailable):
        await service.open(key)
    with pytest.raises(KeyError):
        await service.open("0" * 32)


def test_browser_mode_makes_no_clips():
    assert VoiceService().say(line("Order.")) is None


def test_small_machines_do_not_load_the_models(monkeypatch):
    monkeypatch.setenv("VOICE_ENGINE", "auto")
    monkeypatch.delenv("AZURE_SPEECH_KEY", raising=False)
    monkeypatch.setattr(voice_service, "installed", lambda *_: True)
    monkeypatch.setattr(voice_service, "memory_limit_mb", lambda: 512)
    assert voice_service._choose() == ("browser", False)
    monkeypatch.setattr(voice_service, "memory_limit_mb", lambda: 4096)
    assert voice_service._choose() == ("local", True)


def test_every_character_can_play_every_emotion():
    from app.scenarios import list_scenarios

    cast = json.loads((CAST_DIR / "cast.json").read_text("utf-8"))
    needed = {
        s["stage"]["cast"][role]
        for s in list_scenarios()
        for role in ("judge", "prosecution", "defense")
    }
    assert needed <= set(cast["voices"])
    for voice in cast["voices"].values():
        assert set(voice["takes"]) == {e.value for e in Emotion}
        for take in voice["takes"].values():
            assert (CAST_DIR / take["file"]).is_file()


def test_unusable_recordings_are_refused():
    from app.voice.listen import ListenError, read_wav

    with pytest.raises(ListenError):
        read_wav(b"not a recording")
    silent = io.BytesIO()
    with wave.open(silent, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(16_000)
        out.writeframes(b"\0\0" * 16_000)
    with pytest.raises(ListenError):
        read_wav(silent.getvalue())
