# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Hasrizal Husin
"""Small security helpers: per-call WebSocket token, number masking, Twilio signature check."""
from __future__ import annotations

import hashlib
import hmac
import time

WS_TOKEN_MAX_AGE_S = 180


def sign_ws_token(secret: str, call_sid: str, now: float | None = None) -> str:
    ts = str(int(now if now is not None else time.time()))
    mac = hmac.new(secret.encode(), f"{call_sid}.{ts}".encode(), hashlib.sha256).hexdigest()
    return f"{ts}.{mac}"


def verify_ws_token(secret: str, call_sid: str, token: str, now: float | None = None) -> bool:
    if not secret or not call_sid or not token or "." not in token:
        return False
    ts, _, mac = token.partition(".")
    if not ts.isdigit():
        return False
    current = now if now is not None else time.time()
    if abs(current - int(ts)) > WS_TOKEN_MAX_AGE_S:
        return False
    expected = hmac.new(secret.encode(), f"{call_sid}.{ts}".encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, mac)


def mask_number(number: str | None) -> str:
    """Keep the first 3 and last 2 characters: +60*******34. Never log a full number."""
    if not number:
        return ""
    n = number.strip()
    if len(n) <= 6:
        return "*" * len(n)
    return n[:3] + "*" * (len(n) - 5) + n[-2:]
