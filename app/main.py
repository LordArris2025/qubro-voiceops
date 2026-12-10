# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Hasrizal Husin
"""FastAPI entry point: TwiML webhook, Conversation Relay WebSocket, simulator, SSE feed, access tokens."""
from __future__ import annotations

import asyncio
import hmac
import json
import logging
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, Response, WebSocket, WebSocketDisconnect
from starlette.requests import HTTPConnection
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict
from twilio.request_validator import RequestValidator

from . import __version__
from .agent import GREETING_TEXT
from .config import Settings
from .db import Database
from .guards import CallLimiter, RateLimiter, client_ip, ip_bucket
from .llm_chain import FAULT_MODES, ChainRouter, FaultInjector, build_chain
from .security import mask_number, sign_ws_token, verify_ws_token
from .telemetry import Bus
from .tools import seed_sop
from .twiml import conversation_relay_twiml, reject_twiml
from .ws_relay import AuthError, Disconnected, RelaySession

log = logging.getLogger("voiceops")
WEB_DIR = Path(__file__).resolve().parent.parent / "web"
SIM_LIMIT_MESSAGES = {
    "daily_cap": "The web simulator has reached its daily limit for all visitors (it uses paid model tokens). "
                 "It resets at 00:00 UTC. You can also call the demo phone number.",
    "ip_cap": "You have reached the daily limit of simulator calls for one visitor (it uses paid model tokens). "
              "It resets at 00:00 UTC. You can also call the demo phone number.",
    "busy": "The simulator is busy with other callers. Please try again in a minute.",
}


class FaultRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tier: str = ""
    mode: str = ""  # empty clears every injected fault


