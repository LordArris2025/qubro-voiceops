# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Hasrizal Husin
"""SQLite storage (aiosqlite). One shared connection, writes serialised by a lock."""
from __future__ import annotations

import asyncio
import json
import random
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import aiosqlite

SCHEMA = """
CREATE TABLE IF NOT EXISTS calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    call_sid TEXT,
    channel TEXT NOT NULL,
    from_masked TEXT,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    end_reason TEXT,
    duration_s REAL,
    provider_failovers INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS turns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    call_id INTEGER NOT NULL REFERENCES calls(id),
    role TEXT NOT NULL,
    text TEXT NOT NULL,
    started_at TEXT NOT NULL,
    first_token_ms REAL,
    provider TEXT,
    interrupted INTEGER NOT NULL DEFAULT 0,
    spoken_text TEXT
);
CREATE TABLE IF NOT EXISTS tickets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ref_code TEXT NOT NULL UNIQUE,
    call_id INTEGER NOT NULL REFERENCES calls(id),
    idempotency_key TEXT NOT NULL UNIQUE,
    incident_type TEXT NOT NULL,
    zone TEXT NOT NULL,
    severity TEXT NOT NULL,
    summary TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tool_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    call_id INTEGER NOT NULL REFERENCES calls(id),
    turn_id INTEGER,
    tool_name TEXT NOT NULL,
    args_json TEXT NOT NULL,
    result_json TEXT,
    ok INTEGER NOT NULL,
    duration_ms REAL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sms_receipts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id INTEGER NOT NULL REFERENCES tickets(id),
    to_number TEXT NOT NULL,
    mode TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS runbooks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    incident_type TEXT NOT NULL,
    zone TEXT NOT NULL,
    steps_json TEXT NOT NULL,
    oncall_role TEXT NOT NULL,
    UNIQUE (incident_type, zone)
);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class Database:
    def __init__(self, path: str):
        self.path = path
        self._conn: aiosqlite.Connection | None = None
        self._lock = asyncio.Lock()

    async def connect(self) -> None:
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(self.path)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.execute("PRAGMA foreign_keys = ON")
        if self.path != ":memory:":
            await self._conn.execute("PRAGMA journal_mode = WAL")
        await self._conn.executescript(SCHEMA)
        await self._conn.commit()

    async def close(self) -> None:
        if self._conn:
            await self._conn.close()
            self._conn = None

    @property
    def conn(self) -> aiosqlite.Connection:
        assert self._conn is not None, "Database.connect() was not called"
        return self._conn

    async def _write(self, sql: str, params: tuple = ()) -> int:
        async with self._lock:
            cur = await self.conn.execute(sql, params)
            await self.conn.commit()
            return cur.lastrowid or 0

    async def _one(self, sql: str, params: tuple = ()) -> dict[str, Any] | None:
        async with self.conn.execute(sql, params) as cur:
            row = await cur.fetchone()
        return dict(row) if row else None

    async def _all(self, sql: str, params: tuple = ()) -> list[dict[str, Any]]:
        async with self.conn.execute(sql, params) as cur:
            rows = await cur.fetchall()
        return [dict(r) for r in rows]

    # calls
    async def create_call(self, call_sid: str | None, channel: str, from_masked: str) -> int:
        return await self._write(
            "INSERT INTO calls (call_sid, channel, from_masked, started_at) VALUES (?,?,?,?)",
            (call_sid, channel, from_masked, now_iso()),
        )

    async def end_call(self, call_id: int, end_reason: str, duration_s: float, failovers: int) -> None:
        await self._write(
            "UPDATE calls SET ended_at=?, end_reason=?, duration_s=?, provider_failovers=? WHERE id=?",
            (now_iso(), end_reason, round(duration_s, 2), failovers, call_id),
        )

    async def get_call(self, call_id: int) -> dict[str, Any] | None:
        return await self._one("SELECT * FROM calls WHERE id=?", (call_id,))

    async def count_calls_today(self, channel: str = "pstn") -> int:
        """Calls started since 00:00 UTC on the given channel ('pstn' or 'web-sim')."""
        day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        row = await self._one("SELECT COUNT(*) AS n FROM calls WHERE started_at >= ? AND channel=?", (day, channel))
        return int(row["n"]) if row else 0

    # turns
    async def add_turn(
        self, call_id: int, role: str, text: str, *, first_token_ms: float | None = None,
        provider: str | None = None, interrupted: bool = False, spoken_text: str | None = None,
    ) -> int:
        return await self._write(
            "INSERT INTO turns (call_id, role, text, started_at, first_token_ms, provider, interrupted, spoken_text)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (call_id, role, text, now_iso(), first_token_ms, provider, int(interrupted), spoken_text),
        )

    async def mark_turn_interrupted(self, turn_id: int, spoken_text: str) -> None:
        await self._write("UPDATE turns SET interrupted=1, spoken_text=? WHERE id=?", (spoken_text, turn_id))

    async def list_turns(self, call_id: int) -> list[dict[str, Any]]:
        return await self._all("SELECT * FROM turns WHERE call_id=? ORDER BY id", (call_id,))

    # tool events
    async def log_tool_event(
        self, call_id: int, turn_id: int | None, tool_name: str, args: dict, result: dict | None,
        ok: bool, duration_ms: float,
    ) -> int:
        return await self._write(
            "INSERT INTO tool_events (call_id, turn_id, tool_name, args_json, result_json, ok, duration_ms, created_at)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (call_id, turn_id, tool_name, json.dumps(args), json.dumps(result) if result is not None else None,
             int(ok), round(duration_ms, 2), now_iso()),
        )

    async def list_tool_events(self, call_id: int) -> list[dict[str, Any]]:
        return await self._all("SELECT * FROM tool_events WHERE call_id=? ORDER BY id", (call_id,))

    # runbooks
    async def upsert_sop(self, incident_type: str, zone: str, steps: list[str], oncall_role: str) -> None:
        await self._write(
            "INSERT INTO runbooks (incident_type, zone, steps_json, oncall_role) VALUES (?,?,?,?)"
            " ON CONFLICT(incident_type, zone) DO UPDATE SET steps_json=excluded.steps_json, oncall_role=excluded.oncall_role",
            (incident_type, zone, json.dumps(steps), oncall_role),
        )

    async def get_sop(self, incident_type: str, zone: str) -> dict[str, Any] | None:
        row = await self._one("SELECT * FROM runbooks WHERE incident_type=? AND zone=?", (incident_type, zone))
        if row:
            row["steps"] = json.loads(row.pop("steps_json"))
        return row

    async def sop_count(self) -> int:
        row = await self._one("SELECT COUNT(*) AS n FROM runbooks")
        return int(row["n"]) if row else 0

    # tickets
    async def create_ticket(
        self, call_id: int, idempotency_key: str, incident_type: str, zone: str, severity: str, summary: str,
    ) -> tuple[dict[str, Any], bool]:
        """Insert a ticket once per idempotency key. Returns (ticket, created)."""
        async with self._lock:
            existing = await self._one("SELECT * FROM tickets WHERE idempotency_key=?", (idempotency_key,))
            if existing:
                return existing, False
            for _ in range(20):
                ref = f"QV-{random.randint(0, 9999):04d}"
                if not await self._one("SELECT 1 FROM tickets WHERE ref_code=?", (ref,)):
                    break
            else:  # pragma: no cover - 10k codes; demo volume never gets here
                raise RuntimeError("could not allocate a reference code")
            await self.conn.execute(
                "INSERT INTO tickets (ref_code, call_id, idempotency_key, incident_type, zone, severity, summary, created_at)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (ref, call_id, idempotency_key, incident_type, zone, severity, summary, now_iso()),
            )
            await self.conn.commit()
            row = await self._one("SELECT * FROM tickets WHERE idempotency_key=?", (idempotency_key,))
        assert row is not None
        return row, True

    async def get_ticket_by_ref(self, ref_code: str) -> dict[str, Any] | None:
        return await self._one("SELECT * FROM tickets WHERE ref_code=?", (ref_code,))

    async def list_tickets(self, limit: int = 20) -> list[dict[str, Any]]:
        return await self._all("SELECT * FROM tickets ORDER BY id DESC LIMIT ?", (limit,))

    async def count_tickets(self) -> int:
        row = await self._one("SELECT COUNT(*) AS n FROM tickets")
        return int(row["n"]) if row else 0

    # SMS
    async def add_sms_receipt(self, ticket_id: int, to_masked: str, mode: str, status: str) -> int:
        return await self._write(
            "INSERT INTO sms_receipts (ticket_id, to_number, mode, status, created_at) VALUES (?,?,?,?,?)",
            (ticket_id, to_masked, mode, status, now_iso()),
        )

    async def list_sms_receipts(self) -> list[dict[str, Any]]:
        return await self._all("SELECT * FROM sms_receipts ORDER BY id")


def monotonic_ms() -> float:
    return time.perf_counter() * 1000.0
