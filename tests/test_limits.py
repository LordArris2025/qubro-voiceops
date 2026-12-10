# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Hasrizal Husin
"""Per-visitor and per-number limits, and how the visitor's address is read behind a proxy."""
import json

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.db import Database
from app.guards import CallLimiter, DailyCounter, client_ip, ip_bucket
from app.main import create_app
from tests.conftest import make_settings

# Real public addresses (documentation ranges are not "global" and would be ignored on purpose).
A, B, C = "8.8.8.8", "1.1.1.1", "9.9.9.9"


def client(**kw):
    s = make_settings(llm_chain="deterministic", public_base_url="https://voice.example.com", **kw)
    return TestClient(create_app(s), client=kw.pop("_client", ("testclient", 50000)))


def sim_open(c, xff=None):
    """Open a simulator socket; return the first message after setup (greeting token or limit notice)."""
    headers = {"x-forwarded-for": xff} if xff else {}
    with c.websocket_connect("/ws/sim", headers=headers) as ws:
        ws.send_text(json.dumps({"type": "setup", "callSid": "S", "from": "+15555550100"}))
        return ws.receive_json()


# ---------------------------------------------------------------- reading the address


def test_client_ip_without_proxy_uses_the_socket_address():
    assert client_ip("203.0.113.9", "6.6.6.6", hops=0) == "203.0.113.9"
    assert client_ip(None, None, hops=0) == "unknown"


def test_client_ip_takes_the_entry_the_trusted_proxy_added_not_the_one_the_visitor_sent():
    assert client_ip("10.0.0.1", f"6.6.6.6, {A}", hops=1) == A  # a faked leftmost entry is ignored
    assert client_ip("10.0.0.1", f"6.6.6.6, {A}, 10.1.1.1", hops=2) == A
    assert client_ip("10.0.0.1", A, hops=1) == A


def test_client_ip_falls_back_to_the_socket_when_the_header_is_too_short_or_missing():
    assert client_ip("10.0.0.1", None, hops=1) == "10.0.0.1"
    assert client_ip("10.0.0.1", "", hops=1) == "10.0.0.1"
    assert client_ip("10.0.0.1", A, hops=2) == "10.0.0.1"


def test_ip_bucket_ignores_addresses_that_cannot_tell_visitors_apart():
    assert ip_bucket(A) == A
    for hidden in ("127.0.0.1", "10.2.3.4", "192.168.1.5", "100.64.0.1", "testclient", "unknown", "::1"):
        assert ip_bucket(hidden) is None, hidden


def test_ip_bucket_counts_ipv6_per_64():
    assert ip_bucket("2606:4700:4700::1111") == ip_bucket("2606:4700:4700::2222")
    assert ip_bucket("2606:4700:4700::1111") != ip_bucket("2606:4700:4701::1111")


def test_daily_counter_starts_again_on_a_new_utc_day_and_stops_tracking_when_full():
    c = DailyCounter()
    c.add("a")
    c.add("a")
    assert c.count("a") == 2 and c.count("b") == 0
    c._day = "1999-01-01"  # pretend the counts are from an earlier day
    assert c.count("a") == 0
    c.MAX_KEYS = 1
    c.add("x")
    c.add("y")  # full: not tracked
    assert c.count("x") == 1 and c.count("y") == 0


# ---------------------------------------------------------------- phone: per caller number


async def test_phone_per_number_limit_counts_only_that_number():
    db = Database(":memory:")
    await db.connect()
    lim = CallLimiter(make_settings(phone_per_number_daily_cap=2), db)
    me, other = "+60123456789", "+60111111111"
    assert await lim.check_pstn(me) is None
    lim.record_pstn(me)
    lim.record_pstn(me)
    assert await lim.check_pstn(me) == "number_cap"
    assert await lim.check_pstn(other) is None
    await db.close()


async def test_phone_per_number_limit_skips_hidden_numbers_and_can_be_switched_off():
    db = Database(":memory:")
    await db.connect()
    lim = CallLimiter(make_settings(phone_per_number_daily_cap=1), db)
    for hidden in ("anonymous", "+266696687abc", "", None):
        lim.record_pstn(hidden)
        assert await lim.check_pstn(hidden) is None  # callers cannot be told apart: only the all-callers cap applies
    off = CallLimiter(make_settings(phone_per_number_daily_cap=0), db)
    for _ in range(5):
        off.record_pstn("+60123456789")
    assert await off.check_pstn("+60123456789") is None
    await db.close()


