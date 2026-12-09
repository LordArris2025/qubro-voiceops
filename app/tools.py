# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Hasrizal Husin
"""Deterministic tools. All data is synthetic demo data.

Only `record_details` is exposed to the LLM (slot capture). The other tools are run by
the state machine, never chosen by the model, and take schema-validated arguments only.
"""
from __future__ import annotations

import re
import time
from typing import Any, Awaitable, Callable, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from .config import Settings
from .db import Database
from .llm_base import MalformedToolCall
from .nlu import INCIDENT_TYPES, SEVERITIES, ZONES
from .security import mask_number

# ---------------------------------------------------------------- argument schemas

IncidentType = Literal[*INCIDENT_TYPES]
Zone = Literal[*ZONES]
Severity = Literal[*SEVERITIES]


class RecordDetailsArgs(BaseModel):
    """Slot capture (zone = site, severity = priority). Values are normalised later; unknown values are treated as 'not understood'."""

    model_config = ConfigDict(extra="forbid")
    incident_type: str | None = None
    zone: str | None = None
    severity: str | None = None
    summary: str | None = None

    @field_validator("incident_type", "zone", "severity", mode="before")
    @classmethod
    def _short_str(cls, v: Any) -> Any:
        if v is None or v == "":
            return None
        if not isinstance(v, str):
            raise ValueError("must be a string")
        return v[:60]

    @field_validator("summary", mode="before")
    @classmethod
    def _summary(cls, v: Any) -> Any:
        if v is None or v == "":
            return None
        if not isinstance(v, str):
            raise ValueError("must be a string")
        return re.sub(r"[\x00-\x1f\x7f]", " ", v).strip()[:200]


class LookupSopArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    incident_type: IncidentType
    zone: Zone


class CreateTicketArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    incident_type: IncidentType
    zone: Zone
    severity: Severity
    summary: str = Field(min_length=1, max_length=200)


class SendSmsArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ticket_ref: str = Field(pattern=r"^QV-\d{4}$")
    to_number: str = Field(pattern=r"^\+[1-9]\d{6,14}$")


# LLM-visible tools (kept hand-written and simple: enums, no anyOf, widest provider compatibility)
LLM_TOOL_SPECS: list[dict] = [
    {
        "type": "function",
        "function": {
            "name": "record_details",
            "description": (
                "Record the fault details the technician has just stated. Include only fields the caller actually gave. "
                "Never guess a missing field."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "incident_type": {"type": "string", "enum": list(INCIDENT_TYPES), "description": "Kind of fault."},
                    "zone": {"type": "string", "enum": list(ZONES), "description": "Site where the fault is."},
                    "severity": {"type": "string", "enum": list(SEVERITIES), "description": "Priority, p1 is most urgent. critical or urgent=p1, high=p2, medium=p3, low=p4."},
                    "summary": {"type": "string", "description": "Short factual note, under 200 characters."},
                },
            },
        },
    }
]

LLM_TOOL_MODELS: dict[str, type[BaseModel]] = {"record_details": RecordDetailsArgs}


def validate_tool_call(name: str, args: Any) -> BaseModel:
    """Validate an LLM tool call. Raises MalformedToolCall (a failover trigger)."""
    model = LLM_TOOL_MODELS.get(name)
    if model is None:
        raise MalformedToolCall(f"unknown or disallowed tool: {name!r}")
    if not isinstance(args, dict):
        raise MalformedToolCall("tool arguments are not an object")
    try:
        return model.model_validate(args)
    except ValidationError as exc:
        raise MalformedToolCall(f"invalid arguments for {name}: {exc.errors()[0]['msg']}") from exc


# ---------------------------------------------------------------- synthetic runbook data

ONCALL_ROLES = {
    "network_outage": "network engineer",
    "server_down": "systems engineer",
    "power_ups": "electrical engineer",
    "cctv_offline": "security systems engineer",
    "access_control": "access control engineer",
    "cooling": "facilities engineer",
}

