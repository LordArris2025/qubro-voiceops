# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Hasrizal Husin
"""TwiML builders. Built by hand with escaping; attributes follow the Conversation Relay docs."""
from __future__ import annotations

from xml.sax.saxutils import escape, quoteattr

from .config import Settings

HINTS = (
    "network outage, core switch, server down, UPS, CCTV, access control, cooling, "
    "Block A, Block B, Block C, Data Hall 1, Data Hall 2, P1, P2, P3, P4, SMS"
)


def conversation_relay_twiml(settings: Settings, greeting: str, ws_token: str) -> str:
    attrs = {
        "url": f"{settings.ws_base_url}/ws/voice",
        "welcomeGreeting": greeting,
        "language": settings.cr_language,
        "transcriptionProvider": settings.cr_transcription_provider,
        "ttsProvider": settings.cr_tts_provider,
        "interruptible": "any",
        "dtmfDetection": "true",
        "hints": HINTS,
    }
    if settings.cr_voice:
        attrs["voice"] = settings.cr_voice
    rendered = " ".join(f"{k}={quoteattr(v)}" for k, v in attrs.items())
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f"<Response><Connect><ConversationRelay {rendered}>"
        f'<Parameter name="wsToken" value={quoteattr(ws_token)}/>'
        "</ConversationRelay></Connect></Response>"
    )


def reject_twiml(message: str) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f"<Response><Say>{escape(message)}</Say><Hangup/></Response>"
    )
