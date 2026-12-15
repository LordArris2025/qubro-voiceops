# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Hasrizal Husin
"""Provider-agnostic LLM event types and errors.

Every provider yields: Started, then Token / ToolCall events, then Done.
The chain router adds control events (ProviderSelected, Failover, TierSkipped).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Protocol


class ProviderError(Exception):
    """A provider failed in a way that should trigger failover."""

    def __init__(self, message: str, status: int | None = None, kind: str = "error"):
        super().__init__(message)
        self.status = status
        self.kind = kind


class MalformedToolCall(ProviderError):
    def __init__(self, message: str):
        super().__init__(message, kind="malformed")


class AllProvidersFailed(Exception):
    pass


@dataclass(frozen=True)
class Started:
    """First chunk of any kind arrived from the provider."""


@dataclass(frozen=True)
class Token:
    text: str


@dataclass(frozen=True)
class ToolCall:
    name: str
    args: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Done:
    pass


@dataclass(frozen=True)
class ProviderSelected:
    name: str
    ttft_ms: float


@dataclass(frozen=True)
class Failover:
    tier: str
    reason: str
    kind: str
    # v15 diagnostics: milliseconds from the start of the tier's attempt until the failure was detected,
    # and milliseconds spent closing the abandoned stream afterwards (None when not measured).
    waited_ms: float | None = None
    cleanup_ms: float | None = None


@dataclass(frozen=True)
class Waiting:
    """The model has produced nothing yet after the notice delay; the agent may say a short filler."""
    waited_ms: float


@dataclass(frozen=True)
class TierSkipped:
    tier: str


class LLMProvider(Protocol):
    name: str

    def stream(self, messages: list[dict], tools: list[dict], ctx: dict) -> AsyncIterator[Any]:
        ...
