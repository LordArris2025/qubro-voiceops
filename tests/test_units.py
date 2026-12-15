# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Hasrizal Husin
import pytest

from app import nlu
from app.config import Settings
from app.db import Database
from app.llm_base import MalformedToolCall
from app.llm_chain import CircuitBreaker, FaultInjector, make_openai_provider
from app.security import mask_number, sign_ws_token, verify_ws_token
from app.tools import CreateTicketArgs, SendSmsArgs, seed_sop, validate_tool_call
from app.twiml import conversation_relay_twiml, reject_twiml
from tests.conftest import make_settings


def test_nlu_normalisation():
    assert nlu.normalize_incident_type("There was a power cut") == "power_ups"
    assert nlu.normalize_incident_type("a camera is dead") == "cctv_offline"
    assert nlu.normalize_zone("data hall two") == "data_hall_2"
    assert nlu.normalize_zone("Block B") == "block_b"
    assert nlu.normalize_zone("data_hall_1") == "data_hall_1"
    assert nlu.normalize_zone("block zulu") is None
    assert nlu.normalize_severity("priority one") == "p1"
    assert nlu.normalize_severity("P 3") == "p3"
    assert nlu.normalize_severity("high") == "p2"
    assert nlu.extract_slots("card reader dead at block C, priority four") == {
        "incident_type": "access_control", "zone": "block_c", "severity": "p4"}


@pytest.mark.parametrize("text,expected", [
    # words that are common in IT talk and must not fill a slot by accident
    ("I am in the server room", {}),
    ("the temperature is high", {"incident_type": "cooling"}),
    ("the UPS battery is low", {"incident_type": "power_ups"}),
    ("I need to block a port", {}),
    ("this is not critical", {}),
    # corrections
    ("not block A, block C", {"zone": "block_c"}),
    ("P2, not P1", {"severity": "p2"}),
    ("not the network, the server is down", {"incident_type": "server_down"}),
])
def test_nlu_traps(text, expected):
    assert nlu.extract_slots(text) == expected


@pytest.mark.parametrize("text,expected", [
    ("operator", True), ("I want a human please", True), ("transfer me to a real person", True),
    ("the operator workstation is down", False), ("it was human error", False),
])
def test_operator_request(text, expected):
    assert nlu.wants_operator(text) is expected


@pytest.mark.parametrize("text,expected", [
    ("yes", "yes"), ("yeah that's right", "yes"), ("no", "no"), ("yes but make it block C", "no"),
    ("hmm let me think about it for a while", "other"), ("", "other"),
])
def test_confirmation_gate(text, expected):
    assert nlu.classify_confirmation(text) == expected


def test_tool_validation_blocks_unexposed_tools_and_bad_args():
    with pytest.raises(MalformedToolCall):
        validate_tool_call("create_dispatch_ticket", {})
    with pytest.raises(MalformedToolCall):
        validate_tool_call("record_details", {"zone": 5})
    with pytest.raises(MalformedToolCall):
        validate_tool_call("record_details", {"unexpected": "x"})
    ok = validate_tool_call("record_details", {"zone": "block_b", "summary": "x" * 500})
    assert len(ok.summary) == 200


def test_ticket_and_sms_schemas():
    with pytest.raises(Exception):
        CreateTicketArgs(incident_type="cooling", zone="block_z", severity="p4", summary="x")
    with pytest.raises(Exception):
        SendSmsArgs(ticket_ref="QV-12", to_number="0123456789")
    SendSmsArgs(ticket_ref="QV-1234", to_number="+60123456789")


async def test_ticket_idempotency():
    db = Database(":memory:")
    await db.connect()
    call = await db.create_call("CA1", "pstn", "")
    a, created_a = await db.create_ticket(call, "call-1", "cooling", "block_a", "p4", "s")
    b, created_b = await db.create_ticket(call, "call-1", "cooling", "block_a", "p4", "s")
    assert created_a and not created_b and a["ref_code"] == b["ref_code"]
    assert await db.count_tickets() == 1
    await db.close()


async def test_seed_sop_is_synthetic_and_complete():
    db = Database(":memory:")
    await db.connect()
    await seed_sop(db)
    assert await db.sop_count() == len(nlu.INCIDENT_TYPES) * len(nlu.ZONES)
    row = await db.get_sop("network_outage", "data_hall_2")
    assert row["steps"] and row["oncall_role"] == "network engineer"
    await db.close()


def test_ws_token():
    t = sign_ws_token("secret", "CA1", now=1000)
    assert verify_ws_token("secret", "CA1", t, now=1050)
    assert not verify_ws_token("secret", "CA2", t, now=1050)
    assert not verify_ws_token("other", "CA1", t, now=1050)
    assert not verify_ws_token("secret", "CA1", t, now=1000 + 10_000)
    assert not verify_ws_token("secret", "CA1", "garbage", now=1000)
    assert not verify_ws_token("", "CA1", t, now=1000)


def test_mask_number():
    assert mask_number("+60123456789") == "+60*******89"
    assert mask_number(None) == ""


