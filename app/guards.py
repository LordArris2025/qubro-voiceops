# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Hasrizal Husin
"""Cost and abuse guards: concurrency, daily cap, credit kill-switch, token rate limit."""
from __future__ import annotations

import ipaddress
import re
import time
from collections import defaultdict, deque
from datetime import datetime, timezone

import httpx

from .config import Settings
from .db import Database


E164 = re.compile(r"^\+\d{6,15}$")


def client_ip(socket_host: str | None, forwarded_for: str | None, hops: int) -> str:
    """Address of the visitor. hops = number of trusted proxies in front of the app (0: the socket address).

    The proxies each add the address they saw to the END of X-Forwarded-For, so with hops=1 the last entry is
    the visitor and anything before it may be faked. Without enough entries we fall back to the socket address.
    """
    if hops > 0:
        parts = [p.strip() for p in (forwarded_for or "").split(",") if p.strip()]
        if len(parts) >= hops:
            return parts[-hops]
    return socket_host or "unknown"


def ip_bucket(ip: str) -> str | None:
    """Key that the per-visitor limit counts under, or None when visitors cannot be told apart.

    Private, loopback and unparsable addresses are what a proxy or a test client looks like, so they are not
    limited per visitor (the all-visitors limit still applies). IPv6 counts per /64 so that a visitor cannot
    get a fresh bucket by changing the last half of the address.
    """
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return None
    if not addr.is_global:
        return None
    if isinstance(addr, ipaddress.IPv6Address):
        return str(ipaddress.ip_network(f"{addr}/64", strict=False))
    return str(addr)


class DailyCounter:
    """Counts per key for the current UTC day. In memory only: never written to disk, gone on restart."""

    MAX_KEYS = 20000  # when full, new keys are not tracked (the all-visitors limit still applies)

    def __init__(self) -> None:
        self._day = ""
        self._n: dict[str, int] = {}

    def _roll(self) -> None:
        day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if day != self._day:
            self._day = day
            self._n.clear()

    def count(self, key: str) -> int:
        self._roll()
        return self._n.get(key, 0)

    def add(self, key: str) -> None:
        self._roll()
        if key in self._n or len(self._n) < self.MAX_KEYS:
            self._n[key] = self._n.get(key, 0) + 1


class CallLimiter:
    def __init__(self, settings: Settings, db: Database):
        self.settings = settings
        self.db = db
        self.active = 0
        self._credit_low = False
        self._credit_checked = 0.0
        self._sim_visitors = DailyCounter()
        self._phone_numbers = DailyCounter()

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

    async def check_pstn(self, from_number: str | None = None) -> str | None:
        """Return None if a real call may start, else a short reason.

        The per-number limit is skipped when the caller number is hidden or not a normal number, because
        callers cannot be told apart then; the all-callers limit still applies.
        """
        if await self.simulator_mode():
            return "simulator_mode"
        if self.active >= self.settings.max_concurrent_calls:
            return "busy"
        if await self.db.count_calls_today() >= self.settings.daily_call_cap:
            return "daily_cap"
        cap = self.settings.phone_per_number_daily_cap
        if cap > 0 and from_number and E164.match(from_number.strip()):
            if self._phone_numbers.count(from_number.strip()) >= cap:
                return "number_cap"
        return None

    def record_pstn(self, from_number: str | None) -> None:
        """Count an accepted phone call against its caller number (memory only)."""
        if from_number and E164.match(from_number.strip()):
            self._phone_numbers.add(from_number.strip())

    def sim_visitor_blocked(self, bucket: str | None) -> bool:
        cap = self.settings.sim_per_ip_daily_cap
        return cap > 0 and bucket is not None and self._sim_visitors.count(bucket) >= cap

    def sim_visitor_record(self, bucket: str | None) -> None:
        if bucket is not None:
            self._sim_visitors.add(bucket)

    async def check_sim(self) -> str | None:
        """Return None if a web simulator call may start, else a short reason.

        The count comes from the database, so it restarts from zero when the host loses its files.
        Calls that start at the same moment can overshoot the cap by at most MAX_CONCURRENT_CALLS - 1.
        """
        if await self.db.count_calls_today("web-sim") >= self.settings.sim_daily_cap:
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
