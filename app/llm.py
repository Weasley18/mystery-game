"""
Counsel LLM. Prosecution and defense share the same hosted model; temperature is
slightly higher for defense so the two voices still differ.

Any OpenAI-compatible endpoint works: set OPENAI_BASE_URL (and the matching key
and OPENAI_COUNSEL_MODEL) to use another provider.
"""

from __future__ import annotations

import os
from typing import AsyncIterator

from langchain_openai import ChatOpenAI

# One client per configuration. Building a client per call threw away the
# keep-alive connection, so every line of dialogue paid for a new TLS handshake.
_clients: dict[tuple, ChatOpenAI] = {}

COUNSEL_MAX_TOKENS = int(os.getenv("COUNSEL_MAX_TOKENS", "320"))


def _require_openai_key() -> str:
    key = (os.getenv("OPENAI_API_KEY") or "").strip()
    if not key or key.startswith("sk-..."):
        raise RuntimeError("OPENAI_API_KEY is missing. Add it to .env.")
    return key


def _openai_counsel_model() -> str:
    return os.getenv("OPENAI_COUNSEL_MODEL") or "gpt-4o-mini"


def _temperature(role: str) -> float:
    return 0.85 if role == "defense" else 0.7


def get_counsel_llm(*, temperature: float = 0.8) -> ChatOpenAI:
    key = _require_openai_key()
    base_url = (os.getenv("OPENAI_BASE_URL") or "").strip() or None
    config = (_openai_counsel_model(), temperature, key, base_url)
    client = _clients.get(config)
    if client is None:
        client = _clients[config] = ChatOpenAI(
            model=config[0],
            temperature=temperature,
            api_key=key,
            base_url=base_url,
            max_tokens=COUNSEL_MAX_TOKENS,
            timeout=30,
            max_retries=1,
        )
    return client


def invoke_counsel_llm(messages: list[dict], *, role: str = "prosecution") -> str:
    """Whole reply at once. The live game streams instead; see `stream_counsel_llm`."""
    return _content_text(get_counsel_llm(temperature=_temperature(role)).invoke(messages))


async def stream_counsel_llm(
    messages: list[dict], *, role: str = "prosecution"
) -> AsyncIterator[str]:
    async for chunk in get_counsel_llm(temperature=_temperature(role)).astream(messages):
        text = _content_text(chunk)
        if text:
            yield text


def _content_text(response) -> str:
    content = response.content
    if isinstance(content, str):
        return content
    return "".join(
        block.get("text", "") if isinstance(block, dict) else str(block)
        for block in content
    )