def test_circuit_breaker_cooldown():
    now = [0.0]
    b = CircuitBreaker(2, 60, clock=lambda: now[0])
    b.record_failure(); assert not b.is_open()
    b.record_failure(); assert b.is_open()
    now[0] = 61; assert not b.is_open()
    b.record_failure(); assert b.is_open()  # a failed probe re-opens immediately
    now[0] = 200; b.record_success(); assert not b.is_open() and b.consecutive == 0


def test_twiml_is_escaped_and_uses_wss():
    s = make_settings(public_base_url="https://voice.example.com", cr_voice='a"b')
    xml = conversation_relay_twiml(s, 'Hi & "bye" <b>', "123.abc")
    assert 'url="wss://voice.example.com/ws/voice"' in xml
    assert "&amp;" in xml and "<b>" not in xml
    assert 'name="wsToken"' in xml and 'dtmfDetection="true"' in xml
    assert "<Say>" in reject_twiml("a & b") and "a &amp; b" in reject_twiml("a & b")


def test_twiml_speech_settings_are_optional():
    base = make_settings(public_base_url="https://voice.example.com")
    xml = conversation_relay_twiml(base, "Hi", "1.a")
    assert 'speechModel="nova-3-general"' in xml  # v16 default (v13 to v15: flux)
    for name in ("echoPromptFiltering", "interruptSensitivity", "ignoreBackchannel", "speechTimeout"):
        assert name not in xml  # not sent unless set
    off = conversation_relay_twiml(make_settings(public_base_url="https://voice.example.com", cr_speech_model=""), "Hi", "1.a")
    assert "speechModel" not in off
    on = conversation_relay_twiml(
        make_settings(
            public_base_url="https://voice.example.com", cr_echo_prompt_filtering=True,
            cr_interrupt_sensitivity="low", cr_ignore_backchannel=True, cr_speech_timeout="1500",
        ),
        "Hi", "1.a",
    )
    assert 'echoPromptFiltering="true"' in on and 'interruptSensitivity="low"' in on
    assert 'ignoreBackchannel="true"' in on and 'speechTimeout="1500"' in on


def test_fault_rules_parsing():
    s = make_settings(fault_inject="local:timeout, gemini:slow:2")
    assert s.fault_rules == {"local": "timeout", "gemini": "slow:2"}
    assert make_settings(llm_chain="gemini,local").chain_tiers == ["gemini", "local", "deterministic"]


def test_default_chain_has_meta_first():
    assert make_settings().chain_tiers == ["meta", "local", "deterministic"]


def test_meta_parameters():
    p = make_openai_provider("meta", make_settings(meta_api_key="test-key"))
    assert p.model == "muse-spark-1.2" and p.temperature is None
    assert p.token_param == "max_completion_tokens" and p.max_tokens == 1024
    assert p.extra_body == {"reasoning_effort": "minimal"}


def test_gemini_parameters():
    p = make_openai_provider("gemini", make_settings(gemini_api_key="test-key"))
    assert p.temperature is None and p.max_tokens == 1024
    assert p.extra_body == {"reasoning_effort": "low"}


def test_injected_fault_expires():
    now = [0.0]
    inj = FaultInjector({"local": "500"}, clock=lambda: now[0])
    inj.set("gemini", "timeout", ttl_s=10)
    assert inj.active() == {"local": "500", "gemini": "timeout"}
    now[0] = 11
    assert inj.active() == {"local": "500"}


def test_local_reasoning_effort_is_optional():
    assert make_openai_provider("local", make_settings()).extra_body is None
    p = make_openai_provider("local", make_settings(local_reasoning_effort="none"))
    assert p.extra_body == {"reasoning_effort": "none"}


def test_key_file_is_read_and_env_wins(tmp_path, monkeypatch):
    key_file = tmp_path / "key.json"
    key_file.write_text('{"META_API_KEY": "from-file"}')
    dotenv = tmp_path / ".env"
    dotenv.write_text("META_API_KEY=\n")
    monkeypatch.setenv("KEY_FILE", str(key_file))
    assert Settings(_env_file=str(dotenv)).meta_api_key == "from-file"
    monkeypatch.setenv("META_API_KEY", "")
    assert Settings(_env_file=None).meta_api_key == "from-file"
    monkeypatch.setenv("META_API_KEY", "from-env")
    assert Settings(_env_file=None).meta_api_key == "from-env"


def test_broken_key_file_does_not_echo_its_content(tmp_path, monkeypatch):
    key_file = tmp_path / "key.json"
    key_file.write_text('{"META_API_KEY": secret-value}')
    monkeypatch.setenv("KEY_FILE", str(key_file))
    with pytest.raises(ValueError) as err:
        Settings(_env_file=None)
    assert "not valid JSON" in str(err.value) and "secret-value" not in str(err.value)


@pytest.mark.parametrize("text,known,expected", [
    ("the network is down at data hall two priority one", {}, True),
    ("we have a UPS alarm in block B", {}, True),
    ("it's Block B", {}, True),
    ("hello, can you hear me", {}, False),
    ("I think it is block A or maybe block C", {}, False),
    ("the whole thing went kaput over at block C this morning", {}, False),
    ("the server is down somewhere near the loading building on site", {}, False),
])
def test_rules_are_enough(text, known, expected):
    assert nlu.rules_are_enough(text, nlu.extract_slots(text), known) is expected
