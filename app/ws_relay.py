# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Hasrizal Husin
"""Conversation Relay WebSocket session.

Transport-agnostic: `send` and `receive` are injected, so the same class serves Twilio
(/ws/voice), the console simulator (/ws/sim) and the test simulator.

Inbound:  setup, prompt, interrupt, dtmf, error (info and others ignored)
Outbound: text {token, last}, end {handoffData}
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
from typing import Any, Awaitable, Callable

from .agent import Agent, EndCall, Speak
from .config import Settings
from .db import Database
from .llm_chain import ChainRouter
from .security import mask_number
from .telemetry import Bus

log = logging.getLogger("voiceops.relay")

Send = Callable[[dict], Awaitable[None]]
Receive = Callable[[], Awaitable[dict]]
VerifySetup = Callable[[dict], bool]


class AuthError(Exception):
    pass


class Disconnected(Exception):
    pass


class RelaySession:
    def __init__(
        self, *, send: Send, settings: Settings, db: Database, chain: ChainRouter, bus: Bus,
        channel: str = "pstn", verify_setup: VerifySetup | None = None, send_greeting: bool = False,
    ):
        self.send = send
        self.settings = settings
        self.db = db
        self.chain = chain
        self.bus = bus
        self.channel = channel
        self.verify_setup = verify_setup
        self.send_greeting = send_greeting
        self.agent: Agent | None = None
        self.call_id: int | None = None
        self.call_sid: str | None = None
        self._turn_task: asyncio.Task | None = None
        self._cap_task: asyncio.Task | None = None
        self._done = asyncio.Event()
        self._started_at = time.monotonic()
        self._pending_end: EndCall | None = None
        self._finalized = False

    # ------------------------------------------------------------------ main loop

    async def run(self, receive: Receive) -> None:
        try:
            while not self._done.is_set():
                recv = asyncio.ensure_future(receive())
                stop = asyncio.ensure_future(self._done.wait())
                finished, _ = await asyncio.wait({recv, stop}, return_when=asyncio.FIRST_COMPLETED)
                if recv not in finished:
                    recv.cancel()
                    break
                stop.cancel()
                try:
                    msg = recv.result()
                except Disconnected:
                    break
                await self.handle(msg)
        finally:
            await self.shutdown("caller_hangup")

    async def handle(self, msg: dict) -> None:
        kind = msg.get("type")
        if kind == "setup":
            await self._on_setup(msg)
        elif self.agent is None:
            return  # nothing is accepted before a valid setup
        elif kind == "prompt":
            if msg.get("last", True) and (msg.get("voicePrompt") or "").strip():
                await self._start_turn(self.agent.on_user_text(msg["voicePrompt"], time.perf_counter()))
        elif kind == "interrupt":
            await self._on_interrupt(msg)
        elif kind == "dtmf":
            self.bus.publish("dtmf", call_id=self.call_id, digit=str(msg.get("digit", ""))[:1])
            if str(msg.get("digit")) == "0":
                await self._cancel_turn()
                await self.agent.on_interrupt(None)
                await self._start_turn(self.agent.handoff("dtmf_0"))
        elif kind == "error":
            self.bus.publish("twilio_error", call_id=self.call_id, description=str(msg.get("description", ""))[:200])
            log.warning("conversation relay error: %s", str(msg.get("description", ""))[:200])
            await self._cancel_turn()
            self._pending_end = EndCall("twilio_error")
            await self._do_end()

    # ------------------------------------------------------------------ handlers

    async def _on_setup(self, msg: dict) -> None:
        if self.agent is not None:
            return
        if self.verify_setup and not self.verify_setup(msg):
            raise AuthError("setup token rejected")
        self.call_sid = msg.get("callSid")
        raw_from = msg.get("from")
        self.call_id = await self.db.create_call(self.call_sid, self.channel, mask_number(raw_from))
        self.agent = Agent(
            settings=self.settings, db=self.db, chain=self.chain, call_id=self.call_id,
            caller_number=raw_from, emit=self._emit,
        )
        greeting = await self.agent.start()
        self.bus.publish("call_started", call_id=self.call_id, channel=self.channel, from_masked=mask_number(raw_from))
        self._cap_task = asyncio.create_task(self._time_cap())
        if self.send_greeting:  # PSTN greeting is played by Twilio (welcomeGreeting); the simulator sends it itself
            await self.send({"type": "text", "token": greeting, "last": True})

    async def _on_interrupt(self, msg: dict) -> None:
        assert self.agent
        await self._cancel_turn()  # stop the LLM task and drop everything not yet sent
        await self.agent.on_interrupt(msg.get("utteranceUntilInterrupt"))
        if self.agent.resume_needed:
            await self._start_turn(self.agent.resume())

    async def _time_cap(self) -> None:
        await asyncio.sleep(self.settings.max_call_seconds)
        if self.agent and not self._done.is_set():
            await self._cancel_turn()
            await self.agent.on_interrupt(None)
            await self._start_turn(self.agent.finish(
                "time_cap", "We have reached the time limit for this demo call. Goodbye."))

    # ------------------------------------------------------------------ turn task management

    def _emit(self, type_: str, data: dict) -> None:
        self.bus.publish(type_, call_id=self.call_id, **data)

    async def _start_turn(self, agen: Any) -> None:
        await self._cancel_turn()
        self._turn_task = asyncio.create_task(self._run_turn(agen))

    async def _cancel_turn(self) -> None:
        task, self._turn_task = self._turn_task, None
        if task and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task

    async def _run_turn(self, agen: Any) -> None:
        try:
            async for ev in agen:
                if isinstance(ev, Speak):
                    await self.send({"type": "text", "token": ev.text, "last": ev.last})
                elif isinstance(ev, EndCall):
                    self._pending_end = ev
        except asyncio.CancelledError:
            with contextlib.suppress(Exception):
                await agen.aclose()
            raise
        except Exception:
            log.exception("turn failed")
            with contextlib.suppress(Exception):
                await self.send({"type": "text", "token": "Sorry, something went wrong.", "last": True})
            return
        if self._pending_end:
            await self._do_end()

    async def _do_end(self) -> None:
        ev, self._pending_end = self._pending_end, None
        if ev is None or self._done.is_set():
            return
        if ev.reason != "twilio_error" and self.channel == "pstn":
            # Give Twilio's TTS time to speak the last sentence before we hang up. The per-character
            # rate is a guess: verify on a real call and tune END_DELAY_PER_CHAR_S.
            last_len = len(self.agent.history[-1]["content"]) if self.agent and self.agent.history else 0
            await asyncio.sleep(min(self.settings.end_delay_max_s, last_len * self.settings.end_delay_per_char_s))
        end: dict = {"type": "end"}
        if ev.handoff is not None:
            end["handoffData"] = json.dumps(ev.handoff)
        with contextlib.suppress(Exception):
            await self.send(end)
        if self.agent:
            self.agent.end_reason = ev.reason
        self._done.set()

    async def shutdown(self, reason: str) -> None:
        if self._finalized:
            return
        self._finalized = True
        self._done.set()
        if self._cap_task:
            self._cap_task.cancel()
        # never cancel the turn that is currently sending `end`
        current = asyncio.current_task()
        if self._turn_task and self._turn_task is not current:
            await self._cancel_turn()
        if self.agent and self.call_id is not None:
            if self.agent._turn_open:
                await self.agent.on_interrupt(None)
            duration = time.monotonic() - self._started_at
            await self.agent.finalize(reason, duration)
            self.bus.publish(
                "call_ended", call_id=self.call_id, reason=self.agent.end_reason, duration_s=round(duration, 1),
                failovers=self.agent.failovers,
            )
