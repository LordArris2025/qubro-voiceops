# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Hasrizal Husin
"""HTTP and WebSocket wiring through the real FastAPI app (deterministic tier only, no network)."""
import json

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from twilio.request_validator import RequestValidator

from app.main import create_app
from app.security import sign_ws_token
from tests.conftest import make_settings


def client(**kw):
    s = make_settings(llm_chain="deterministic", public_base_url="https://voice.example.com", **kw)
    return TestClient(create_app(s))


def test_health_and_console():
    with client() as c:
        h = c.get("/health").json()
        assert h["status"] == "ok" and h["chain"] == {"deterministic": "always-on"}
        page = c.get("/").text
        assert "Qubro VoiceOps" in page
        assert "<svg" in page and 'rel="icon"' in page  # logo and favicon are inline: no outside requests


def test_twiml_rejects_bad_signature():
    with client(validate_twilio_signature=True, twilio_auth_token="tok") as c:
        assert c.post("/twiml", data={"CallSid": "CA1"}).status_code == 403
        assert c.post("/twiml", data={"CallSid": "CA1"}, headers={"X-Twilio-Signature": "bad"}).status_code == 403


def test_twiml_accepts_valid_signature_and_signs_ws_token():
    form = {"CallSid": "CA1", "From": "+60123456789"}
    sig = RequestValidator("tok").compute_signature("https://voice.example.com/twiml", form)
    with client(validate_twilio_signature=True, twilio_auth_token="tok") as c:
        r = c.post("/twiml", data=form, headers={"X-Twilio-Signature": sig})
        assert r.status_code == 200 and "ConversationRelay" in r.text and "wsToken" in r.text


def test_twiml_rejects_when_simulator_only():
    with client(validate_twilio_signature=False, simulator_only=True) as c:
        r = c.post("/twiml", data={"CallSid": "CA1"})
        assert "<Hangup/>" in r.text and "ConversationRelay" not in r.text


def test_token_unavailable_without_credentials():
    with client() as c:
        assert c.get("/api/token").status_code == 503


def test_sim_websocket_end_to_end():
    with client() as c, c.websocket_connect("/ws/sim") as ws:
        ws.send_text(json.dumps({"type": "setup", "callSid": "SIM1", "from": "+15555550100"}))
        assert "demo line" in ws.receive_json()["token"]
        ws.send_text(json.dumps({"type": "prompt", "voicePrompt": "cooling fault in data hall 1, P2", "last": True}))
        assert "Is that correct" in ws.receive_json()["token"]
        ws.send_text(json.dumps({"type": "prompt", "voicePrompt": "yes", "last": True}))
        assert "reference code" in ws.receive_json()["token"]
        assert c.get("/api/tickets").json()[0]["zone"] == "data_hall_1"


def test_voice_websocket_requires_signed_token():
    with client(validate_twilio_signature=True, twilio_auth_token="tok", ws_signing_secret="s3") as c:
        with c.websocket_connect("/ws/voice") as ws:
            ws.send_text(json.dumps({"type": "setup", "callSid": "CA1", "customParameters": {"wsToken": "1.bad"}}))
            with pytest.raises(WebSocketDisconnect):
                ws.receive_text()
        good = sign_ws_token("s3", "CA1")
        with c.websocket_connect("/ws/voice") as ws:
            ws.send_text(json.dumps({"type": "setup", "callSid": "CA1", "customParameters": {"wsToken": good}}))
            ws.send_text(json.dumps({"type": "prompt", "voicePrompt": "server down in block A, P4", "last": True}))
            assert "Is that correct" in ws.receive_json()["token"]


def test_concurrency_cap():
    with client(max_concurrent_calls=1) as c:
        with c.websocket_connect("/ws/sim") as a:
            a.send_text(json.dumps({"type": "setup", "callSid": "S1"}))
            a.receive_json()
            with c.websocket_connect("/ws/sim") as b:
                msg = b.receive_json()  # the console is told why, then the socket closes
                assert msg["type"] == "limit" and msg["reason"] == "busy"
                with pytest.raises(WebSocketDisconnect):
                    b.receive_text()


def test_sim_daily_cap_blocks_after_the_limit_and_tells_the_console():
    with client(sim_daily_cap=1) as c:
        with c.websocket_connect("/ws/sim") as a:
            a.send_text(json.dumps({"type": "setup", "callSid": "S1"}))
            a.receive_json()
        with c.websocket_connect("/ws/sim") as b:
            msg = b.receive_json()
            assert msg["type"] == "limit" and msg["reason"] == "daily_cap" and "00:00 UTC" in msg["message"]
            with pytest.raises(WebSocketDisconnect):
                b.receive_text()


def test_sim_daily_cap_zero_turns_the_simulator_off():
    with client(sim_daily_cap=0) as c, c.websocket_connect("/ws/sim") as ws:
        assert ws.receive_json()["reason"] == "daily_cap"


def test_sim_calls_do_not_use_up_the_phone_cap():
    with client(daily_call_cap=1, sim_daily_cap=5) as c:
        with c.websocket_connect("/ws/sim") as a:
            a.send_text(json.dumps({"type": "setup", "callSid": "S1"}))
            a.receive_json()
        assert "ConversationRelay" in c.post("/twiml", data={"CallSid": "CA1"}).text


def test_health_answers_head_for_uptime_monitors():
    with client() as c:
        assert c.head("/health").status_code == 200


def test_fault_endpoint_disabled_by_default():
    with client() as c:
        assert c.post("/api/fault", json={"tier": "local", "mode": "500"}).status_code == 404
        assert c.get("/health").json()["fault_api"] is False


def test_fault_endpoint_is_protected_and_triggers_failover():
    s = make_settings(llm_chain="local", local_base_url="http://127.0.0.1:9/v1", fault_admin_token="adm-test")
    auth = {"X-Admin-Token": "adm-test"}
    with TestClient(create_app(s)) as c:
        body = {"tier": "local", "mode": "500"}
        assert c.post("/api/fault", json=body).status_code == 403
        assert c.post("/api/fault", json=body, headers={"X-Admin-Token": "wrong"}).status_code == 403
        assert c.post("/api/fault", json={"tier": "deterministic", "mode": "500"}, headers=auth).status_code == 422
        assert c.post("/api/fault", json={"tier": "local", "mode": "slow:999"}, headers=auth).status_code == 422
        assert c.post("/api/fault", json=body, headers=auth).json() == {"faults": {"local": "500"}}
        with c.websocket_connect("/ws/sim") as ws:
            ws.send_text(json.dumps({"type": "setup", "callSid": "SIM1"}))
            ws.receive_json()
            for _ in range(2):  # two failures open the breaker (test threshold)
                ws.send_text(json.dumps({"type": "prompt", "voicePrompt": "server down", "last": True}))
                assert "Which site" in ws.receive_json()["token"]
        assert c.get("/health").json()["chain"]["local"] == "open"
        assert c.post("/api/fault", json={}, headers=auth).json() == {"faults": {}}
        assert c.get("/health").json()["chain"]["local"] == "closed"