RUNBOOK_STEPS: dict[str, list[str]] = {
    "network_outage": ["Check the upstream link and the switch power", "Note which port and power lights are off",
                       "Do not reboot the core switch before the engineer confirms"],
    "server_down": ["Check the server power and front panel lights", "Try the management console before any hard reset",
                    "Note any error code on screen"],
    "power_ups": ["Check the UPS panel for alarms and remaining runtime", "Do not open electrical panels",
                  "List the equipment that has lost power"],
    "cctv_offline": ["Check the camera power over ethernet port on the switch", "Confirm the recorder is powered on",
                     "Note which cameras are affected"],
    "access_control": ["Check that the door controller has power", "Use the approved manual override and log it",
                       "Do not leave a secured door unattended"],
    "cooling": ["Check the cooling unit panel for alarms", "Read and note the room temperature",
                "Keep rack doors and aisle containment closed"],
}


async def seed_sop(db: Database) -> None:
    if await db.sop_count() > 0:
        return
    for t in INCIDENT_TYPES:
        for z in ZONES:
            await db.upsert_sop(t, z, RUNBOOK_STEPS[t], ONCALL_ROLES[t])


# ---------------------------------------------------------------- executors

async def lookup_incident_sop(db: Database, args: LookupSopArgs) -> dict:
    row = await db.get_sop(args.incident_type, args.zone)
    if not row:
        return {"found": False}
    return {"found": True, "steps": row["steps"], "oncall_role": row["oncall_role"]}


async def create_dispatch_ticket(db: Database, call_id: int, idempotency_key: str, args: CreateTicketArgs) -> dict:
    ticket, created = await db.create_ticket(
        call_id, idempotency_key, args.incident_type, args.zone, args.severity, args.summary
    )
    return {"ticket_id": ticket["id"], "ref_code": ticket["ref_code"], "created": created}


async def send_sms_receipt(
    db: Database, settings: Settings, ticket_id: int, args: SendSmsArgs, client: httpx.AsyncClient | None = None,
) -> dict:
    """Send via Twilio when enabled and configured; otherwise record a mock receipt (shown in the console)."""
    masked = mask_number(args.to_number)
    can_send = bool(
        settings.sms_enabled and settings.twilio_account_sid and settings.twilio_auth_token
        and settings.twilio_phone_number
    )
    if can_send:
        own = client is None
        client = client or httpx.AsyncClient(timeout=10)
        try:
            resp = await client.post(
                f"https://api.twilio.com/2010-04-01/Accounts/{settings.twilio_account_sid}/Messages.json",
                auth=(settings.twilio_account_sid, settings.twilio_auth_token),
                data={
                    "To": args.to_number,
                    "From": settings.twilio_phone_number,
                    "Body": f"Qubro VoiceOps demo: your reference is {args.ticket_ref}. Synthetic data, not a real ticket.",
                },
            )
            if resp.status_code < 300:
                await db.add_sms_receipt(ticket_id, masked, "twilio", "sent")
                return {"mode": "twilio", "status": "sent"}
            await db.add_sms_receipt(ticket_id, masked, "mock", f"twilio_http_{resp.status_code}_fallback")
            return {"mode": "mock", "status": f"twilio_http_{resp.status_code}_fallback"}
        except httpx.HTTPError:
            await db.add_sms_receipt(ticket_id, masked, "mock", "twilio_error_fallback")
            return {"mode": "mock", "status": "twilio_error_fallback"}
        finally:
            if own:
                await client.aclose()
    await db.add_sms_receipt(ticket_id, masked, "mock", "recorded")
    return {"mode": "mock", "status": "recorded"}


async def run_tool(
    db: Database, call_id: int, turn_id: int | None, name: str, args: dict,
    fn: Callable[[], Awaitable[dict]],
) -> dict:
    """Run a tool, writing an audit row either way."""
    t0 = time.perf_counter()
    try:
        result = await fn()
    except Exception as exc:
        await db.log_tool_event(call_id, turn_id, name, args, {"error": type(exc).__name__}, False,
                                (time.perf_counter() - t0) * 1000)
        raise
    await db.log_tool_event(call_id, turn_id, name, args, result, True, (time.perf_counter() - t0) * 1000)
    return result
