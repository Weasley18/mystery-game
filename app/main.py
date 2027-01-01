"""
FastAPI entrypoint — courtroom mystery game.

Routes:
    POST /auth/signup              create account
    POST /auth/login               issue session token
    GET  /auth/me                  current juror + progress
    GET  /scenarios                list authored levels (unlocked flags when authed)
    POST /games                    create a game from scenario_id
    POST /games/{game_id}/join     add a player
    GET  /games/{game_id}/state    public lobby / reconnect state
    GET  /voice/config             which voice engine this server runs
    GET  /voice/clips/{key}        spoken line (streams while being generated)
    POST /voice/hear               juror's recording -> words and tone
    WS   /ws/{game_id}/{player_id} live loop
"""

from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Request, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.responses import Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError
from starlette.middleware.gzip import GZipMiddleware

# override=True so --reload picks up a restored OPENAI_API_KEY from .env
load_dotenv(override=True)


def _is_production() -> bool:
    env = (os.getenv("ENVIRONMENT") or "").strip().lower()
    if env in ("production", "prod"):
        return True
    if (os.getenv("RENDER") or "").strip().lower() in ("true", "1", "yes"):
        return True
    # Railway sets RAILWAY_ENVIRONMENT (e.g. production) on deployed services.
    return bool((os.getenv("RAILWAY_ENVIRONMENT") or "").strip())


def _cors_origins() -> list[str]:
    """
    CORS allowlist.
    - Unset CORS_ORIGINS → localhost defaults (local dev).
    - Empty string → no cross-origin (same-origin SPA deploy).
    - "*" → only outside production.
    - Comma list → explicit allowlist.
    """
    raw = os.getenv("CORS_ORIGINS")
    if raw is None:
        return [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:3000",
            "http://127.0.0.1:3000",
            "http://localhost:8080",
            "http://127.0.0.1:8080",
            "http://localhost",
            "http://127.0.0.1",
        ]
    stripped = raw.strip()
    if stripped == "*":
        if _is_production():
            return []
        return ["*"]
    return [o.strip() for o in stripped.split(",") if o.strip()]

from app.accounts import (
    authenticate,
    cleared_levels,
    create_user,
    credit_level_clears,
    get_user,
    is_level_unlocked,
    issue_token,
    max_cleared_level,
    verify_token,
)
from app.models import (
    AuthResponse,
    CreateGameRequest,
    CreateGameResponse,
    JoinGameRequest,
    JoinGameResponse,
    LoginRequest,
    SignupRequest,
    GameState,
    MAX_QUESTIONS_PER_GAME,
    WSIncoming,
    WSOutgoing,
)
from app.scenarios import list_scenarios, load_scenario, public_case_view
from app.public_views import (
    build_public_state,
    count_questions_in_transcript,
    evidence_public,
    history_payload,
)
from app.graph.game_graph import turn_graph
from app.graph.nodes import count_questions
from app import turns as bench
from app.turns import turns
from app.voice import voice
from app.voice.service import VoiceUnavailable
from app.redis_state import (
    save_public_state,
    get_public_state,
    add_player,
    get_players,
    get_player_name,
    get_player_user_ids,
    player_count,
    player_exists,
    append_team_chat,
    get_team_chat,
    check_rate_limit,
    check_ip_rate_limit,
    QUESTION_COOLDOWN_SECONDS,
    ARGUMENT_COOLDOWN_SECONDS,
    VOTE_COOLDOWN_SECONDS,
    MAX_PLAYERS_PER_GAME,
    MAX_EXPECTED_PLAYERS,
    IP_CREATE_LIMIT,
    IP_CREATE_WINDOW,
    IP_JOIN_LIMIT,
    IP_JOIN_WINDOW,
    IP_LLM_LIMIT,
    IP_LLM_WINDOW,
    IP_HEAR_LIMIT,
    IP_HEAR_WINDOW,
)
from app.ids import new_game_id, new_player_id
from app.ws_manager import manager

