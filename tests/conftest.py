# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Hasrizal Husin
"""Local Conversation Relay simulator: drives RelaySession exactly like Twilio would, with no network."""
from __future__ import annotations

import asyncio
import os
from typing import Any, Callable

import pytest
import pytest_asyncio

from app import nlu
from app.config import Settings
from app.db import Database
from app.llm_base import Done, Started, Token, ToolCall
from app.llm_chain import ChainRouter, CircuitBreaker, DeterministicProvider, FaultInjector, FaultyProvider, Tier
from app.telemetry import Bus
from app.tools import seed_sop
from app.ws_relay import Disconnected, RelaySession

# Tests must never see real keys, whether from owner/key.json or the shell.
os.environ["KEY_FILE"] = ""
for _name in ("META_API_KEY", "GEMINI_API_KEY", "TWILIO_AUTH_TOKEN"):
    os.environ.pop(_name, None)

DISCONNECT = object()


def smart_script(ctx: dict, messages: list[dict]) -> list[Any]:
    """Stands in for a well-behaved LLM: extracts slots with the keyword rules, otherwise asks a question."""
    found = nlu.extract_slots(ctx["user_text"])
    if found:
        return [ToolCall("record_details", found)]
    return [Token("Sure, "), Token("which "), Token("site "), Token("is "), Token("it?")]


class ScriptedProvider:
    def __init__(self, name: str, script: Callable = smart_script, token_delay: float = 0.0):
        self.name = name
        self.script = script
        self.token_delay = token_delay
        self.calls = 0

    async def stream(self, messages, tools, ctx):
        self.calls += 1
        yield Started()
        for ev in self.script(ctx, messages):
            if isinstance(ev, Token) and self.token_delay:
                await asyncio.sleep(self.token_delay)
            yield ev
        yield Done()


def make_settings(**kw) -> Settings:
    base = dict(
        _env_file=None, rules_first=False, db_path=":memory:", validate_twilio_signature=False, end_delay_per_char_s=0.0,
        llm_first_token_timeout_s=0.15, filler_after_s=0.05, wait_notice_s=0.0, ws_signing_secret="test-secret",
        breaker_failures=2, breaker_cooldown_s=60, max_call_seconds=30, bridge_phrase="Sorry, let me try that again.",
    )
    base.update(kw)
    return Settings(**base)


def make_chain(settings: Settings, providers: list[ScriptedProvider] | None = None, injector: FaultInjector | None = None):
    injector = injector or FaultInjector()
    providers = providers or [ScriptedProvider("local")]
    tiers = [
        Tier(p.name, FaultyProvider(p, injector), CircuitBreaker(settings.breaker_failures, settings.breaker_cooldown_s))
        for p in providers
    ]
    tiers.append(Tier("deterministic", FaultyProvider(DeterministicProvider(), injector), None))
    return ChainRouter(tiers, first_token_timeout_s=settings.llm_first_token_timeout_s, bridge_phrase=settings.bridge_phrase,
                       wait_notice_s=settings.wait_notice_s), injector


class Sim:
    """A fake Twilio side of one call."""

    def __init__(self, session: RelaySession):
        self.session = session
        self.out: list[dict] = []
        self.utterances: list[str] = []
        self._cur: list[str] = []
        self.inbox: asyncio.Queue = asyncio.Queue()
        self._changed = asyncio.Event()
        session.send = self._send
        self.task = asyncio.create_task(session.run(self._receive))

    async def _send(self, msg: dict) -> None:
        self.out.append(msg)
        if msg["type"] == "text":
            if msg["token"]:
                self._cur.append(msg["token"])
            if msg["last"]:
                text = "".join(self._cur).strip()
                self._cur = []
                if text:
                    self.utterances.append(text)
        self._changed.set()

    async def _receive(self) -> dict:
        item = await self.inbox.get()
        if item is DISCONNECT:
            raise Disconnected
        return item

    async def setup(self, **extra) -> None:
        await self.inbox.put({"type": "setup", "callSid": "CA_TEST", "from": "+60123456789", **extra})
        await asyncio.sleep(0.01)

    async def say(self, text: str) -> None:
        await self.inbox.put({"type": "prompt", "voicePrompt": text, "lang": "en-US", "last": True})

    async def interrupt(self, heard: str) -> None:
        await self.inbox.put({"type": "interrupt", "utteranceUntilInterrupt": heard, "durationUntilInterruptMs": 400})

    async def dtmf(self, digit: str) -> None:
        await self.inbox.put({"type": "dtmf", "digit": digit})

    async def hangup(self) -> None:
        await self.inbox.put(DISCONNECT)
        await asyncio.wait_for(self.task, 3)

    async def wait_for(self, pred: Callable[["Sim"], bool], timeout: float = 3.0) -> None:
        async def _loop():
            while not pred(self):
                self._changed.clear()
                if pred(self):
                    return
                await self._changed.wait()
        try:
            await asyncio.wait_for(_loop(), timeout)
        except asyncio.TimeoutError:
            raise AssertionError(f"condition not met. utterances={self.utterances} out={self.out[-5:]}")

    async def wait_utterance(self, needle: str, timeout: float = 3.0) -> str:
        await self.wait_for(lambda s: any(needle in u for u in s.utterances), timeout)
        return next(u for u in self.utterances if needle in u)

    @property
    def ended(self) -> bool:
        return any(m["type"] == "end" for m in self.out)


@pytest_asyncio.fixture
async def env():
    settings = make_settings()
    db = Database(":memory:")
    await db.connect()
    await seed_sop(db)
    bus = Bus()
    yield settings, db, bus
    await db.close()


@pytest_asyncio.fixture
async def new_call(env):
    settings, db, bus = env
    sims: list[Sim] = []

    def _make(chain=None, settings_override: Settings | None = None, channel: str = "pstn") -> Sim:
        s = settings_override or settings
        ch = chain or make_chain(s)[0]
        sess = RelaySession(send=None, settings=s, db=db, chain=ch, bus=bus, channel=channel)  # type: ignore[arg-type]
        sim = Sim(sess)
        sims.append(sim)
        return sim

    yield _make
    for sim in sims:
        if not sim.task.done():
            await sim.inbox.put(DISCONNECT)
    await asyncio.gather(*(asyncio.wait_for(s.task, 3) for s in sims), return_exceptions=True)