def test_twiml_turns_away_a_number_over_its_limit_with_a_polite_message():
    with client(phone_per_number_daily_cap=2, validate_twilio_signature=False) as c:
        form = {"CallSid": "CA1", "From": "+60123456789"}
        for _ in range(2):
            assert "ConversationRelay" in c.post("/twiml", data=form).text
        r = c.post("/twiml", data=form)
        assert "<Hangup/>" in r.text and "ConversationRelay" not in r.text and "this number" in r.text.lower()
        assert "ConversationRelay" in c.post("/twiml", data={"CallSid": "CA2", "From": "+60111111111"}).text
        for _ in range(4):  # a hidden number is never limited per number
            assert "ConversationRelay" in c.post("/twiml", data={"CallSid": "CA3", "From": "anonymous"}).text


# ---------------------------------------------------------------- simulator: per visitor


def test_sim_per_visitor_limit_gives_each_visitor_their_own_allowance():
    with client(sim_per_ip_daily_cap=2, trusted_proxy_hops=1) as c:
        assert "demo line" in sim_open(c, A)["token"]
        assert "demo line" in sim_open(c, A)["token"]
        blocked = sim_open(c, A)
        assert blocked["type"] == "limit" and blocked["reason"] == "ip_cap"
        assert "demo line" in sim_open(c, B)["token"]  # another visitor is not affected


def test_sim_per_visitor_limit_cannot_be_dodged_by_faking_the_start_of_the_header():
    with client(sim_per_ip_daily_cap=2, trusted_proxy_hops=1) as c:
        assert "demo line" in sim_open(c, f"5.5.5.5, {A}")["token"]
        assert "demo line" in sim_open(c, f"6.6.6.6, {A}")["token"]
        assert sim_open(c, f"7.7.7.7, {A}")["reason"] == "ip_cap"


def test_sim_per_visitor_limit_is_not_enforced_when_visitors_look_the_same():
    # Behind a proxy that is not configured, every visitor looks like one private address: only the global cap applies.
    with client(sim_per_ip_daily_cap=1) as c:
        for _ in range(3):
            assert "demo line" in sim_open(c)["token"]


def test_sim_per_visitor_limit_uses_the_socket_address_when_there_is_no_proxy():
    s = make_settings(llm_chain="deterministic", public_base_url="https://voice.example.com", sim_per_ip_daily_cap=1)
    with TestClient(create_app(s), client=(A, 50000)) as c:
        assert "demo line" in sim_open(c)["token"]
        assert sim_open(c)["reason"] == "ip_cap"


def test_sim_per_visitor_limit_zero_means_no_per_visitor_limit():
    with client(sim_per_ip_daily_cap=0, trusted_proxy_hops=1) as c:
        for _ in range(4):
            assert "demo line" in sim_open(c, A)["token"]


def test_sim_all_visitors_cap_still_applies_on_top():
    with client(sim_daily_cap=2, sim_per_ip_daily_cap=5, trusted_proxy_hops=1) as c:
        sim_open(c, A)
        sim_open(c, B)
        msg = sim_open(c, C)
        assert msg["reason"] == "daily_cap" and "all visitors" in msg["message"]


def test_a_blocked_visitor_cannot_hold_a_slot_or_use_the_model():
    with client(sim_per_ip_daily_cap=1, trusted_proxy_hops=1, max_concurrent_calls=1) as c:
        sim_open(c, A)
        with c.websocket_connect("/ws/sim", headers={"x-forwarded-for": A}) as ws:
            assert ws.receive_json()["reason"] == "ip_cap"
            with pytest.raises(WebSocketDisconnect):
                ws.receive_text()
        assert c.get("/health").json()["active_calls"] == 0


# ---------------------------------------------------------------- whoami


def test_whoami_shows_only_the_callers_own_address_and_how_it_was_read():
    with client(trusted_proxy_hops=1) as c:
        j = c.get("/api/whoami", headers={"x-forwarded-for": f"6.6.6.6, {A}"}).json()
        assert j["client_ip"] == A and j["per_visitor_limit_applies"] is True
        assert j["x_forwarded_for"] == f"6.6.6.6, {A}" and j["trusted_proxy_hops"] == 1
    with client() as c:
        j = c.get("/api/whoami").json()
        assert j["client_ip"] == "testclient" and j["per_visitor_limit_applies"] is False
