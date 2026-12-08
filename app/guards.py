# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Hasrizal Husin
"""Cost and abuse guards: concurrency, daily cap, credit kill-switch, token rate limit."""
from __future__ import annotations

import time
from collections import defaultdict, deque

import httpx

from .config import Settings
from .db import Database


class CallLimiter:
    def __init__(self, settings: Settings, db: Database):
        self.settings = settings
        self.db = db
        self.active = 0
        self._credit_low = False
        self._credit_checked = 0.0

    async def credit_low(self) -> bool:
        """True when the Twilio balance is below the configured floor. Cached for 60 s. Not verified against a live account."""
        s = self.settings
        if s.credit_min_balance_usd <= 0 or not (s.twilio_account_sid and s.twilio_auth_token):
            return False
        if time.monotonic() - self._credit_checked < 60:
            return self._credit_low
        self._credit_checked = time.monotonic()
        try:
            async with httpx.AsyncClient(timeout=5) as c:
                r = await c.get(
                    f"https://api.twilio.com/2010-04-01/Accounts/{s.twilio_account_sid}/Balance.json",
                    auth=(s.twilio_account_sid, s.twilio_auth_token),
                )
            if r.status_code == 200:
                self._credit_low = float(r.json().get("balance", "0")) < s.credit_min_balance_usd
        except (httpx.HTTPError, ValueError):
            pass  # keep the last known state; a failed check must not take the line down
        return self._credit_low

    async def simulator_mode(self) -> bool:
        return self.settings.simulator_only or await self.credit_low()

    async def check_pstn(self) -> str | None:
        """Return None if a real call may start, else a short reason."""
        if await self.simulator_mode():
            return "simulator_mode"
        if self.active >= self.settings.max_concurrent_calls:
            return "busy"
        if await self.db.count_calls_today() >= self.settings.daily_call_cap:
            return "daily_cap"
        return None

    def try_acquire(self) -> bool:
        if self.active >= self.settings.max_concurrent_calls:
            return False
        self.active += 1
        return True

    def release(self) -> None:
        self.active = max(0, self.active - 1)


class RateLimiter:
    def __init__(self, per_minute: int):
        self.per_minute = per_minute
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        q = self._hits[key]
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= self.per_minute:
            return False
        q.append(now)
        return True
