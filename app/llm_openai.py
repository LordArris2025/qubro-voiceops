# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Hasrizal Husin
"""Streaming provider for any OpenAI-compatible chat endpoint.

Used for every model tier:
  - "meta": Meta Model API (Muse Spark)
  - "local": llama.cpp llama-server / vLLM serving a small model (e.g. a Nemotron variant)
  - "gemini": Gemini's OpenAI-compatible endpoint
"""
from __future__ import annotations

import json
from typing import Any, AsyncIterator

import httpx
import openai

from .llm_base import Done, MalformedToolCall, ProviderError, Started, Token, ToolCall


class OpenAICompatProvider:
    def __init__(
        self, *, name: str, base_url: str, api_key: str, model: str, timeout_s: float = 20.0,
        max_tokens: int = 80, temperature: float | None = 0.2, extra_body: dict | None = None,
        token_param: str = "max_tokens", http_client: httpx.AsyncClient | None = None,
    ):
        self.name = name
        self.model = model
        self.max_tokens = max_tokens
        self.token_param = token_param
        self.temperature = temperature
        self.extra_body = extra_body or None
        # max_retries=0: retrying is the chain's job, a hidden retry would blow the latency budget
        self._client = openai.AsyncOpenAI(
            base_url=base_url, api_key=api_key or "none", max_retries=0, timeout=httpx.Timeout(timeout_s),
            http_client=http_client,
        )

    async def stream(self, messages: list[dict], tools: list[dict], ctx: dict) -> AsyncIterator[Any]:
        kwargs: dict[str, Any] = dict(
            model=self.model, messages=messages, stream=True,
        )
        kwargs[self.token_param] = self.max_tokens
        if self.temperature is not None:
            kwargs["temperature"] = self.temperature
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"
        if self.extra_body:
            kwargs["extra_body"] = self.extra_body
        try:
            resp = await self._client.chat.completions.create(**kwargs)
        except openai.APIStatusError as exc:
            raise ProviderError(f"{self.name} HTTP {exc.status_code}", status=exc.status_code, kind="http") from exc
        except openai.APIError as exc:  # connection errors, timeouts
            raise ProviderError(f"{self.name} connection error: {type(exc).__name__}", kind="connection") from exc

        calls: dict[int, dict[str, str]] = {}
        started = False
        spoke = False
        try:
            async for chunk in resp:
                if not started:
                    started = True
                    yield Started()
                if not chunk.choices:
                    continue
                delta = chunk.choices[0].delta
                if delta.content:
                    spoke = True
                    yield Token(delta.content)
                for tc in delta.tool_calls or []:
                    slot = calls.setdefault(tc.index or 0, {"name": "", "args": ""})
                    if tc.function:
                        if tc.function.name:
                            slot["name"] = tc.function.name
                        if tc.function.arguments:
                            slot["args"] += tc.function.arguments
        except openai.APIError as exc:
            raise ProviderError(f"{self.name} stream error: {type(exc).__name__}", kind="stream") from exc
        finally:
            try:
                await resp.close()
            except Exception:  # pragma: no cover - best effort
                pass

        if not spoke and not calls:
            # e.g. the token limit was used up by thinking: fail over instead of staying silent
            raise ProviderError(f"{self.name} returned an empty reply", kind="empty")
        for slot in calls.values():
            if not slot["name"]:
                raise MalformedToolCall("tool call without a name")
            try:
                args = json.loads(slot["args"] or "{}")
            except json.JSONDecodeError as exc:
                raise MalformedToolCall("tool arguments are not valid JSON") from exc
            yield ToolCall(slot["name"], args)
        yield Done()
