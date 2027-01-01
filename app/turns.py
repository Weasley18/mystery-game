"""Live speech: who talks next, and getting their words to the jury quickly.

Three things make the court feel immediate:

* Counsel's words are broadcast sentence by sentence while they are written.
* The next argument is written, and voiced, while the current one is still being
  heard, so "next argument" usually has nothing left to wait for.
* Nothing here blocks the event loop, so one game never stalls another.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import secrets
import time
import weakref
from dataclasses import dataclass, field
from typing import AsyncIterator, Awaitable, Callable

from app.agents.counsel_agent import stream_counsel
from app.graph.nodes import DEBATE_SPEECHES, debate_role
from app.models import Case
from app.speech import tagged_text
from app.tts.emotion import Emotion
from app.tts.ssml import Segment
from app.voice import voice
from app.voice.mouth import shapes_for
from app.voice.service import IDLE, LIVE_OPENING, Line, priority_of

log = logging.getLogger(__name__)

PREPARE_NEXT = os.getenv("PREPARE_NEXT_ARGUMENT", "1").strip() not in ("0", "false", "no")
_PREPARED_TTL = 20 * 60

Send = Callable[[str, dict], Awaitable[None]]


@dataclass(eq=False)  # compared by identity, so it can be tracked weakly
class Turn:
    """One speech, possibly still being written."""

    role: str
    kind: str
    voice: str
    live: bool = True
    debate_round: int = 0
    id: str = field(default_factory=lambda: secrets.token_hex(6))
    segments: list[Segment] = field(default_factory=list)
    clips: list[str | None] = field(default_factory=list)
    done: bool = False
    error: BaseException | None = None
    born: float = field(default_factory=time.monotonic)
    task: asyncio.Task | None = None
    _news: asyncio.Event = field(default_factory=asyncio.Event)

    def add(self, segment: Segment) -> None:
        urgency = priority_of(len(self.segments), live=self.live)
        self.segments.append(segment)
        self.clips.append(voice.say(_line(segment, self.voice), urgency))
        self._ping()

    def finish(self, error: BaseException | None = None) -> None:
        self.error = error
        self.done = True
        self._ping()

    def _ping(self) -> None:
        self._news.set()
        self._news = asyncio.Event()

    def go_live(self) -> None:
        self.live = True
        for index, segment in enumerate(self.segments):
            voice.say(_line(segment, self.voice), priority_of(index, live=True))

    def retire(self) -> None:
        """The jury has moved on to another speaker."""
        voice.drop(self.clips)

    async def follow(self) -> AsyncIterator[dict]:
        """Every segment in order, waiting for ones that are not written yet."""
        index = 0
        while True:
            news = self._news
            while index < len(self.segments):
                yield self.public_segment(index)
                index += 1
            if self.done:
                if self.error is not None:
                    raise self.error
                return
            await news.wait()

    def public_segment(self, index: int) -> dict:
        return _public(self.segments[index], self.clips[index])

    @property
    def spoken(self) -> dict:
        """What the game graph stores once the speech is complete."""
        return {
            "text": " ".join(s.text for s in self.segments),
            "tagged": tagged_text(self.segments),
            "segments": [self.public_segment(i) for i in range(len(self.segments))],
        }


def _line(segment: Segment, voice_id: str) -> Line:
    return Line(segment.text, voice_id, segment.emotion.value, segment.intensity)


def _public(segment: Segment, clip: str | None) -> dict:
    return {
        "text": segment.text,
        "emotion": segment.emotion.value,
        "intensity": segment.intensity,
        "clip": clip,
        "said": shapes_for(segment.text),
    }


def voice_of(case: Case, role: str) -> str:
    return ((case.get("stage") or {}).get("cast") or {}).get(role) or role


class TurnEngine:
    def __init__(self) -> None:
        self._prepared: dict[str, Turn] = {}
        self._speaking: weakref.WeakValueDictionary[str, Turn] = weakref.WeakValueDictionary()
        self._locks: weakref.WeakValueDictionary[str, asyncio.Lock] = (
            weakref.WeakValueDictionary()
        )

    def lock(self, game_id: str) -> asyncio.Lock:
        """One change to a game at a time; games never wait for each other."""
        lock = self._locks.get(game_id)
        if lock is None:
            lock = self._locks[game_id] = asyncio.Lock()
        return lock

    def forget(self, game_id: str) -> None:
        turn = self._prepared.pop(game_id, None)
        if turn:
            turn.retire()
            if turn.task:
                turn.task.cancel()

    def _take_floor(self, game_id: str, turn: Turn) -> Turn:
        """A new speaker cuts the last one off, so their unheard lines can go."""
        before = self._speaking.get(game_id)
        if before is not None and before is not turn:
            before.retire()
        self._speaking[game_id] = turn
        return turn

    async def close(self) -> None:
        tasks = [t.task for t in self._prepared.values() if t.task]
        for game_id in list(self._prepared):
            self.forget(game_id)
        with contextlib.suppress(asyncio.CancelledError):
            await asyncio.gather(*tasks, return_exceptions=True)

    # -- arguments --------------------------------------------------------- #

    def prepare(self, game_id: str, state: dict) -> None:
        """Start writing the next argument before anyone asks for it."""
        if not PREPARE_NEXT or not _debate_open(state):
            return
        self._sweep()
        current = self._prepared.get(game_id)
        upcoming = int(state.get("debate_round") or 0)
        if current and current.debate_round == upcoming and current.error is None:
            return
        self.forget(game_id)
        self._prepared[game_id] = self._write_argument(state, live=False)

    def argument(self, game_id: str, state: dict) -> Turn:
        """The next argument: the prepared one when it fits, else a fresh one."""
        turn = self._prepared.pop(game_id, None)
        upcoming = int(state.get("debate_round") or 0)
        if turn and turn.debate_round == upcoming and turn.error is None:
            self._take_floor(game_id, turn).go_live()
            return turn
        if turn and turn.task:
            turn.retire()
            turn.task.cancel()
        return self._take_floor(game_id, self._write_argument(state, live=True))

    def _write_argument(self, state: dict, *, live: bool) -> Turn:
        done = int(state.get("debate_round") or 0)
        role = debate_role(done)
        return self._write(
            Turn(role, "argument", voice_of(state["case"], role), live, done),
            state,
            mode="argue",
        )

    # -- questions --------------------------------------------------------- #

    def answer(
        self, game_id: str, state: dict, role: str, question: str, tone: str | None
    ) -> Turn:
        turn = self._write(
            Turn(role, "qa", voice_of(state["case"], role)),
            state,
            mode="qa",
            player_text=question,
            tone=tone,
        )
        return self._take_floor(game_id, turn)

    def _write(self, turn: Turn, state: dict, **request) -> Turn:
        async def run() -> None:
            try:
                async for segment in stream_counsel(
                    state["case"],
                    turn.role,
                    conversation=list((state.get("messages") or {}).get(turn.role) or []),
                    **request,
                ):
                    turn.add(segment)
                if not turn.segments:
                    raise RuntimeError("counsel had nothing to say")
                turn.finish()
            except asyncio.CancelledError:
                turn.finish(RuntimeError("cancelled"))
                raise
            except Exception as exc:
                log.warning("counsel stream failed: %s", exc)
                turn.finish(exc)

        turn.task = asyncio.create_task(run())
        return turn

    def _sweep(self) -> None:
        old = time.monotonic() - _PREPARED_TTL
        for game_id in [g for g, t in self._prepared.items() if t.born < old]:
            self.forget(game_id)

    # -- the bench --------------------------------------------------------- #

    @staticmethod
    def bench(case: Case, lines: list[Segment], *, idle: bool = False) -> dict:
        """Something the judge says. The words are fixed, so no model is involved."""
        voice_id = voice_of(case, "judge")
        priority = IDLE if idle else LIVE_OPENING
        return {
            "turn_id": secrets.token_hex(6),
            "agent_id": "judge",
            "segments": [
                _public(line, voice.say(_line(line, voice_id), priority)) for line in lines
            ],
        }


def _debate_open(state: dict) -> bool:
    return (
        state.get("status") in ("lobby", "debating")
        and int(state.get("debate_round") or 0) < DEBATE_SPEECHES
    )


# -- what the judge says ---------------------------------------------------- #


def opening_lines(case: Case) -> list[Segment]:
    return [
        Segment("All rise. This court is now in session.", Emotion.CONFIDENT),
        Segment(
            f"We are here in the matter of {case['title']}. "
            f"{case['defendant']['name']} stands accused. Counsel may begin.",
            Emotion.GRAVE,
        ),
    ]


def questions_lines() -> list[Segment]:
    return [
        Segment(
            "Both sides have been heard. Members of the jury, you may now question counsel.",
            Emotion.MEASURED,
        )
    ]


def vote_lines() -> list[Segment]:
    return [
        Segment(
            "Members of the jury, the time has come. How do you find the accused? "
            "Guilty, or not guilty?",
            Emotion.GRAVE,
        )
    ]


def exhibit_lines(letter: str, text: str) -> list[Segment]:
    return [Segment(f"Exhibit {letter} is entered into evidence. {text}", Emotion.MEASURED)]


def verdict_lines(case: Case, majority: str | None, correct: bool) -> list[Segment]:
    name = case["defendant"]["name"]
    if majority is None:
        opening = Segment("This jury is deadlocked. No verdict can stand.", Emotion.GRAVE)
    else:
        words = "guilty" if majority == "guilty" else "not guilty"
        opening = Segment(f"The jury finds {name}: {words}.", Emotion.GRAVE, 3)
    closing = (
        Segment("Justice has been done. This court is adjourned.", Emotion.CONFIDENT)
        if correct
        else Segment("And so the truth left this room unheard. Court is adjourned.", Emotion.GRAVE)
    )
    return [opening, Segment(case["solution"], Emotion.MEASURED), closing]


turns = TurnEngine()
