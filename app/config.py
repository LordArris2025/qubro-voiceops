# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Hasrizal Husin
"""Settings loaded from environment variables / .env. No secrets live in code."""
from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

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

    # LLM chain
    llm_chain: str = "meta,local,deterministic"
    local_base_url: str = "http://localhost:8080/v1"
    local_model: str = "nemotron-local"
    local_api_key: str = "not-needed"
    local_reasoning_effort: str = ""  # "none" turns thinking off on Ollama
    meta_api_key: str = ""
    meta_base_url: str = "https://api.meta.ai/v1"
    meta_model: str = "muse-spark-1.3"  # not "-contributor": that mode lets Meta train on the data
    meta_reasoning_effort: str = "minimal"  # "none" is rejected by Muse Spark
    meta_max_tokens: int = 1024  # reasoning tokens count against this limit
    gemini_api_key: str = ""
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai/"
    gemini_model: str = "gemini-3.8-flash"
    gemini_reasoning_effort: str = "low"  # 3.8 Flash accepts low, medium, high
    gemini_max_tokens: int = 1024  # thinking tokens count against this limit
    llm_first_token_timeout_s: float = 2.5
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
    history_max_messages: int = 8
    filler_after_s: float = 0.3

    # Limits and guards
    max_call_seconds: float = 240.0
    max_concurrent_calls: int = 2
    daily_call_cap: int = 40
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
