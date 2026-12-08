# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Hasrizal Husin
"""In-process event bus feeding the console over SSE."""
from __future__ import annotations

import asyncio
import json
import time
from collections import deque
from typing import Any, AsyncIterator


class Bus:
    def __init__(self, replay: int = 300):
        self._ring: deque[dict] = deque(maxlen=replay)
        self._subs: set[asyncio.Queue] = set()
        self._seq = 0

    def publish(self, type_: str, **data: Any) -> None:
        self._seq += 1
        ev = {"seq": self._seq, "ts": time.time(), "type": type_, **data}
        self._ring.append(ev)
        for q in list(self._subs):
            try:
                q.put_nowait(ev)
            except asyncio.QueueFull:  # slow console: drop rather than block a live call
                pass

    async def subscribe(self) -> AsyncIterator[dict]:
        q: asyncio.Queue = asyncio.Queue(maxsize=500)
        for ev in list(self._ring):
            q.put_nowait(ev)
        self._subs.add(q)
        try:
            while True:
                yield await q.get()
        finally:
            self._subs.discard(q)

    @staticmethod
    def sse(ev: dict) -> str:
        return f"data: {json.dumps(ev)}\n\n"
