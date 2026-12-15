# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Hasrizal Husin
"""Settings from environment variables, a private key file or .env. No secrets live in code."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict

DEFAULT_KEY_FILE = Path(__file__).resolve().parent.parent / "owner" / "key.json"


class KeyFileSource(PydanticBaseSettingsSource):
    """Reads owner/key.json (git-ignored). KEY_FILE overrides the path; an empty KEY_FILE turns it off."""

    def get_field_value(self, field, field_name):  # pragma: no cover - __call__ reads the whole file
        return None, field_name, False

    def __call__(self) -> dict:
        raw = os.environ.get("KEY_FILE", str(DEFAULT_KEY_FILE))
        if not raw or not Path(raw).is_file():
            return {}
        try:
            data = json.loads(Path(raw).read_text(encoding="utf-8-sig"))
        except ValueError:
            raise ValueError(f"{raw} is not valid JSON (check the quotes and commas)") from None
        if not isinstance(data, dict):
            raise ValueError(f'{raw} must look like {{"META_API_KEY": "..."}}')
        fields = self.settings_cls.model_fields
        return {k.lower(): v for k, v in data.items() if k.lower() in fields and v != ""}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False, env_ignore_empty=True)

    @classmethod
    def settings_customise_sources(cls, settings_cls, init_settings, env_settings, dotenv_settings, file_secret_settings):
        # Highest priority first.
        return init_settings, env_settings, KeyFileSource(settings_cls), dotenv_settings, file_secret_settings

    # Public URL
    public_base_url: str = "http://localhost:8000"

    # Twilio
    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_api_key_sid: str = ""
    twilio_api_key_secret: str = ""
    twilio_twiml_app_sid: str = ""
    twilio_phone_number: str = ""
    validate_twilio_signature: bool = True
    ws_signing_secret: str = ""

    # Conversation Relay voice settings
    cr_language: str = "en-US"
    cr_transcription_provider: str = "Deepgram"
    cr_tts_provider: str = "ElevenLabs"
    cr_voice: str = ""
    # Speech recognition tuning (v13). Empty string = do not send the attribute (Twilio default).
    cr_speech_model: str = "nova-3-general"  # Deepgram model (v16 default, as on the live service); "" = not sent, provider default
    cr_echo_prompt_filtering: bool = False  # drop caller words that match the agent's own speech
    cr_interrupt_sensitivity: str = ""  # high | medium | low
    cr_ignore_backchannel: bool = False  # "yeah", "uh-huh" do not interrupt the agent
    cr_speech_timeout: str = ""  # "auto" or 600..5000 (ms)

    # LLM chain
    llm_chain: str = "meta,local,deterministic"
    local_base_url: str = "http://localhost:8080/v1"
    local_model: str = "nemotron-local"
    local_api_key: str = "not-needed"
    local_reasoning_effort: str = ""  # "none" turns thinking off on Ollama
    meta_api_key: str = ""
    meta_base_url: str = "https://api.meta.ai/v1"
    meta_model: str = "muse-spark-1.2"  # not "-contributor": that mode lets Meta train on the data
    meta_reasoning_effort: str = "minimal"  # "none" is rejected by Muse Spark
    meta_max_tokens: int = 1024  # reasoning tokens count against this limit
    gemini_api_key: str = ""
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai/"
    gemini_model: str = "gemini-3.8-flash"
    gemini_reasoning_effort: str = "low"  # 3.8 Flash accepts low, medium, high
    gemini_max_tokens: int = 1024  # thinking tokens count against this limit
    llm_first_token_timeout_s: float = 3.5  # v5 benchmark: p95 3.9 s, half over 2.5 s; v8 phone call waited the full 5 s once
    llm_request_timeout_s: float = 20.0
    breaker_failures: int = Field(3, ge=1)
    breaker_cooldown_s: float = 60.0
    llm_max_tokens: int = 80
    llm_temperature: float = 0.2
    fault_inject: str = ""
    fault_admin_token: str = ""  # empty = the console fault-injection endpoint is disabled
    fault_ttl_s: float = 120.0
    bridge_phrase: str = "Sorry, let me try that again."

    # Dialogue
    rules_first: bool = True  # answer clear reports from keyword rules, use a model only when unclear
    history_max_messages: int = 8
    filler_after_s: float = 0.3
    wait_notice_s: float = 1.5  # v20: say a short filler once if the model has produced nothing by then; 0 = off
    wait_notice_text: str = "One moment."

    # Limits and guards
    max_call_seconds: float = 180.0
    max_concurrent_calls: int = 2
    daily_call_cap: int = 10  # phone calls per UTC day, everyone together
    phone_per_number_daily_cap: int = 3  # phone calls per caller number per UTC day; 0 = no per-number limit
    sim_daily_cap: int = 100  # web simulator calls per UTC day, everyone together (they cost model tokens); 0 turns the simulator off
    sim_per_ip_daily_cap: int = 5  # simulator calls per visitor per UTC day; 0 = no per-visitor limit
    # How many proxies sit in front of the app (Render: check /api/whoami). 0 = use the socket address.
    # Wrong values make visitors share one bucket or let them fake their address, so verify before raising it.
    trusted_proxy_hops: int = 0
    end_delay_per_char_s: float = 0.06
    end_delay_max_s: float = 6.0
    simulator_only: bool = False
    credit_min_balance_usd: float = 0.0

    # Optional features
    sms_enabled: bool = False
    outbound_enabled: bool = False
    outbound_allowed_countries: str = ""
    outbound_max_per_day: int = 5

    # Storage
    db_path: str = "data/voiceops.db"

    @property
    def chain_tiers(self) -> list[str]:
        tiers = [t.strip().lower() for t in self.llm_chain.split(",") if t.strip()]
        if "deterministic" in tiers:
            tiers = [t for t in tiers if t != "deterministic"]
        return tiers + ["deterministic"]  # deterministic is always the last resort

    @property
    def ws_base_url(self) -> str:
        base = self.public_base_url.rstrip("/")
        if base.startswith("https://"):
            return "wss://" + base[len("https://"):]
        if base.startswith("http://"):
            return "ws://" + base[len("http://"):]
        return base

    @property
    def fault_rules(self) -> dict[str, str]:
        rules: dict[str, str] = {}
        for part in self.fault_inject.split(","):
            part = part.strip()
            if ":" in part:
                tier, mode = part.split(":", 1)
                rules[tier.strip().lower()] = mode.strip()
        return rules
