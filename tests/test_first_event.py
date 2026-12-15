# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Hasrizal Husin
"""The first-event time limit must not wait for a slow-to-cancel request (14 Dec 2026: 5,203 ms for a 3.5 s limit)."""
import asyncio
import time

import pytest

from app.llm_base import Done, Failover, ProviderSelected, Token
from app.llm_chain import ChainRouter, Tier, _first_event


class SlowToCancel:
    """Never answers, and takes 1 s to finish after it is cancelled (like a request that closes slowly)."""
    name = "slow"

    async def stream(self, messages, tools, ctx):
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            await asyncio.sleep(1.0)
            raise
        yield Token("never")


class Quick:
    name = "quick"

    async def stream(self, messages, tools, ctx):
        yield Token("hello")
        yield Done()


class Empty:
    name = "empty"

    async def stream(self, messages, tools, ctx):
        return
        yield  # pragma: no cover


async def test_first_event_times_out_at_the_limit_not_after_the_cancel():
    agen = SlowToCancel().stream([], [], {}).__aiter__()
    t0 = time.perf_counter()
    with pytest.raises(asyncio.TimeoutError):
        await _first_event(agen, 0.2)
    assert (time.perf_counter() - t0) < 0.6
    await asyncio.sleep(1.2)  # let the background cancel finish; no error may surface


async def test_first_event_returns_event_and_done_for_empty_stream():
    assert (await _first_event(Quick().stream([], [], {}).__aiter__(), 1.0)).text == "hello"
    assert isinstance(await _first_event(Empty().stream([], [], {}).__aiter__(), 1.0), Done)


async def test_failover_waited_ms_is_close_to_the_limit_even_if_cancel_is_slow():
    chain = ChainRouter([Tier("slow", SlowToCancel(), None), Tier("quick", Quick(), None)],
                        first_token_timeout_s=0.2, bridge_phrase="Sorry.")
    t0 = time.perf_counter()
    events = [e async for e in chain.stream([], [], {})]
    elapsed = time.perf_counter() - t0
    fo = [e for e in events if isinstance(e, Failover)]
    assert len(fo) == 1 and 150 <= fo[0].waited_ms < 600
    assert any(isinstance(e, ProviderSelected) and e.name == "quick" for e in events)
    assert elapsed < 0.7
    await asyncio.sleep(1.2)


class Late:
    """Answers after 0.4 s."""
    name = "late"

    async def stream(self, messages, tools, ctx):
        await asyncio.sleep(0.4)
        yield Token("hi")
        yield Done()


async def test_waiting_event_sent_once_when_model_is_silent_then_answer_follows():
    from app.llm_base import Waiting
    chain = ChainRouter([Tier("late", Late(), None)], first_token_timeout_s=2.0, bridge_phrase="Sorry.",
                        wait_notice_s=0.1)
    events = [e async for e in chain.stream([], [], {})]
    kinds = [type(e).__name__ for e in events]
    assert kinds.count("Waiting") == 1
    assert kinds.index("Waiting") < kinds.index("ProviderSelected")
    assert any(isinstance(e, Token) and e.text == "hi" for e in events)
    assert isinstance(next(e for e in events if isinstance(e, Waiting)), Waiting)


async def test_no_waiting_event_when_model_is_quick_or_notice_is_off():
    chain = ChainRouter([Tier("quick", Quick(), None)], first_token_timeout_s=2.0, bridge_phrase="Sorry.",
                        wait_notice_s=0.5)
    assert not any(type(e).__name__ == "Waiting" for e in [e async for e in chain.stream([], [], {})])
    chain = ChainRouter([Tier("late", Late(), None)], first_token_timeout_s=2.0, bridge_phrase="Sorry.",
                        wait_notice_s=0.0)
    assert not any(type(e).__name__ == "Waiting" for e in [e async for e in chain.stream([], [], {})])


async def test_waiting_then_timeout_still_fails_over_at_the_limit():
    chain = ChainRouter([Tier("slow", SlowToCancel(), None), Tier("quick", Quick(), None)],
                        first_token_timeout_s=0.4, bridge_phrase="Sorry.", wait_notice_s=0.1)
    t0 = time.perf_counter()
    events = [e async for e in chain.stream([], [], {})]
    assert (time.perf_counter() - t0) < 0.9
    kinds = [type(e).__name__ for e in events]
    assert kinds.count("Waiting") == 1 and kinds.count("Failover") == 1
    await asyncio.sleep(1.2)
