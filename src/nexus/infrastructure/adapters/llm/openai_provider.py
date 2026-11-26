"""
OpenAI LLMProvider adapter.

Swap to Anthropic or Llama by writing a new adapter class that implements
the same port - the application layer never changes. This adapter also speaks
to any OpenAI-compatible endpoint (Ollama, LM Studio, etc.) by passing an
optional `base_url` - a pure config change, no new adapter required.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncGenerator
from typing import Any

from nexus.domain.exceptions import LLMRateLimitError, LLMUnavailableError
from nexus.domain.ports.llm_provider import StreamingLLMProvider
from nexus.domain.value_objects.schema import JSONSchema
from nexus.domain.value_objects.token_usage import record_usage, usage_from_response


def _is_rate_limit_error(exc: Exception) -> bool:
    """True when a provider exception represents HTTP 429 throttling."""
    if exc.__class__.__name__ == "RateLimitError":
        return True
    status = getattr(exc, "status_code", None)
    if status == 429:
        return True
    text = str(exc).lower()
    return "429" in text or "rate limit" in text or "too many requests" in text


def _retry_after_seconds(exc: Exception) -> float | None:
    """Extract the provider's Retry-After hint in seconds, if present."""
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None)
    if not headers:
        return None
    try:
        raw = headers.get("retry-after") or headers.get("Retry-After")
    except Exception:
        return None
    if raw is None:
        return None
    try:
        return max(0.0, float(raw))
    except (TypeError, ValueError):
        return None


def _message_text(message) -> str:
    """The answer text of a completion message, reasoning content included.

    Reasoning models (nemotron, and the Qwen family) can answer with the
    chain of thought in ``reasoning_content`` and an empty ``content`` when
    the token budget goes to the reasoning. Discarding that leaves the caller
    with an empty string and no error - so it is never discarded here.
    """
    content = getattr(message, "content", None) or ""
    if not isinstance(content, str):
        content = str(content)
    if content.strip():
        return content
    reasoning = getattr(message, "reasoning_content", None) or ""
    if not isinstance(reasoning, str):
        reasoning = str(reasoning)
    return reasoning


