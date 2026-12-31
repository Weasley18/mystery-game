"""Turns lines of dialogue into audio clips, in the order players need them.

A clip is requested the moment its text is known and is addressed by the hash of
what is being said and how. The client can ask for it straight away: the
response streams while the voice is still being generated. Finished clips are
kept in memory as MP3, and their recipe is kept in Redis so any worker can
regenerate one after a restart.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import io
import itertools
import json
import logging
import os
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from typing import AsyncIterator, Awaitable, Callable

from app.tts.emotion import Emotion
from app.tts.ssml import Segment, build_ssml
from app.tts.voices import VOICE_PROFILES, VoiceProfile
from app.voice.paths import (
    LISTEN_DIR,
    LISTEN_FILES,
    SPEAK_DIR,
    SPEAK_FILES,
    TONE_WEIGHTS,
    installed,
    memory_limit_mb,
)

log = logging.getLogger(__name__)

# Lower runs first. The opening of a speech is what a player waits for, so the
# next speech's first line goes ahead of the current speech's later ones: those
# are far ahead of the listener already.
LIVE_OPENING, NEXT_OPENING, LIVE, SOON, IDLE = range(5)
_DROPPED = 9  # skipped by the players; generated only if someone asks again
_OPENING_LINES = 2


def priority_of(index: int, *, live: bool) -> int:
    """How urgent line `index` of a speech is."""
    if live:
        return LIVE_OPENING if index < _OPENING_LINES else LIVE
    return NEXT_OPENING if index == 0 else SOON

MAX_CLIPS = int(os.getenv("VOICE_CACHE_CLIPS", "300"))
MAX_LINE_CHARS = 600
# Models plus runtime, measured with a margin.
_SPEAK_MB, _LISTEN_MB = 1100, 900
_CLIP_WAIT = 30

# The self-hosted cast mapped onto Azure's styled voices.
_AZURE_CAST = {
    "judge": VOICE_PROFILES["judge"],
    "vale": VoiceProfile(voice="en-US-JaneNeural", rate_bias_pct=2, sentence_silence_ms=220),
    "okonkwo": VOICE_PROFILES["prosecution"],
    "cho": VoiceProfile(voice="en-US-JasonNeural", sentence_silence_ms=220),
    "mendez": VoiceProfile(voice="en-US-GuyNeural", rate_bias_pct=-3),
    "shah": VoiceProfile(voice="en-US-SaraNeural", rate_bias_pct=2),
    "ito": VoiceProfile(voice="en-US-NancyNeural", rate_bias_pct=-5),
}


@dataclass(frozen=True)
class Line:
    text: str
    voice: str
    emotion: str
    intensity: int

    @property
    def key(self) -> str:
        raw = json.dumps([self.text, self.voice, self.emotion, self.intensity])
        return hashlib.sha256(raw.encode()).hexdigest()[:32]


@dataclass
class _Clip:
    line: Line
    priority: int
    pcm: list[bytes] = field(default_factory=list)
    rate: int = 24_000
    mp3: bytes | None = None
    started: bool = False
    done: bool = False
    failed: bool = False
    listeners: int = 0
    news: asyncio.Event = field(default_factory=asyncio.Event)

    def announce(self) -> None:
        self.news.set()
        self.news = asyncio.Event()


class Interrupted(RuntimeError):
    """A more urgent line arrived; this one goes back in the queue."""


class VoiceUnavailable(RuntimeError):
    """This clip cannot be produced; the client should use its own voice."""


class VoiceService:
    def __init__(self) -> None:
        self._clips: OrderedDict[str, _Clip] = OrderedDict()
        self._queue: asyncio.PriorityQueue | None = None
        self._order = itertools.count()
        self._worker: asyncio.Task | None = None
        self._speaker = None
        self._listener = None
        self._mode = "browser"
        self._can_listen = False
        self._speak_pool: ThreadPoolExecutor | None = None
        self._listen_pool: ThreadPoolExecutor | None = None
        self._background: set[asyncio.Task] = set()

    # -- lifecycle --------------------------------------------------------- #

    @property
    def mode(self) -> str:
        return self._mode

    @property
    def can_listen(self) -> bool:
        return self._can_listen

    async def start(self) -> None:
        """Pick an engine and load it in the background so the server starts at once."""
        self._mode, self._can_listen = _choose()
        self._queue = asyncio.PriorityQueue()
        self._speak_pool = ThreadPoolExecutor(1, "voice-speak")
        self._listen_pool = ThreadPoolExecutor(1, "voice-listen")
        self._worker = asyncio.create_task(self._work())
        self._spawn(self._warm())
        log.info("voice: speaking=%s listening=%s", self._mode, self._can_listen)

    async def stop(self) -> None:
        if self._worker:
            self._worker.cancel()
        for task in list(self._background):
            task.cancel()
        if self._speaker is not None and self._mode == "azure":
            await self._speaker.aclose()
        for pool in (self._speak_pool, self._listen_pool):
            if pool:
                pool.shutdown(wait=False, cancel_futures=True)
        self._speaker = self._listener = self._worker = self._queue = None
        self._clips.clear()
        self._mode, self._can_listen = "browser", False

    def _spawn(self, coroutine) -> None:
        task = asyncio.create_task(coroutine)
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    async def _warm(self) -> None:
        loop = asyncio.get_running_loop()
        if self._can_listen:
            try:
                await loop.run_in_executor(self._listen_pool, self._load_listener)
            except Exception:
                log.exception("voice: the listening model failed to load")
                self._can_listen = False
        if self._mode == "local":
            # Loading takes seconds. Pay for it now, not on the first line of a trial.
            try:
                await loop.run_in_executor(self._speak_pool, self._load_speaker)
            except Exception:
                log.exception("voice: the speaking model failed to load, using browser voices")
                self._mode = "browser"

    def _load_listener(self):
        if self._listener is None:
            from app.voice.listen import Listener

            self._listener = Listener()
        return self._listener

    def _load_speaker(self):
        if self._speaker is None:
            if self._mode == "local":
                from app.voice.local import LocalVoice

                self._speaker = LocalVoice()
            else:
                from app.tts.azure import AzureSpeechClient

                self._speaker = AzureSpeechClient(
                    os.environ["AZURE_SPEECH_KEY"], os.environ["AZURE_SPEECH_REGION"]
                )
        return self._speaker

    # -- speaking ---------------------------------------------------------- #

    def say(self, line: Line, priority: int = LIVE) -> str | None:
        """Queue a line. Returns its clip id, or None when the browser should speak."""
        if self._mode == "browser" or self._queue is None or not line.text.strip():
            return None
        if len(line.text) > MAX_LINE_CHARS:
            return None
        key = line.key
        clip = self._clips.get(key)
        if clip is not None and not clip.failed:
            self._clips.move_to_end(key)
            if priority < clip.priority:
                clip.priority = priority
                if not clip.started:
                    self._queue.put_nowait((priority, next(self._order), key))
            return key
        self._clips[key] = _Clip(line=line, priority=priority)
        self._queue.put_nowait((priority, next(self._order), key))
        self._spawn(self._remember(key, line))
        self._evict()
        return key

    def drop(self, keys: list[str | None]) -> None:
        """Players moved on: stop spending time on these lines."""
        for key in keys:
            clip = self._clips.get(key) if key else None
            if clip is not None and not clip.done:
                clip.priority = _DROPPED

    def _should_yield(self, clip: _Clip) -> bool:
        """Checked while a line is generated. Never cuts one somebody is hearing."""
        if clip.listeners:
            return False
        if clip.priority == _DROPPED:
            return True
        waiting = self._queue._queue[0][0] if self._queue and self._queue._queue else None
        return waiting is not None and waiting <= NEXT_OPENING and waiting < clip.priority

    def _evict(self) -> None:
        excess = len(self._clips) - MAX_CLIPS
        for key in [k for k, c in self._clips.items() if c.done][: max(0, excess)]:
            del self._clips[key]

    async def _remember(self, key: str, line: Line) -> None:
        from app.redis_state import GAME_TTL_SECONDS, get_redis

        try:
            await get_redis().set(f"voice:{key}", json.dumps(asdict(line)), ex=GAME_TTL_SECONDS)
        except Exception:
            log.warning("voice: could not store the recipe for %s", key)

    async def _recall(self, key: str) -> _Clip | None:
        from app.redis_state import get_redis

        raw = await get_redis().get(f"voice:{key}")
        if not raw:
            return None
        self.say(Line(**json.loads(raw)), LIVE_OPENING)
        return self._clips.get(key)

    async def _work(self) -> None:
        loop = asyncio.get_running_loop()
        while True:
            priority, _, key = await self._queue.get()
            clip = self._clips.get(key)
            if clip is None or clip.started or priority != clip.priority:
                continue  # already done, dropped, or queued again at another priority
            clip.started = True
            try:
                speaker = await loop.run_in_executor(self._speak_pool, self._load_speaker)
                if self._mode == "local":
                    clip.rate = speaker.playback_rate(
                        clip.line.voice, Emotion.coerce(clip.line.emotion)
                    )
                    await loop.run_in_executor(
                        self._speak_pool, self._speak_local, speaker, clip, loop
                    )
                    await asyncio.sleep(0)  # let the last pieces land
                    clip.mp3 = await loop.run_in_executor(
                        self._speak_pool, _to_mp3, b"".join(clip.pcm), clip.rate
                    )
                else:
                    clip.mp3 = await self._speak_azure(speaker, clip.line)
            except asyncio.CancelledError:
                raise
            except Interrupted:
                await asyncio.sleep(0)
                clip.started = False
                clip.pcm.clear()
                if clip.priority != _DROPPED:
                    self._queue.put_nowait((clip.priority, next(self._order), key))
                continue
            except Exception:
                log.exception("voice: could not speak a line")
                clip.failed = True
            clip.done = True
            clip.announce()

    def _speak_local(self, speaker, clip: _Clip, loop) -> None:
        def deliver(piece: bytes) -> None:
            clip.pcm.append(piece)
            clip.announce()

        line = clip.line
        speaker.speak(
            line.text,
            line.voice,
            Emotion.coerce(line.emotion),
            line.intensity,
            lambda piece: loop.call_soon_threadsafe(deliver, piece),
            should_stop=lambda: self._should_yield(clip),
        )

    @staticmethod
    async def _speak_azure(speaker, line: Line) -> bytes:
        profile = _AZURE_CAST.get(line.voice, VOICE_PROFILES["narrator"])
        styles = await speaker.supported_styles(profile.voice)
        segment = Segment(line.text, Emotion.coerce(line.emotion), line.intensity)
        return await speaker.synthesize(build_ssml([segment], profile, supported_styles=styles))

    async def open(
        self, key: str, gone: Callable[[], Awaitable[bool]] | None = None
    ) -> tuple[str, dict[str, str], AsyncIterator[bytes] | bytes]:
        """(content type, headers, body). Streams raw PCM until the MP3 is ready.

        `gone` tells whether the listener has hung up. Clients ask for lines well
        before they are heard, so a skipped speech leaves requests waiting here.
        """
        clip = self._clips.get(key) or await self._recall(key)
        if clip is None:
            raise KeyError(key)
        async with asyncio.timeout(_CLIP_WAIT):
            while not clip.done and not clip.pcm:
                if clip.priority > LIVE:
                    self.say(clip.line, LIVE)
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(clip.news.wait(), 0.25)
                if gone is not None and await gone():
                    raise VoiceUnavailable(key)
        if clip.failed and not clip.pcm:
            raise VoiceUnavailable(key)
        if clip.mp3 is not None:
            return "audio/mpeg", {}, clip.mp3
        return "audio/pcm", {"X-Sample-Rate": str(clip.rate)}, self._live(clip)

    @staticmethod
    async def _live(clip: _Clip) -> AsyncIterator[bytes]:
        sent = 0
        clip.listeners += 1
        try:
            while True:
                news = clip.news
                while sent < len(clip.pcm):
                    yield clip.pcm[sent]
                    sent += 1
                if clip.done:
                    return
                await asyncio.wait_for(news.wait(), _CLIP_WAIT)
        finally:
            clip.listeners -= 1

    # -- listening --------------------------------------------------------- #

    async def hear(self, wav: bytes):
        if not self._can_listen:
            raise VoiceUnavailable("listening")
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(
            self._listen_pool, lambda: self._load_listener().hear(wav)
        )


def _choose() -> tuple[str, bool]:
    """Best engine this machine can run: (speaking mode, can listen)."""
    wanted = (os.getenv("VOICE_ENGINE") or "auto").strip().lower()
    memory = memory_limit_mb()
    room = memory if memory is not None else 1 << 20
    speak_ready = installed(SPEAK_DIR, SPEAK_FILES)
    listen_ready = installed(LISTEN_DIR, LISTEN_FILES) and TONE_WEIGHTS.is_file()
    azure_ready = bool(os.getenv("AZURE_SPEECH_KEY") and os.getenv("AZURE_SPEECH_REGION"))

    if wanted == "browser":
        return "browser", False
    if wanted == "local":
        if not speak_ready:
            log.warning("voice: models missing, run `python -m app.voice.setup`")
        return ("local" if speak_ready else "browser"), listen_ready
    if wanted == "azure":
        return ("azure" if azure_ready else "browser"), listen_ready and room >= _LISTEN_MB

    if speak_ready and room >= _SPEAK_MB:
        return "local", listen_ready and room >= _SPEAK_MB + 400
    if speak_ready:
        log.warning("voice: %s MB of memory is too little for the local voices", memory)
    if azure_ready:
        return "azure", listen_ready and room >= _LISTEN_MB
    return "browser", listen_ready and room >= _LISTEN_MB


def _to_mp3(pcm: bytes, rate: int, standard: int = 24_000) -> bytes:
    import numpy as np
    import soundfile

    out = io.BytesIO()
    samples = np.frombuffer(pcm, "<i2").astype("float32") / 32768
    if rate != standard and len(samples):
        # MP3 only allows standard rates, so the shift is baked in here.
        length = round(len(samples) * standard / rate)
        spectrum = np.fft.rfft(samples)
        bins = length // 2 + 1
        resized = np.zeros(bins, spectrum.dtype)
        kept = min(bins, len(spectrum))
        resized[:kept] = spectrum[:kept]
        samples = np.fft.irfft(resized, length).astype("float32") * (length / len(samples))
        samples = np.clip(samples, -1, 1)
    soundfile.write(out, samples, standard, format="MP3", subtype="MPEG_LAYER_III")
    return out.getvalue()


voice = VoiceService()