logger = logging.getLogger(__name__)
_prod = _is_production()


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    await voice.start()
    yield
    await turns.close()
    await voice.stop()


app = FastAPI(
    title="AI Courtroom Mystery",
    lifespan=_lifespan,
    docs_url=None if _prod else "/docs",
    redoc_url=None if _prod else "/redoc",
    openapi_url=None if _prod else "/openapi.json",
)

_origins = _cors_origins()
app.add_middleware(
    CORSMiddleware,
    allow_origins=_origins if _origins else [],
    allow_credentials=bool(_origins) and "*" not in _origins,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Sample-Rate"],
)

_bearer = HTTPBearer(auto_error=False)


def _client_ip(request: Request | WebSocket) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip() or "unknown"
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def _ws_origin_allowed(ws: WebSocket) -> bool:
    """Reject browser WS from origins outside the CORS allowlist / same host."""
    origin = ws.headers.get("origin")
    if not origin:
        return True  # non-browser clients
    if "*" in _origins:
        return True
    if origin in _origins:
        return True
    host = ws.headers.get("host")
    if host:
        parsed = urlparse(origin)
        if parsed.netloc == host:
            return True
    return False


async def require_user(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> dict:
    token = creds.credentials if creds else None
    if not token:
        raise HTTPException(401, "login_required")
    user_id = verify_token(token)
    if not user_id:
        raise HTTPException(401, "invalid_token")
    user = get_user(user_id)
    if not user:
        raise HTTPException(401, "invalid_token")
    return user


async def optional_user(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> dict | None:
    token = creds.credentials if creds else None
    if not token:
        return None
    user_id = verify_token(token)
    if not user_id:
        return None
    return get_user(user_id)


def _auth_payload(user: dict) -> AuthResponse:
    clears = sorted(cleared_levels(user["id"]))
    max_cleared = max_cleared_level(user["id"])
    return AuthResponse(
        token=issue_token(user["id"]),
        user_id=user["id"],
        username=user["username"],
        cleared_levels=clears,
        max_unlocked_level=max_cleared + 1,
    )


@app.get("/health")
async def health():
    return {"ok": True}


MAX_RECORDING_BYTES = 1_500_000  # about 25 s of 16 kHz mono, with room to spare


@app.get("/voice/config")
async def voice_config():
    return {"speak": voice.mode, "hear": voice.can_listen}


@app.get("/voice/clips/{key}")
async def voice_clip(key: str, request: Request):
    try:
        media_type, headers, body = await voice.open(key, request.is_disconnected)
    except KeyError:
        raise HTTPException(404, "no_such_clip")
    except (VoiceUnavailable, TimeoutError):
        raise HTTPException(503, "voice_unavailable")
    if isinstance(body, bytes):
        # Clips are named by their content, so a finished one never changes.
        headers = {**headers, "Cache-Control": "public, max-age=604800, immutable"}
        return Response(body, media_type=media_type, headers=headers)
    return StreamingResponse(
        body, media_type=media_type, headers={**headers, "Cache-Control": "no-store"}
    )


@app.post("/voice/hear")
async def voice_hear(request: Request, _user: dict = Depends(require_user)):
    from app.voice.listen import ListenError

    if not voice.can_listen:
        raise HTTPException(503, "voice_unavailable")
    if not await check_ip_rate_limit(
        _client_ip(request), "hear", IP_HEAR_LIMIT, IP_HEAR_WINDOW
    ):
        raise HTTPException(429, "rate_limited")
    recording = bytearray()
    async for chunk in request.stream():
        recording += chunk
        if len(recording) > MAX_RECORDING_BYTES:
            raise HTTPException(413, "recording_too_long")
    try:
        heard = await voice.hear(bytes(recording))
    except ListenError:
        raise HTTPException(422, "nothing_heard")
    except VoiceUnavailable:
        raise HTTPException(503, "voice_unavailable")
    return {"text": heard.text, "tone": heard.tone, "confidence": heard.confidence}


@app.post("/auth/signup", response_model=AuthResponse)
async def signup(req: SignupRequest, request: Request):
    ip = _client_ip(request)
    if not await check_ip_rate_limit(ip, "auth", IP_CREATE_LIMIT, IP_CREATE_WINDOW):
        raise HTTPException(429, "rate_limited")
    try:
        user = create_user(req.username, req.password)
    except ValueError as e:
        msg = str(e)
        if "already taken" in msg:
            raise HTTPException(409, "username_taken") from e
        raise HTTPException(400, msg) from e
    return _auth_payload(user)


@app.post("/auth/login", response_model=AuthResponse)
async def login(req: LoginRequest, request: Request):
    ip = _client_ip(request)
    if not await check_ip_rate_limit(ip, "auth", IP_JOIN_LIMIT, IP_JOIN_WINDOW):
        raise HTTPException(429, "rate_limited")
    user = authenticate(req.username, req.password)
    if not user:
        raise HTTPException(401, "invalid_credentials")
    return _auth_payload(user)


@app.get("/auth/me", response_model=AuthResponse)
async def me(user: dict = Depends(require_user)):
    return _auth_payload(user)


async def _sync_public_from_graph(game_id: str, result: dict) -> None:
    case = result["case"]
    asked = count_questions_in_transcript(result.get("transcript"))
    pub = build_public_state(
        case,
        status=result.get("status", "lobby"),
        debate_round=result.get("debate_round", 0),
        evidence_revealed=result.get("evidence_revealed") or [],
        vote_count=len(result.get("votes") or {}),
        expected_voters=result.get("expected_players", 1),
        majority=result.get("majority"),
        correct=result.get("correct"),
        vote_reason=result.get("vote_reason"),
        questions_asked=asked,
    )
    await save_public_state(game_id, pub)


async def _credit_clears_if_won(game_id: str, result: dict) -> list[str]:
    """If majority matched truth, credit every seated account. Returns newly unlocked scenario ids' next level hint."""
    if result.get("status") != "finished" or not result.get("correct"):
        return []
    case = result["case"]
    user_ids = await get_player_user_ids(game_id)
    newly = credit_level_clears(user_ids, int(case["level"]), case["scenario_id"])
    return newly


@app.get("/scenarios")
async def scenarios(user: dict | None = Depends(optional_user)):
    items = list_scenarios()
    if user is None:
        for s in items:
            s["unlocked"] = s["level"] <= 1
        return items
    for s in items:
        s["unlocked"] = is_level_unlocked(user["id"], s["level"])
    return items


@app.post("/games", response_model=CreateGameResponse)
async def create_game(
    req: CreateGameRequest,
    request: Request,
    user: dict = Depends(require_user),
):
    ip = _client_ip(request)
    if not await check_ip_rate_limit(ip, "create", IP_CREATE_LIMIT, IP_CREATE_WINDOW):
        raise HTTPException(429, "rate_limited")

    try:
        case = load_scenario(req.scenario_id)
    except FileNotFoundError:
        raise HTTPException(404, "scenario not found")
    except ValueError as e:
        raise HTTPException(400, str(e))

    if not is_level_unlocked(user["id"], case["level"]):
        raise HTTPException(403, "level_locked")

    game_id = new_game_id()
    expected = min(max(1, req.expected_players), MAX_EXPECTED_PLAYERS)

    await save_public_state(
        game_id,
        build_public_state(
            case,
            status="lobby",
            expected_voters=expected,
            questions_asked=0,
        ),
    )

    initial_state: GameState = {
        "game_id": game_id,
        "case": case,
        "round": 0,
        "debate_round": 0,
        "status": "lobby",
        "messages": {},
        "transcript": [],
        "evidence_revealed": [],
        "votes": {},
        "expected_players": expected,
        "majority": None,
        "correct": None,
        "vote_reason": None,
        "incoming_event": {"type": "system_init"},
        "intent": None,
        "pending_response": None,
        "pending_agent_id": None,
    }
    config = {"configurable": {"thread_id": game_id}}
    await asyncio.to_thread(turn_graph.invoke, initial_state, config=config)
    # Voice the judge's opening while the juror is still reading the case file.
    turns.bench(case, bench.opening_lines(case), idle=True)

    public = public_case_view(case)
    return CreateGameResponse(
        game_id=game_id,
        scenario_id=public["scenario_id"],
        level=public["level"],
        title=public["title"],
        charge=public["charge"],
        setting=public["setting"],
        case_summary=public["case_summary"],
        defendant=public["defendant"],
        prosecution=public["prosecution"],
        defense=public["defense"],
        stage=public["stage"],
    )


@app.post("/games/{game_id}/join", response_model=JoinGameResponse)
async def join_game(
    game_id: str,
    req: JoinGameRequest,
    request: Request,
    user: dict = Depends(require_user),
):
    ip = _client_ip(request)
    if not await check_ip_rate_limit(ip, "join", IP_JOIN_LIMIT, IP_JOIN_WINDOW):
        raise HTTPException(429, "rate_limited")

    pub = await get_public_state(game_id)
    if pub is None:
        raise HTTPException(404, "game not found")

    level = int(pub.get("level") or 1)
    if not is_level_unlocked(user["id"], level):
        raise HTTPException(403, "level_locked")

    count = await player_count(game_id)
    if count >= MAX_PLAYERS_PER_GAME:
        raise HTTPException(403, "game is full")

    player_name = req.player_name or user["username"]
    player_id = new_player_id()
    await add_player(game_id, player_id, player_name, user_id=user["id"])
    return JoinGameResponse(
        player_id=player_id, game_id=game_id, player_name=player_name
    )


@app.get("/games/{game_id}/state")
async def game_state(game_id: str):
    state = await get_public_state(game_id)
    if state is None:
        raise HTTPException(404, "game not found")
    players = await get_players(game_id)
    # Never leak secrets from redis public blob — build_public_state already safe
    for key in ("verdict_truth", "solution", "brief"):
        if state.get("status") != "finished":
            state.pop(key, None)
    return {**state, "players": list(players.values())}


@app.websocket("/ws/{game_id}/{player_id}")
async def game_socket(ws: WebSocket, game_id: str, player_id: str):
    if not _ws_origin_allowed(ws):
        await ws.close(code=1008)
        return

    pub = await get_public_state(game_id)
    if pub is None:
        await ws.accept()
        await ws.send_json(WSOutgoing(type="error", payload={"detail": "game not found"}).model_dump())
        await ws.close()
        return

    if not await player_exists(game_id, player_id):
        await ws.accept()
        await ws.send_json(WSOutgoing(type="error", payload={"detail": "unauthorized"}).model_dump())
        await ws.close()
        return

    await manager.connect(game_id, player_id, ws)
    config = {"configurable": {"thread_id": game_id}}
    client_ip = _client_ip(ws)
    seat_name = await get_player_name(game_id, player_id) or "Juror"

    seat = _Seat(game_id, player_id, seat_name, client_ip, config)

    # Reconnect: replay history from checkpoint + team chat
    try:
        snap = await asyncio.to_thread(turn_graph.get_state, config)
        values = snap.values if snap else None
        if values and values.get("case"):
            hist = history_payload(values)
            hist["team_chat"] = await get_team_chat(game_id)
            if not hist["transcript"] and hist["status"] in ("lobby", "debating"):
                hist["opening"] = turns.bench(
                    values["case"], bench.opening_lines(values["case"])
                )
            await seat.reply("history", hist)
            turns.prepare(game_id, values)
    except Exception:
        logger.exception("history replay failed game_id=%s", game_id)
        await seat.reply("error", {"detail": "history_failed"})

    try:
        while True:
            try:
                incoming = WSIncoming.model_validate(await ws.receive_json())
            except ValidationError as e:
                await seat.reply(
                    "error",
                    {"detail": e.errors(include_context=False, include_url=False)},
                )
                continue
            except ValueError:
                await seat.reply("error", {"detail": "validation_error"})
                continue
            # Each action runs on its own, so a juror can chat or vote while
            # counsel is still talking. The game lock keeps changes in order.
            _spawn(_act(seat, incoming))
    except WebSocketDisconnect:
        manager.disconnect(game_id, player_id, ws)


# --------------------------------------------------------------------------- #
# Live actions
# --------------------------------------------------------------------------- #

_actions: set[asyncio.Task] = set()


def _spawn(coroutine) -> None:
    task = asyncio.create_task(coroutine)
    _actions.add(task)
    task.add_done_callback(_actions.discard)


@dataclass(frozen=True)
class _Seat:
    game_id: str
    player_id: str
    name: str
    ip: str
    config: dict

    async def reply(self, kind: str, payload: dict) -> None:
        await manager.send_to_player(
            self.game_id, self.player_id, WSOutgoing(type=kind, payload=payload).model_dump()
        )

    async def tell_all(self, kind: str, payload: dict, *, but_me: bool = False) -> None:
        await manager.broadcast(
            self.game_id,
            WSOutgoing(type=kind, payload=payload).model_dump(),
            exclude=self.player_id if but_me else None,
        )

    async def state(self) -> dict:
        snap = await asyncio.to_thread(turn_graph.get_state, self.config)
        return snap.values if snap else {}

    async def commit(self, event: dict, **updates) -> dict:
        """Run the game graph for one event and publish the new public state."""
        event = {"player_id": self.player_id, **event}
        result = await asyncio.to_thread(
            turn_graph.invoke, {"incoming_event": event, **updates}, config=self.config
        )
        await _sync_public_from_graph(self.game_id, result)
        return result

    async def slow_down(self, action: str, cooldown: int) -> bool:
        """True when this juror has to wait before repeating an action."""
        if await check_rate_limit(self.game_id, self.player_id, action, cooldown):
            return False
        await self.reply("error", {"detail": "rate_limited", "cooldown": cooldown})
        return True

    async def over_budget(self) -> bool:
        if await check_ip_rate_limit(self.ip, "llm", IP_LLM_LIMIT, IP_LLM_WINDOW):
            return False
        await self.reply("error", {"detail": "rate_limited"})
        return True


async def _act(seat: _Seat, incoming: WSIncoming) -> None:
    handlers = {
        "team_chat": _on_chat,
        "start_debate": _on_argument,
        "next_argument": _on_argument,
        "question": _on_question,
        "call_vote": _on_call_vote,
        "cast_vote": _on_cast_vote,
    }
    try:
        await handlers[incoming.type](seat, incoming)
    except Exception as e:
        logger.exception("ws handler error game_id=%s", seat.game_id)
        await seat.reply("error", {"detail": _error_code(e)})


def _error_code(error: Exception) -> str:
    text = f"{type(error).__name__} {error}".lower()
    no_key = ("openai_api_key", "api key is missing", "authenticationerror", "insufficient_quota")
    return "llm_unavailable" if any(sign in text for sign in no_key) else "internal_error"


async def _on_chat(seat: _Seat, incoming: WSIncoming) -> None:
    # Team chat never enters the counsel graph / transcript
    if not await check_rate_limit(seat.game_id, seat.player_id, "team_chat", 1):
        await seat.reply("error", {"detail": "rate_limited"})
        return
    stored = await append_team_chat(
        seat.game_id,
        {"player_id": seat.player_id, "player_name": seat.name, "text": incoming.text},
    )
    await seat.tell_all("team_chat", stored)


async def _perform(seat: _Seat, turn, about: dict) -> None:
    """Broadcast a speech to the whole jury as it is being written."""
    await seat.tell_all(
        "speech_start",
        {"turn_id": turn.id, "agent_id": turn.role, "kind": turn.kind, **about},
    )
    try:
        index = 0
        async for segment in turn.follow():
            await seat.tell_all(
                "speech_segment", {"turn_id": turn.id, "index": index, **segment}
            )
            index += 1
    except Exception:
        await seat.tell_all("speech_failed", {"turn_id": turn.id})
        raise
    await seat.tell_all("speech_end", {"turn_id": turn.id})


async def _bench_speaks(
    seat: _Seat, case: dict, lines: list, *, about: str, queue: bool = True
) -> None:
    """The judge. `queue` waits for the current speaker instead of cutting in."""
    speech = turns.bench(case, lines)
    about = {"turn_id": speech["turn_id"], "agent_id": "judge", "kind": "bench", "about": about}
    await seat.tell_all("speech_start", {**about, "queue": queue})
    for index, segment in enumerate(speech["segments"]):
        await seat.tell_all(
            "speech_segment", {"turn_id": speech["turn_id"], "index": index, **segment}
        )
    await seat.tell_all("speech_end", {"turn_id": speech["turn_id"]})


async def _on_argument(seat: _Seat, incoming: WSIncoming) -> None:
    if await seat.over_budget():
        return
    if await seat.slow_down("argument", ARGUMENT_COOLDOWN_SECONDS):
        return
    async with turns.lock(seat.game_id):
        state = await seat.state()
        heard = int(state.get("debate_round") or 0)
        if incoming.debate_round is not None and incoming.debate_round != heard:
            return  # another juror already moved the debate on
        spoken = None
        if state.get("status") in ("lobby", "debating"):
            turn = turns.argument(seat.game_id, state)
            await _perform(seat, turn, {"debate_round": heard + 1})
            spoken = turn.spoken
        result = await seat.commit({"type": incoming.type, "spoken": spoken})
        if spoken:
            await seat.tell_all(
                "argument",
                {
                    "turn_id": turn.id,
                    "agent_id": result.get("pending_agent_id"),
                    "text": result.get("pending_response"),
                    "debate_round": result.get("debate_round"),
                    "status": result.get("status"),
                },
            )
        await seat.tell_all(
            "status",
            {"status": result.get("status"), "debate_round": result.get("debate_round")},
        )
        turns.prepare(seat.game_id, result)
    if spoken and result.get("status") == "questioning":
        await _bench_speaks(seat, result["case"], bench.questions_lines(), about="questions")


async def _on_question(seat: _Seat, incoming: WSIncoming) -> None:
    if count_questions(await seat.state()) >= MAX_QUESTIONS_PER_GAME:
        await seat.reply("error", _question_limit())
        return
    if await seat.over_budget():
        return
    if await seat.slow_down(f"q:{incoming.agent_id}", QUESTION_COOLDOWN_SECONDS):
        return
    async with turns.lock(seat.game_id):
        state = await seat.state()
        if count_questions(state) >= MAX_QUESTIONS_PER_GAME:
            await seat.reply("error", _question_limit())
            return
        turn = turns.answer(
            seat.game_id, state, incoming.agent_id, incoming.text, incoming.tone
        )
        about = {
            "question": incoming.text,
            "player_id": seat.player_id,
            "player_name": seat.name,
            "tone": incoming.tone,
        }
        await _perform(seat, turn, about)
        result = await seat.commit(
            {
                "type": "question",
                "agent_id": incoming.agent_id,
                "text": incoming.text,
                "tone": incoming.tone,
                "spoken": turn.spoken,
            }
        )
        reply = {
            "turn_id": turn.id,
            "agent_id": incoming.agent_id,
            "text": result.get("pending_response"),
            "questions_asked": count_questions(result),
            "max_questions": MAX_QUESTIONS_PER_GAME,
        }
        await seat.reply("agent_reply", reply)
        # Broadcast Q&A so others see it
        await seat.tell_all(
            "agent_reply",
            {**reply, "question": incoming.text, "player_id": seat.player_id},
            but_me=True,
        )
        before = state.get("evidence_revealed") or []
        revealed = result.get("evidence_revealed") or []
        fresh = [key for key in revealed if key not in before]
        if fresh:
            items = evidence_public(result["case"], revealed)
            await seat.tell_all("evidence_revealed", {"items": items, "new_ids": fresh})
    for index, item in enumerate(items if fresh else []):
        if item["id"] in fresh:
            lines = bench.exhibit_lines(chr(ord("A") + index), item["text"])
            await _bench_speaks(seat, result["case"], lines, about="exhibit")


def _question_limit() -> dict:
    return {
        "detail": "question_limit",
        "questions_asked": MAX_QUESTIONS_PER_GAME,
        "max_questions": MAX_QUESTIONS_PER_GAME,
    }


async def _on_call_vote(seat: _Seat, incoming: WSIncoming) -> None:
    if await seat.slow_down("call_vote", VOTE_COOLDOWN_SECONDS):
        return
    async with turns.lock(seat.game_id):
        before = (await seat.state()).get("status")
        turns.forget(seat.game_id)
        result = await seat.commit({"type": "call_vote"})
        await seat.tell_all("status", {"status": result.get("status")})
    if before != "voting" and result.get("status") == "voting":
        await _bench_speaks(seat, result["case"], bench.vote_lines(), about="vote", queue=False)


async def _on_cast_vote(seat: _Seat, incoming: WSIncoming) -> None:
    if await seat.slow_down("cast_vote", VOTE_COOLDOWN_SECONDS):
        return
    async with turns.lock(seat.game_id):
        if (await seat.state()).get("status") == "finished":
            return
        # Refresh expected_players from live Redis join count when voting
        count = await player_count(seat.game_id)
        updates = {"expected_players": count} if count > 0 else {}
        result = await seat.commit({"type": "cast_vote", "vote": incoming.vote}, **updates)
        await seat.tell_all(
            "vote_progress",
            {
                "vote_count": len(result.get("votes") or {}),
                "expected_voters": result.get("expected_players"),
                "status": result.get("status"),
            },
        )
        if result.get("status") != "finished":
            return
        newly = await _credit_clears_if_won(seat.game_id, result)
        case, correct = result["case"], bool(result.get("correct"))
        level = int(case["level"])
        await seat.tell_all(
            "verdict",
            {
                "correct": result.get("correct"),
                "yes_or_no": "Yes" if correct else "No",
                "majority": result.get("majority"),
                "vote_reason": result.get("vote_reason"),
                "verdict_truth": case["verdict_truth"],
                "solution": case["solution"],
                "votes": result.get("votes"),
                "level": level,
                "level_cleared": correct,
                "next_level_unlocked": correct,
                "next_level": level + 1 if correct else None,
                "newly_credited": newly,
            },
        )
    lines = bench.verdict_lines(case, result.get("majority"), correct)
    await _bench_speaks(seat, case, lines, about="verdict", queue=False)


class _SpaFiles(StaticFiles):
    """Built UI. Hashed bundles never change; models and audio may, so revalidate."""

    async def get_response(self, path: str, scope):
        response = await super().get_response(path, scope)
        if path.startswith("assets/"):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        elif path.startswith(("stage/", "sound/")):
            response.headers["Cache-Control"] = "public, max-age=86400"
        return response


_dist = Path(os.getenv("FRONTEND_DIST") or "frontend/dist")
if _dist.is_dir():
    # Compression wraps only the UI: compressing audio would hold back its stream.
    app.mount("/", GZipMiddleware(_SpaFiles(directory=str(_dist), html=True), minimum_size=1024))
