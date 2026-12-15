# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Hasrizal Husin
"""LLM provider chain: ordered tiers, per-tier circuit breaker, failover, fault injection.

Failover triggers: connection error, HTTP 5xx/429, first event not within the timeout,
malformed or disallowed tool call, and mid-stream failure (continues after a short bridge phrase).
The deterministic tier needs no LLM and is never skipped.
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Any, AsyncIterator, Callable

from . import nlu
from .config import Settings
from .llm_base import (
    AllProvidersFailed, Done, Failover, LLMProvider, MalformedToolCall, ProviderError,
    ProviderSelected, Started, TierSkipped, Token, ToolCall, Waiting,
)
from .llm_openai import OpenAICompatProvider
from .tools import validate_tool_call


class CircuitBreaker:
    """Opens after N consecutive failures; stays open for `cooldown_s`, then allows one probe."""

    def __init__(self, failures: int, cooldown_s: float, clock: Callable[[], float] = time.monotonic):
        self.threshold = failures
        self.cooldown_s = cooldown_s
        self._clock = clock
        self.consecutive = 0
        self.open_until = 0.0

    def is_open(self) -> bool:
        return self._clock() < self.open_until

    def record_success(self) -> None:
        self.consecutive = 0
        self.open_until = 0.0

    def record_failure(self) -> None:
        self.consecutive += 1
        if self.consecutive >= self.threshold:
            self.open_until = self._clock() + self.cooldown_s

    def state(self) -> str:
        return "open" if self.is_open() else "closed"


FAULT_MODES = ("timeout", "500", "429", "malformed", "midstream")


class FaultInjector:
    """Demo/test hook. Modes: timeout, 500, 429, malformed, midstream, slow:<seconds>.

    Rules from the FAULT_INJECT env var stay until restart; rules set with a TTL expire by themselves.
    """

    def __init__(self, rules: dict[str, str] | None = None, clock: Callable[[], float] = time.monotonic):
        self.rules: dict[str, str] = dict(rules or {})
        self.expires: dict[str, float] = {}
        self.calls: dict[str, int] = {}
        self._clock = clock

    def set(self, tier: str, mode: str | None, ttl_s: float | None = None) -> None:
        self.expires.pop(tier, None)
        if mode:
            self.rules[tier] = mode
            if ttl_s:
                self.expires[tier] = self._clock() + ttl_s
        else:
            self.rules.pop(tier, None)

    def clear(self) -> None:
        self.rules.clear()
        self.expires.clear()

    def mode_for(self, tier: str) -> str | None:
        if tier in self.expires and self._clock() >= self.expires[tier]:
            self.set(tier, None)
        return self.rules.get(tier)

    def active(self) -> dict[str, str]:
        return {t: m for t in list(self.rules) if (m := self.mode_for(t))}


class FaultyProvider:
    """Wraps a provider and misbehaves on demand."""

    def __init__(self, inner: Any, injector: FaultInjector):
        self.inner = inner
        self.injector = injector
        self.name = inner.name

    async def stream(self, messages: list[dict], tools: list[dict], ctx: dict) -> AsyncIterator[Any]:
        self.injector.calls[self.name] = self.injector.calls.get(self.name, 0) + 1
        mode = self.injector.mode_for(self.name)
        if mode == "timeout":
            await asyncio.sleep(3600)
        elif mode in ("500", "429"):
            raise ProviderError(f"injected HTTP {mode}", status=int(mode), kind="http")
        elif mode == "malformed":
            yield Started()
            yield ToolCall("definitely_not_a_tool", {"x": 1})
            yield Done()
            return
        elif mode == "midstream":
            yield Started()
            yield Token("Sure, ")
            raise ProviderError("injected mid-stream failure", kind="stream")
        elif mode and mode.startswith("slow:"):
            await asyncio.sleep(float(mode.split(":", 1)[1]))
        async for ev in self.inner.stream(messages, tools, ctx):
            yield ev


class DeterministicProvider:
    """No LLM. Keyword extraction only; the agent asks fixed questions for whatever is missing."""

    name = "deterministic"

    async def stream(self, messages: list[dict], tools: list[dict], ctx: dict) -> AsyncIterator[Any]:
        yield Started()
        found = nlu.extract_slots(ctx.get("user_text", ""))
        if found:
            yield ToolCall("record_details", found)
        yield Done()


def _swallow(task: asyncio.Future) -> None:
    """Retrieve the result of an abandoned request so asyncio does not log it."""
    if not task.cancelled():
        task.exception()


def _start_first(agen: Any) -> "asyncio.Future":
    async def first() -> Any:
        try:
            return await agen.__anext__()
        except StopAsyncIteration:
            return Done()

    return asyncio.ensure_future(first())


async def _wait_first(task: "asyncio.Future", timeout_s: float) -> Any:
    """Wait up to timeout_s for the first event of a started request (see _first_event)."""
    try:
        done, _ = await asyncio.wait({task}, timeout=timeout_s)
    except asyncio.CancelledError:  # barge-in cancelled this turn: do not leave the request running
        task.cancel()
        task.add_done_callback(_swallow)
        raise
    if task in done:
        return task.result()
    task.cancel()
    task.add_done_callback(_swallow)
    raise asyncio.TimeoutError


async def _peek(task: "asyncio.Future", timeout_s: float) -> bool:
    """True if the request has produced its first event within timeout_s. Never cancels it on a timeout."""
    try:
        done, _ = await asyncio.wait({task}, timeout=timeout_s)
    except asyncio.CancelledError:
        task.cancel()
        task.add_done_callback(_swallow)
        raise
    return task in done


async def _first_event(agen: Any, timeout_s: float) -> Any:
    """First event of a provider stream, or asyncio.TimeoutError after exactly timeout_s.

    asyncio.wait_for waits for the cancelled request to finish before it raises, and on 14 Dec 2026 a
    failover turn took 5,203 ms for a 3.5 s limit (cleanup afterwards 0 ms). Here the slow request is
    cancelled in the background and the next tier starts at the limit.
    """
    return await _wait_first(_start_first(agen), timeout_s)


@dataclass
class Tier:
    name: str
    provider: Any
    breaker: CircuitBreaker | None  # None = never skipped (deterministic)


class ChainRouter:
    def __init__(self, tiers: list[Tier], *, first_token_timeout_s: float, bridge_phrase: str,
                 wait_notice_s: float = 0.0):
        self.tiers = tiers
        self.first_token_timeout_s = first_token_timeout_s
        self.bridge_phrase = bridge_phrase
        self.wait_notice_s = wait_notice_s  # 0 = never send a Waiting event

    def faults_active(self) -> bool:
        return any(
            injector.mode_for(t.name)
            for t in self.tiers
            if (injector := getattr(t.provider, "injector", None)) is not None
        )

    def reset_breakers(self) -> None:
        for t in self.tiers:
            if t.breaker:
                t.breaker.record_success()

    def breaker_states(self) -> dict[str, str]:
        return {t.name: (t.breaker.state() if t.breaker else "always-on") for t in self.tiers}

    async def stream(self, messages: list[dict], tools: list[dict], ctx: dict) -> AsyncIterator[Any]:
        emitted_text = False
        noticed = False  # at most one Waiting event per turn
        for tier in self.tiers:
            if tier.breaker and tier.breaker.is_open():
                yield TierSkipped(tier.name)
                continue
            t0 = time.perf_counter()
            agen = tier.provider.stream(messages, tools, ctx).__aiter__()
            failure: tuple[str, str] | None = None
            try:
                task = _start_first(agen)
                notice = self.wait_notice_s
                if notice and not noticed and notice < self.first_token_timeout_s:
                    if not await _peek(task, notice):
                        # Nothing yet: tell the agent, and keep waiting for the same request.
                        noticed = True
                        try:
                            yield Waiting(notice * 1000)
                        except BaseException:  # the turn was cancelled while the filler was being sent
                            task.cancel()
                            task.add_done_callback(_swallow)
                            raise
                        first = await _wait_first(task, self.first_token_timeout_s - notice)
                    else:
                        first = task.result()
                else:
                    first = await _wait_first(task, self.first_token_timeout_s)
                yield ProviderSelected(tier.name, (time.perf_counter() - t0) * 1000)
                pending: Any = first
                while True:
                    ev = pending
                    if isinstance(ev, ToolCall):
                        validate_tool_call(ev.name, ev.args)  # raises MalformedToolCall
                    if isinstance(ev, Token):
                        emitted_text = True
                    yield ev
                    if isinstance(ev, Done):
                        break
                    try:
                        pending = await agen.__anext__()
                    except StopAsyncIteration:
                        yield Done()
                        break
                if tier.breaker:
                    tier.breaker.record_success()
                return
            except asyncio.TimeoutError:
                failure = ("timeout", f"no output within {self.first_token_timeout_s}s")
            except MalformedToolCall as exc:
                failure = ("malformed", str(exc))
            except ProviderError as exc:
                failure = (exc.kind, str(exc))
            except Exception as exc:  # a provider bug must not kill the call
                failure = ("exception", f"{type(exc).__name__}: {exc}")
            finally:
                waited_ms = (time.perf_counter() - t0) * 1000
                c0 = time.perf_counter()
                try:
                    await agen.aclose()
                except Exception:  # pragma: no cover
                    pass
                cleanup_ms = (time.perf_counter() - c0) * 1000
            kind, reason = failure
            if tier.breaker:
                tier.breaker.record_failure()
            yield Failover(tier.name, reason, kind, waited_ms, cleanup_ms)
            if emitted_text:
                yield Token(" " + self.bridge_phrase + " ")
                emitted_text = False
        raise AllProvidersFailed("every tier failed")


def make_openai_provider(name: str, settings: Settings, timeout_s: float | None = None) -> OpenAICompatProvider:
    """The one place that knows each model tier's parameters (also used by tools/bench_llm.py)."""
    timeout = timeout_s or settings.llm_request_timeout_s
    if name == "local":
        return OpenAICompatProvider(
            name="local", base_url=settings.local_base_url, api_key=settings.local_api_key,
            model=settings.local_model, timeout_s=timeout,
            max_tokens=settings.llm_max_tokens, temperature=settings.llm_temperature,
            extra_body={"reasoning_effort": settings.local_reasoning_effort} if settings.local_reasoning_effort else None,
        )
    if name == "meta":
        effort = settings.meta_reasoning_effort
        return OpenAICompatProvider(
            name="meta", base_url=settings.meta_base_url, api_key=settings.meta_api_key,
            model=settings.meta_model, timeout_s=timeout, max_tokens=settings.meta_max_tokens,
            token_param="max_completion_tokens",
            temperature=None,  # Meta recommends leaving it unset
            extra_body={"reasoning_effort": effort} if effort else None,
        )
    effort = settings.gemini_reasoning_effort
    return OpenAICompatProvider(
        name="gemini", base_url=settings.gemini_base_url, api_key=settings.gemini_api_key,
        model=settings.gemini_model, timeout_s=timeout, max_tokens=settings.gemini_max_tokens,
        temperature=None,  # sampling parameters are deprecated for Gemini 3.8 Flash
        extra_body={"reasoning_effort": effort} if effort else None,
    )


def build_chain(settings: Settings, injector: FaultInjector | None = None) -> tuple[ChainRouter, FaultInjector]:
    injector = injector or FaultInjector(settings.fault_rules)
    tiers: list[Tier] = []
    for name in settings.chain_tiers:
        provider: Any
        keys = {"meta": settings.meta_api_key, "gemini": settings.gemini_api_key}
        if name == "local" or keys.get(name):
            provider = make_openai_provider(name, settings)
        elif name in keys:
            continue  # tier unavailable without a key; skipped silently, shown in /health
        elif name == "deterministic":
            provider = DeterministicProvider()
        else:
            continue
        provider = FaultyProvider(provider, injector)
        breaker = None if name == "deterministic" else CircuitBreaker(settings.breaker_failures, settings.breaker_cooldown_s)
        tiers.append(Tier(name, provider, breaker))
    router = ChainRouter(
        tiers, first_token_timeout_s=settings.llm_first_token_timeout_s, bridge_phrase=settings.bridge_phrase,
        wait_notice_s=settings.wait_notice_s,
    )
    return router, injector
