"""Pytest fixtures. LLM calls are stubbed so tests never hit OpenAI."""

import os

# No voice models in tests: the client-side voice path keeps them fast.
os.environ["VOICE_ENGINE"] = "browser"

import pytest


@pytest.fixture(autouse=True)
def stub_llms(monkeypatch):
    def fake_invoke(messages: list[dict], *, role: str = "prosecution") -> str:
        last = ""
        if messages:
            last = str(messages[-1].get("content", ""))
        who = "Prosecution" if role == "prosecution" else "Defense"
        return f"[confident] {who} counsel. [grave:3] {last[:160]}"

    async def fake_stream(messages: list[dict], *, role: str = "prosecution"):
        text = fake_invoke(messages, role=role)
        for start in range(0, len(text), 7):
            yield text[start : start + 7]

    monkeypatch.setattr("app.agents.counsel_agent.invoke_counsel_llm", fake_invoke)
    monkeypatch.setattr("app.agents.counsel_agent.stream_counsel_llm", fake_stream)
    monkeypatch.setattr("app.llm.invoke_counsel_llm", fake_invoke)
    monkeypatch.setattr("app.llm.stream_counsel_llm", fake_stream)
