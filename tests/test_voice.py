"""Voice service: ordering, streaming, caching and fallbacks, with a fake engine."""

import asyncio
import io
import wave

import numpy as np
import pytest

from app.tts.emotion import Emotion
from app.voice import service as voice_service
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
    def playback_rate(self, voice):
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
    from app.voice.local import Cast

    cast = Cast()
    needed = {
        s["stage"]["cast"][role]
        for s in list_scenarios()
        for role in ("judge", "prosecution", "defense")
    }
    assert needed <= set(cast.voices)
    for name, entry in cast.voices.items():
        assert set(entry["gain_db"]) == {e.value for e in Emotion}
        for emotion in Emotion:
            voice = cast.voice(name, emotion.value)
            assert voice.shape[1] == 1024 and len(voice) > 40  # over three seconds, not one
    assert np.array_equal(cast.voice("nobody", "grave"), cast.voice("vale", "grave"))


def test_a_character_plays_at_one_speed_whatever_the_emotion():
    """A few percent of tape speed per emotion made one person sound like several."""
    import inspect

    from app.voice.local import LocalVoice

    assert list(inspect.signature(LocalVoice.playback_rate).parameters) == ["self", "voice"]


def test_a_loud_emotion_is_held_to_the_characters_calm_voice(monkeypatch):
    from app.voice import local

    asked = []

    class FakePocket:
        def __init__(self, *_):
            pass

        def speak(self, voice, text, seed, base=None, hold=0.0):
            asked.append((voice, seed, base, hold))
            yield np.full(4800, 0.2, np.float32)

    monkeypatch.setattr(local, "Pocket", FakePocket)
    speaker = local.LocalVoice()
    speaker._cast.voices["vale"] = {
        **speaker._cast.voices["vale"],
        "seed": 5,
        "hold": {"indignant": 0.25},
    }
    heard = []
    for emotion in (Emotion.INDIGNANT, Emotion.MEASURED):
        speaker.speak("She lied!", "vale", emotion, 2, heard.append)
    calm = speaker._cast.voice("vale", "measured")
    (angry, seed, base, hold), (voice, again, none, free) = asked
    assert seed == again == 5
    assert np.array_equal(base, calm) and hold == 0.25 and not np.array_equal(angry, calm)
    assert np.array_equal(voice, calm) and none is None and free == 0.0
    assert all(heard)


def test_words_are_split_for_the_best_total_score():
    from app.voice.pocket import _Tokenizer

    vocabulary = {"\u2581": 0, "\u2581the": 1, "\u2581key": 2, "\u2581k": 3, "ey": 4}
    vocabulary |= {f"<0x{byte:02X}>": 100 + byte for byte in range(256)}
    scores = {"\u2581": -5.0, "\u2581the": -1.0, "\u2581key": -3.0, "\u2581k": -1.0, "ey": -1.0}
    scores |= {f"<0x{byte:02X}>": 0.0 for byte in range(256)}
    split = _Tokenizer(vocabulary, scores)
    assert split("the  key") == [1, 3, 4]
    assert split("the \u00e9") == [1, 0, 100 + 0xC3, 100 + 0xA9]  # unknown letters as bytes


def test_abbreviations_are_spelled_out_for_the_voice_only():
    from app.voice.local import spoken_form

    assert spoken_form("Ask Dr. Hale about No. 4") == "Ask Doctor Hale about Number 4."
    assert spoken_form("No. He lied!") == "No. He lied!"


def test_every_word_says_how_the_mouth_moves_and_where_the_stress_falls():
    from app.voice.mouth import shapes_for

    line = "The money! He paid $50,000 at 9:40 on the 3rd \u2014 to Okonkwo's Zzorblax."
    said = shapes_for(line)
    assert len(said) == len(line.split())  # the client pairs them up by position
    by_word = dict(zip(line.split(), said))
    assert by_word["The"] == "ta"
    assert by_word["money!"] == "pAni"  # lips meet, open on the stressed vowel
    assert by_word["$50,000"] == "".join(shapes_for("fifty thousand dollars"))
    assert by_word["9:40"] == "".join(shapes_for("nine forty"))
    assert by_word["3rd"] == shapes_for("third")[0]
    assert by_word["\u2014"] == ""
    assert by_word["Zzorblax."]  # unknown words are sounded out
    assert set("".join(said).lower()) <= set("ptfdkcsnraeiou")


def test_a_line_starts_where_its_speech_starts():
    """The model may breathe for a second first; the character must not act to that."""
    from app.voice.local import _Shaper, speech_start

    rate, random = 24_000, np.random.default_rng(1)
    breath = random.normal(0, 0.012, int(1.2 * rate)).astype(np.float32)
    hiss = random.normal(0, 0.05, int(0.1 * rate)).astype(np.float32)  # "s"
    time = np.arange(int(0.6 * rate)) / rate
    vowel = sum(0.12 * np.sin(2 * np.pi * 140 * k * time) / k for k in range(1, 9)).astype(np.float32)
    assert speech_start(breath) is None
    take = np.concatenate([breath, np.zeros(1200, np.float32), hiss, vowel])
    start = speech_start(take) / rate
    assert 1.15 < start < 1.26  # after the breath, before the "s"

    heard: list[bytes] = []
    shaper = _Shaper(1.0, heard.append)
    for at in range(0, len(take), 9600):
        shaper.push(take[at : at + 9600])
    shaper.finish()
    assert 0.68 < len(b"".join(heard)) / 2 / rate < 0.95


def test_a_whisper_that_is_never_voiced_is_still_heard():
    from app.voice.local import _Shaper

    heard: list[bytes] = []
    shaper = _Shaper(1.0, heard.append)
    shaper.push(np.random.default_rng(2).normal(0, 0.02, 24_000).astype(np.float32))
    shaper.finish()
    assert len(b"".join(heard)) > 24_000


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
