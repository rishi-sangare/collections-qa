"""OpenAI-compatible chat client with JSON output, timeouts and 429 backoff.

Works with hosted APIs (Groq and similar, key required) and with keyless local servers
(mlx_lm.server on a Mac, Ollama on a CI runner)."""
import asyncio
import json
import logging
import time
from dataclasses import dataclass
from typing import Protocol

import httpx

log = logging.getLogger("llm")

from app.config import get_settings


class LLMError(RuntimeError):
    pass


def parse_json_object(content: str) -> dict:
    """Parse the model's reply. Small local models sometimes wrap JSON in code fences or add a
    sentence around it, so fall back to the outermost {...} span."""
    try:
        data = json.loads(content)
    except json.JSONDecodeError:
        start, end = content.find("{"), content.rfind("}")
        if start < 0 or end <= start:
            raise
        data = json.loads(content[start:end + 1])
    if not isinstance(data, dict):
        raise json.JSONDecodeError("not an object", content, 0)
    return data


@dataclass
class LLMResult:
    data: dict
    ms: int
    prompt_tokens: int = 0
    completion_tokens: int = 0


class LLM(Protocol):
    model: str

    async def complete_json(self, messages: list[dict]) -> LLMResult: ...


class OpenAICompatLLM:
    def __init__(self, base_url: str | None = None, model: str | None = None,
                 api_key: str | None = None, timeout_s: float | None = None):
        s = get_settings()
        self.base_url = (base_url or s.llm_base_url).rstrip("/")
        self.model = model or s.llm_model
        self._key = api_key if api_key is not None else s.llm_api_key
        self.timeout_s = timeout_s or s.llm_timeout_s
        self._client = httpx.AsyncClient(timeout=self.timeout_s)

    async def complete_json(self, messages: list[dict]) -> LLMResult:
        body = {
            "model": self.model,
            "messages": messages,
            "temperature": 0,
            "seed": 7,
            "max_tokens": 300,
            "response_format": {"type": "json_object"},
        }
        headers = {"Authorization": f"Bearer {self._key}"} if self._key else {}
        last = ""
        for attempt in range(10):
            t0 = time.perf_counter()
            try:
                r = await self._client.post(f"{self.base_url}/chat/completions", json=body, headers=headers)
            except httpx.TimeoutException:
                last = "timeout"
                await asyncio.sleep(0.5 * (attempt + 1))
                continue
            ms = int((time.perf_counter() - t0) * 1000)
            if r.status_code == 429 or r.status_code >= 500:
                last = f"http {r.status_code}"
                wait = float(r.headers.get("retry-after", 0) or 0) or 2.0 * (attempt + 1)
                await asyncio.sleep(min(wait, 30))
                continue
            if r.status_code in (401, 403) and not self._key:
                raise LLMError(f"http {r.status_code}: this endpoint needs LLM_API_KEY")
            if r.status_code != 200:
                raise LLMError(f"http {r.status_code}: {r.text[:200]}")
            payload = r.json()
            content = payload["choices"][0]["message"]["content"]
            try:
                data = parse_json_object(content or "")
            except json.JSONDecodeError:
                last = f"bad json: {(content or '')[:160]!r}"
                log.warning("LLM returned non-JSON (attempt %d): %r", attempt + 1, (content or "")[:300])
                if attempt >= 2:
                    raise LLMError(f"gave up after retries ({last})")
                # same input at temperature 0 gives the same output, so ask again differently
                body = {**body, "temperature": 0.4, "seed": 7 + attempt + 1,
                        "messages": messages + [{"role": "user", "content":
                                                 "Format error: reply again with only the JSON object."}]}
                continue
            usage = payload.get("usage") or {}
            return LLMResult(data, ms, usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0))
        raise LLMError(f"gave up after retries ({last})")


class ScriptedLLM:
    """Test double: returns queued JSON replies in order."""

    model = "scripted"

    def __init__(self, replies: list[dict]):
        self.replies = list(replies)
        self.seen: list[list[dict]] = []

    async def complete_json(self, messages: list[dict]) -> LLMResult:
        self.seen.append(messages)
        if not self.replies:
            raise LLMError("scripted replies exhausted")
        return LLMResult(self.replies.pop(0), 1)
