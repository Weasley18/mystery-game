"""The turn engine: next arguments are ready early, and games do not block."""

import asyncio

import pytest

from app.turns import TurnEngine
from tests.fixtures import make_game_state


@pytest.fixture
def slow_model(monkeypatch):
    calls = []

    async def fake(messages, *, role="prosecution"):
        calls.append(role)
        yield "[grave] First line. "
        await asyncio.sleep(0.05)
        yield "[urgent] Second line."

    monkeypatch.setattr("app.agents.counsel_agent.stream_counsel_llm", fake)
    return calls


async def _collect(turn):
    return [s["text"] async for s in turn.follow()]


async def test_prepared_argument_is_used_without_a_second_model_call(slow_model):
    engine, state = TurnEngine(), make_game_state()
    engine.prepare("g", state)
    await asyncio.sleep(0.1)
    turn = engine.argument("g", state)
    assert turn.done
    assert await _collect(turn) == ["First line.", "Second line."]
    assert slow_model == ["prosecution"]


async def test_stale_preparation_is_discarded(slow_model):
    engine = TurnEngine()
    engine.prepare("g", make_game_state(debate_round=0))
    turn = engine.argument("g", make_game_state(debate_round=1, status="debating"))
    await _collect(turn)
    assert turn.role == "defense"


async def test_first_line_arrives_while_the_rest_is_written(slow_model):
    turn = TurnEngine().argument("g", make_game_state())
    lines = turn.follow()
    first = await anext(lines)
    assert first["text"] == "First line."
    assert not turn.done
    assert [s["text"] async for s in lines] == ["Second line."]


async def test_nothing_is_prepared_after_the_debate(slow_model):
    engine = TurnEngine()
    engine.prepare("g", make_game_state(status="questioning", debate_round=6))
    await asyncio.sleep(0)
    assert slow_model == []


async def test_model_failure_reaches_the_listener(monkeypatch):
    async def broken(messages, *, role="prosecution"):
        yield "[grave] First line. [grave] "
        raise RuntimeError("OPENAI_API_KEY is missing")

    monkeypatch.setattr("app.agents.counsel_agent.stream_counsel_llm", broken)
    turn = TurnEngine().argument("g", make_game_state())
    with pytest.raises(RuntimeError, match="missing"):
        await _collect(turn)