def create_app(
    settings: Settings | None = None, chain: ChainRouter | None = None, injector: FaultInjector | None = None,
) -> FastAPI:
    settings = settings or Settings()
    if not settings.ws_signing_secret:
        settings = settings.model_copy(update={"ws_signing_secret": secrets.token_hex(32)})  # per-process fallback
    bus = Bus()
    db = Database(settings.db_path)
    if chain is None:
        chain, injector = build_chain(settings, injector)
    injector = injector or FaultInjector()
    limiter = CallLimiter(settings, db)
    token_limit = RateLimiter(per_minute=10)
    admin_limit = RateLimiter(per_minute=20)
    whoami_limit = RateLimiter(per_minute=20)

    def visitor_ip(conn: HTTPConnection) -> str:
        """The visitor's address, honouring TRUSTED_PROXY_HOPS (see config.py)."""
        return client_ip(conn.client.host if conn.client else None,
                         conn.headers.get("x-forwarded-for"), settings.trusted_proxy_hops)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        await db.connect()
        await seed_sop(db)
        yield
        await db.close()

    app = FastAPI(title="Qubro VoiceOps", version=__version__, lifespan=lifespan)
    app.state.settings = settings
    app.state.db = db
    app.state.bus = bus
    app.state.chain = chain
    app.state.injector = injector
    app.state.limiter = limiter

    # ------------------------------------------------------------------ plain HTTP

    @app.api_route("/health", methods=["GET", "HEAD"])  # HEAD too: some uptime monitors use it
    async def health() -> dict:
        return {
            "status": "ok", "version": __version__, "active_calls": limiter.active,
            "simulator_mode": await limiter.simulator_mode(), "chain": chain.breaker_states(),
            "tickets": await db.count_tickets(),
            "phone_configured": bool(settings.twilio_phone_number and settings.twilio_auth_token),
            "fault_api": bool(settings.fault_admin_token), "faults": injector.active(),
        }

    @app.get("/")
    async def console() -> Response:
        return FileResponse(WEB_DIR / "index.html")

    @app.get("/api/tickets")
    async def tickets() -> list[dict]:
        return await db.list_tickets(20)

    @app.get("/api/feed")
    async def feed() -> StreamingResponse:
        async def gen():
            yield ": connected\n\n"
            async for ev in bus.subscribe():
                yield bus.sse(ev)
        return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})

    @app.get("/api/token")
    async def token(request: Request) -> JSONResponse:
        """Short-lived browser softphone token from a dedicated API key (not the main Auth Token)."""
        ip = visitor_ip(request)
        if not token_limit.allow(ip):
            return JSONResponse({"error": "rate_limited"}, status_code=429)
        s = settings
        if await limiter.simulator_mode() or not (
            s.twilio_account_sid and s.twilio_api_key_sid and s.twilio_api_key_secret and s.twilio_twiml_app_sid
        ):
            return JSONResponse({"simulator": True, "error": "softphone_unavailable"}, status_code=503)
        from twilio.jwt.access_token import AccessToken
        from twilio.jwt.access_token.grants import VoiceGrant

        at = AccessToken(s.twilio_account_sid, s.twilio_api_key_sid, s.twilio_api_key_secret,
                         identity=f"console-{secrets.token_hex(4)}", ttl=300)
        at.add_grant(VoiceGrant(outgoing_application_sid=s.twilio_twiml_app_sid, incoming_allow=False))
        jwt = at.to_jwt()
        return JSONResponse({"token": jwt.decode() if isinstance(jwt, bytes) else jwt, "ttl": 300})

    @app.get("/api/whoami")
    async def whoami(request: Request) -> JSONResponse:
        """Shows the caller their own address as the server sees it. Used once after deploying behind a proxy
        to choose TRUSTED_PROXY_HOPS (README, "Per-visitor limits"). Returns nothing about anyone else."""
        ip = visitor_ip(request)
        if not whoami_limit.allow(ip):
            return JSONResponse({"error": "rate_limited"}, status_code=429)
        return JSONResponse({
            "client_ip": ip,
            "per_visitor_limit_applies": ip_bucket(ip) is not None,
            "socket_ip": request.client.host if request.client else None,
            "x_forwarded_for": request.headers.get("x-forwarded-for"),
            "trusted_proxy_hops": settings.trusted_proxy_hops,
        })

    # ------------------------------------------------------------------ fault injection (demo)

    @app.post("/api/fault")
    async def fault(body: FaultRequest, request: Request) -> JSONResponse:
        """Make an LLM tier fail on purpose. Disabled unless FAULT_ADMIN_TOKEN is set. Affects all calls."""
        if not settings.fault_admin_token:
            return JSONResponse({"error": "disabled"}, status_code=404)
        ip = visitor_ip(request)
        if not admin_limit.allow(ip):
            return JSONResponse({"error": "rate_limited"}, status_code=429)
        given = request.headers.get("X-Admin-Token", "")
        if not hmac.compare_digest(given.encode(), settings.fault_admin_token.encode()):
            return JSONResponse({"error": "forbidden"}, status_code=403)
        if not body.mode:
            injector.clear()
            chain.reset_breakers()  # so the next take starts from a healthy chain
        else:
            tiers = [t.name for t in chain.tiers if t.breaker]  # never the deterministic last resort
            if body.tier not in tiers or body.mode not in FAULT_MODES:
                return JSONResponse({"error": "invalid", "tiers": tiers, "modes": list(FAULT_MODES)}, status_code=422)
            injector.set(body.tier, body.mode, ttl_s=settings.fault_ttl_s)
        bus.publish("fault", tier=body.tier, mode=body.mode, ttl_s=settings.fault_ttl_s)
        return JSONResponse({"faults": injector.active()})

    # ------------------------------------------------------------------ Twilio webhook

    @app.post("/twiml")
    async def twiml(request: Request) -> Response:
        form = dict((await request.form()).items())
        if settings.validate_twilio_signature:
            url = settings.public_base_url.rstrip("/") + "/twiml"
            sig = request.headers.get("X-Twilio-Signature", "")
            if not settings.twilio_auth_token or not RequestValidator(settings.twilio_auth_token).validate(url, form, sig):
                return Response("invalid signature", status_code=403)
        from_number = form.get("From")
        reason = await limiter.check_pstn(from_number if isinstance(from_number, str) else None)
        if reason:
            bus.publish("call_rejected", reason=reason, from_masked=mask_number(form.get("From")))
            msg = {
                "simulator_mode": "This demo line is paused. Please use the web simulator. Goodbye.",
                "busy": "The demo line is busy. Please try again shortly. Goodbye.",
                "daily_cap": "The demo line has reached its daily limit. Please use the web simulator. Goodbye.",
                "number_cap": "This number has reached its daily limit on the demo line. "
                              "Please try again tomorrow or use the web simulator. Goodbye.",
            }[reason]
            return Response(reject_twiml(msg), media_type="application/xml")
        limiter.record_pstn(from_number if isinstance(from_number, str) else None)
        call_sid = form.get("CallSid", "")
        tok = sign_ws_token(settings.ws_signing_secret, call_sid)
        return Response(conversation_relay_twiml(settings, GREETING_TEXT, tok), media_type="application/xml")

    # ------------------------------------------------------------------ WebSockets

    async def _serve(ws: WebSocket, session: RelaySession) -> None:
        async def send(msg: dict) -> None:
            await ws.send_text(json.dumps(msg))

        async def receive() -> dict:
            try:
                return json.loads(await ws.receive_text())
            except WebSocketDisconnect as exc:
                raise Disconnected from exc
            except json.JSONDecodeError:
                return {"type": "invalid"}

        session.send = send
        try:
            await session.run(receive)
        except AuthError:
            await ws.close(code=1008)
            return
        with_close = ws.application_state.name == "CONNECTED"
        if with_close:
            try:
                await ws.close()
            except (RuntimeError, WebSocketDisconnect):  # the caller already hung up
                pass

    @app.websocket("/ws/voice")
    async def ws_voice(ws: WebSocket) -> None:
        await ws.accept()
        if not limiter.try_acquire():
            await ws.close(code=1013)
            return

        def verify(msg: dict) -> bool:
            if not settings.validate_twilio_signature:
                return True
            tok = (msg.get("customParameters") or {}).get("wsToken", "")
            return verify_ws_token(settings.ws_signing_secret, msg.get("callSid", ""), tok)

        session = RelaySession(
            send=None, settings=settings, db=db, chain=chain, bus=bus, channel="pstn", verify_setup=verify,  # type: ignore[arg-type]
        )
        try:
            await _serve(ws, session)
        finally:
            limiter.release()

    @app.websocket("/ws/sim")
    async def ws_sim(ws: WebSocket) -> None:
        """Console simulator: same protocol as Twilio, no telephony cost."""
        await ws.accept()
        bucket = ip_bucket(visitor_ip(ws))
        reason = await limiter.check_sim()
        if reason is None and limiter.sim_visitor_blocked(bucket):
            reason = "ip_cap"
        if reason is None and not limiter.try_acquire():
            reason = "busy"
        if reason is None:
            limiter.sim_visitor_record(bucket)
        else:
            bus.publish("call_rejected", reason=reason, from_masked="web-sim")
            await ws.send_text(json.dumps({"type": "limit", "reason": reason, "message": SIM_LIMIT_MESSAGES[reason]}))
            await ws.close(code=1013)
            return
        session = RelaySession(
            send=None, settings=settings, db=db, chain=chain, bus=bus, channel="web-sim",  # type: ignore[arg-type]
            send_greeting=True,
        )
        try:
            await _serve(ws, session)
        finally:
            limiter.release()

    return app


app = create_app()