class OpenAIProvider(StreamingLLMProvider):
    """Implements LLMProvider + StreamingLLMProvider via an OpenAI-compatible API."""

    supports_native_tool_calls = True
    supports_json_mode = True

    def __init__(
        self,
        api_key: str,
        model: str = "gpt-4o",
        temperature: float = 0.7,
        base_url: str | None = None,
        default_max_tokens: int = 8192,
        timeout: float | None = None,
    ) -> None:
        # Local servers (Ollama / LM Studio) don't check the key; accept any value.
        self._api_key = api_key or "local-no-key"
        self._model = model
        self._temperature = temperature
        self._base_url = base_url
        self._default_max_tokens = default_max_tokens
        # Optional per-instance timeout override; None keeps the local/remote
        # heuristic below. Local LLM inference needs far more than a socket
        # check - pass e.g. timeout=120 for quantized-model generation.
        self._timeout_override = timeout
        # Reuse one client: a fresh AsyncOpenAI per call re-opens the TLS
        # connection and re-reads the key on every turn.
        self._client_instance: Any | None = None

    def _client(self):
        from openai import AsyncOpenAI

        # Local endpoints get a real generation budget, not a socket check: a
        # 7-9B model on CPU/consumer GPU routinely needs more than a second for
        # the first token, and a 2.5s ceiling made every local request time out
        # and silently fall back to the degraded template. Remote endpoints
        # keep a shorter budget because a hung API should fail fast.
        is_local = bool(self._base_url and ("localhost" in self._base_url or "127.0.0.1" in self._base_url))
        timeout = (
            self._timeout_override if self._timeout_override is not None else (120.0 if is_local else 20.0)
        )
        max_retries = 0

        if self._client_instance is None:
            if self._base_url:
                self._client_instance = AsyncOpenAI(
                    api_key=self._api_key,
                    base_url=self._base_url,
                    timeout=timeout,
                    max_retries=max_retries,
                )
            else:
                self._client_instance = AsyncOpenAI(
                    api_key=self._api_key, timeout=timeout, max_retries=max_retries
                )
        return self._client_instance

    async def _create_with_retry(self, **kwargs):
        """Chat completion with bounded exponential backoff on HTTP 429."""
        attempts = 3
        for attempt in range(attempts):
            try:
                return await self._client().chat.completions.create(**kwargs)
            except Exception as exc:
                if not _is_rate_limit_error(exc):
                    raise
                retry_after = _retry_after_seconds(exc)
                if attempt == attempts - 1:
                    raise LLMRateLimitError(
                        f"LLM rate limit exceeded: {exc}", retry_after=retry_after
                    ) from exc
                delay = retry_after if retry_after is not None else min(2.0**attempt, 8.0)
                delay = max(0.0, min(float(delay), 30.0))
                await asyncio.sleep(delay)
        raise AssertionError("unreachable")

    async def complete(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.7,
        max_tokens: int | None = None,
        tools: list[dict] | None = None,
        *,
        response_format: dict | None = None,
    ) -> str:
        try:
            kwargs: dict = {
                "model": self._model,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens or self._default_max_tokens,
            }
            if tools:
                kwargs["tools"] = tools
            if response_format:
                kwargs["response_format"] = response_format
            resp = await self._create_with_retry(**kwargs)
            usage = usage_from_response(resp, model=self._model, provider="openai")
            if usage is not None:
                record_usage(usage)
            return _message_text(resp.choices[0].message)
        except LLMRateLimitError:
            raise
        except Exception as exc:
            raise LLMUnavailableError(str(exc)) from exc

    async def complete_with_tools(
        self,
        messages: list[dict[str, str]],
        tools: list[dict],
        temperature: float = 0.7,
        max_tokens: int | None = None,
    ) -> dict:
        """Native OpenAI function-calling. Returns structured tool call or text."""
        try:
            resp = await self._create_with_retry(
                model=self._model,
                messages=messages,
                tools=tools,
                temperature=temperature,
                max_tokens=max_tokens or self._default_max_tokens,
            )
            msg = resp.choices[0].message
            usage = usage_from_response(resp, model=self._model, provider="openai")
            if usage is not None:
                record_usage(usage)

            # Model chose to call a tool
            if msg.tool_calls:
                tc = msg.tool_calls[0]
                return {
                    "type": "tool_call",
                    "id": tc.id,
                    "name": tc.function.name,
                    "arguments": json.loads(tc.function.arguments),
                }

            # Model returned a text answer
            return {"type": "text", "content": _message_text(msg)}
        except LLMRateLimitError:
            raise
        except Exception as exc:
            raise LLMUnavailableError(str(exc)) from exc

    async def extract_structured(self, content: str, schema: JSONSchema, instructions: str = "") -> dict:
        """Force JSON output matching the schema via the structured-output path."""
        # NOTE: `response_format={"type": "json_object"}` is not reliably
        # supported by every local model (Ollama / LM Studio). This is a known
        # limitation to flag, not something to work around in this adapter.
        messages = [
            {"role": "system", "content": instructions + " Return ONLY valid JSON."},
            {"role": "user", "content": content},
        ]
        try:
            resp = await self._create_with_retry(
                model=self._model,
                messages=messages,
                response_format={"type": "json_object"},
            )
            text = _message_text(resp.choices[0].message) or "{}"
            usage = usage_from_response(resp, model=self._model, provider="openai")
            if usage is not None:
                record_usage(usage)
            return json.loads(text)
        except LLMRateLimitError:
            raise
        except Exception as exc:
            raise LLMUnavailableError(str(exc)) from exc

    async def stream(
        self, messages: list[dict[str, str]], temperature: float = 0.7, max_tokens: int | None = None
    ) -> AsyncGenerator[str, None]:
        try:
            client = self._client()
            stream = await client.chat.completions.create(
                model=self._model,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens or self._default_max_tokens,
                stream=True,
            )
            async for chunk in stream:
                if chunk.choices and chunk.choices[0].delta and chunk.choices[0].delta.content:
                    yield chunk.choices[0].delta.content
        except Exception as exc:
            raise LLMUnavailableError(str(exc)) from exc
