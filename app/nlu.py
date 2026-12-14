# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Hasrizal Husin
"""Rule-based language helpers.

Used by the deterministic tier (no LLM), to normalise LLM output, and for the
yes/no gate before a ticket is created. Everything here is plain Python so it
cannot hallucinate and costs no latency.
"""
from __future__ import annotations

import re

INCIDENT_TYPES = ("network_outage", "server_down", "power_ups", "cctv_offline", "access_control", "cooling")
ZONES = ("block_a", "block_b", "block_c", "data_hall_1", "data_hall_2")  # "zone" = site
SEVERITIES = ("p1", "p2", "p3", "p4")  # "severity" = priority, P1 is the most urgent

TYPE_LABELS = {  # as spoken in the read-back: "a priority one <label>"
    "network_outage": "network outage",
    "server_down": "server down incident",
    "power_ups": "power or UPS fault",
    "cctv_offline": "CCTV offline fault",
    "access_control": "access control fault",
    "cooling": "cooling fault",
}
ZONE_LABELS = {
    "block_a": "Block A", "block_b": "Block B", "block_c": "Block C",
    "data_hall_1": "Data Hall 1", "data_hall_2": "Data Hall 2",
}
PRIORITY_WORDS = {"p1": "one", "p2": "two", "p3": "three", "p4": "four"}
# Spoken in the read-back next to the number (v16): "critical" and "high" sound very different, "one" and "two" do not,
# so a mis-heard priority is easier for the caller to notice before saying yes.
PRIORITY_LABELS = {"p1": "critical", "p2": "high", "p3": "medium", "p4": "low"}

_TYPE_ALIASES: dict[str, tuple[str, ...]] = {
    "network_outage": (
        "network outage", "network is down", "network down", "no network", "no internet", "no connectivity",
        "link down", "link is down", "core switch", "switch is down", "switch down", "router", "wifi", "wi-fi", "network",
    ),
    "server_down": (
        "server is down", "server down", "server crashed", "server has crashed", "server not responding",
        "server is not responding", "server offline", "server is offline", "servers", "server",
    ),
    "power_ups": (
        "power outage", "power failure", "power cut", "power supply", "power trip", "power tripped", "blackout",
        "no power", "no electricity", "ups", "u p s", "power",
    ),
    "cctv_offline": ("cctv offline", "cctv", "camera offline", "cameras", "camera", "nvr", "video feed"),
    "access_control": (
        "access control", "door access", "card reader", "badge reader", "access card", "door will not open",
        "door won't open", "maglock", "turnstile",
    ),
    "cooling": (
        "air conditioner", "air conditioning", "air cond", "aircond", "cooling", "chiller", "crac", "hvac",
        "overheating", "over heating", "temperature is high", "high temperature", "too hot",
    ),
}
_NUMBERS = {"1": "1", "one": "1", "2": "2", "two": "2", "3": "3", "three": "3", "4": "4", "four": "4"}
_BLOCK_LETTERS = {"a": "a", "ay": "a", "b": "b", "bee": "b", "c": "c", "see": "c"}

_BLOCK_RE = re.compile(r"\bblock[\s-]*(a|ay|b|bee|c|see)\b")
_HALL_RE = re.compile(r"\b(?:(?:data[\s-]*)?hall|dh)[\s-]*(1|one|2|two)\b")
_PCODE_RE = re.compile(r"\b(?:p|pee|priority(?:\s+(?:is|number|level))?)[\s-]*(1|one|2|two|3|three|4|four)\b")
_SEVERITY_WORDS = {"critical": "p1", "urgent": "p1", "high": "p2", "medium": "p3", "moderate": "p3", "low": "p4"}
_FILLERS = {"it", "it's", "its", "is", "uh", "um", "very", "the", "a", "priority", "severity", "please", "i", "think"}


def _negated(text: str, start: int) -> bool:
    """True for "not X": a correction such as "Block C, not Block B" must not pick B."""
    return bool(re.search(r"\bnot(?:\s+(?:the|a|an|in|at))?\s+$", text[:start]))


_NEGATIONS = {"no", "not", "wrong", "incorrect", "change", "actually", "but", "wait", "nope", "negative", "instead", "stop"}
_YES_WORDS = {
    "yes", "yeah", "yep", "yup", "correct", "confirm", "confirmed", "right", "affirmative",
    "ok", "okay", "sure", "proceed", "dispatch", "exactly",
}
_YES_PHRASES = ("go ahead", "that's right", "thats right", "that is correct", "that's correct", "please do", "do it")


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", text.lower())


def _clean(value: str) -> str:
    return value.strip().lower().replace("_", " ")


def _match_type(low: str) -> str | None:
    best: tuple[int, str] | None = None
    for key, aliases in _TYPE_ALIASES.items():
        for alias in aliases:
            # "server room" and "server rack" are places, not a server fault
            tail = r"(?!\s+(?:room|rack|area|closet))" if alias in ("server", "servers") else ""
            for m in re.finditer(r"\b" + re.escape(alias) + r"\b" + tail, low):
                if not _negated(low, m.start()) and (best is None or len(alias) > best[0]):
                    best = (len(alias), key)
    return best[1] if best else None


def _match_zone(low: str) -> str | None:
    hits: list[tuple[int, str]] = []
    for m in _BLOCK_RE.finditer(low):
        # "block a port" / "to block a user" use "block" as a verb
        verb = m.group(1) == "a" and (
            low[:m.start()].rstrip().endswith((" to", "can't", "cannot"))
            or re.match(r"\s+(?:port|user|device|card|ip|site|connection)\b", low[m.end():])
        )
        if not verb and not _negated(low, m.start()):
            hits.append((m.start(), "block_" + _BLOCK_LETTERS[m.group(1)]))
    for m in _HALL_RE.finditer(low):
        if not _negated(low, m.start()):
            hits.append((m.start(), "data_hall_" + _NUMBERS[m.group(1)]))
    return max(hits)[1] if hits else None  # the last mention wins


def _match_priority(low: str) -> str | None:
    codes = [m for m in _PCODE_RE.finditer(low) if not _negated(low, m.start())]
    if codes:
        return "p" + _NUMBERS[codes[-1].group(1)]
    words = _words(low)
    bare = [w for w in words if w not in _FILLERS]
    for word, key in _SEVERITY_WORDS.items():
        for m in re.finditer(r"\b" + word + r"\b", low):
            if _negated(low, m.start()):
                continue
            # "high temperature" or "low battery" describe the fault, not the priority
            if key == "p1" or bare == [word] or re.search(
                rf"\b{word}\s+(?:priority|severity)\b|\b(?:priority|severity)(?:\s+is)?\s+{word}\b", low
            ):
                return key
    return None


def normalize_incident_type(value: str | None) -> str | None:
    if not value:
        return None
    v = value.strip().lower().replace("-", "_")
    if v in INCIDENT_TYPES:
        return v
    return _match_type(_clean(value))


def normalize_zone(value: str | None) -> str | None:
    if not value:
        return None
    v = value.strip().lower()
    if v in ZONES:
        return v
    return _match_zone(_clean(value))


def normalize_severity(value: str | None) -> str | None:
    if not value:
        return None
    v = value.strip().lower()
    if v in SEVERITIES:
        return v
    return _match_priority(_clean(value))


def extract_slots(text: str) -> dict[str, str]:
    """Keyword extraction used by the deterministic tier. Returns only what it found."""
    low = _clean(text)
    found = {"incident_type": _match_type(low), "zone": _match_zone(low), "severity": _match_priority(low)}
    return {k: v for k, v in found.items() if v}


def classify_confirmation(text: str) -> str:
    """Return "yes", "no" or "other". "yes" must be an unambiguous short affirmation."""
    words = _words(text)
    if not words:
        return "other"
    if any(w in _NEGATIONS for w in words):
        return "no"
    joined = " ".join(words)
    has_yes = any(w in _YES_WORDS for w in words) or any(p in joined for p in _YES_PHRASES)
    if has_yes and len(words) <= 6:
        return "yes"
    return "other"


_GREETING_WORDS = {"hello", "hallo", "hullo", "hi", "hey", "um", "uh", "er", "hm", "hmm"}


def is_greeting_only(text: str) -> bool:
    """True for "Hello?" or "uh" alone: nothing to extract and no reason to wait for a model."""
    words = _words(text)
    return bool(words) and all(w in _GREETING_WORDS for w in words)


def is_fragment(text: str, max_words: int = 3) -> bool:
    """A scrap of speech (one to `max_words` words) that names no issue type, site or priority."""
    words = _words(text)
    return 0 < len(words) <= max_words and not extract_slots(text)


def wants_operator(text: str) -> bool:
    """An explicit request for a person. "Operator workstation" or "human error" are fault reports."""
    low = " ".join(_words(text))
    who = r"(?:operator|human|real person|live agent|person|someone)"
    return bool(
        re.fullmatch(r"(?:(?:i want|i need|get me|give me) )?(?:an? )?(?:operator|human|real person|live agent)(?: please)?", low)
        or re.search(rf"\b(?:speak|talk|transfer|connect|put)(?: me)?(?: through)?(?: to| with) (?:an? )?{who}\b", low)
    )


def closing_intent(text: str) -> str:
    """For the CLOSING state: "repeat", "sms", "done" or "other"."""
    words = _words(text)
    low = " ".join(words)
    if not words:
        return "other"
    negated = any(w in {"no", "nope", "not", "nothing", "dont", "don't"} for w in words)
    if re.search(r"\b(repeat|again|code|reference|number|say that)\b", low) and not re.search(r"\bsms\b", low):
        return "repeat"
    if re.search(r"\b(sms|text me|text message|receipt|message me)\b", low) and not negated:
        return "sms"
    if negated or re.search(r"\b(thanks|thank|bye|goodbye|done|finished|that's all|thats all|all good|enough)\b", low):
        return "done"
    if classify_confirmation(text) == "yes":
        return "sms"
    return "other"


_HEDGE = re.compile(r"\b(?:or|maybe|either|unsure|not sure|don't know|do not know)\b")
_PRIORITY_CUE = re.compile(r"\b(?:priority|severity|p\s?\d|critical|urgent|high|medium|moderate|low)\b")
_SITE_CUE = re.compile(r"\b(?:block|hall|site|building|floor|room)\b")


def rules_are_enough(text: str, found: dict, known: dict) -> bool:
    """True when the keyword result can be used without asking a model.

    False when nothing was found, the caller sounds unsure, or the sentence seems to mention a detail
    that the rules could not read.
    """
    if not found:
        return False
    low = text.lower().replace("\u2019", "'")
    if _HEDGE.search(low):
        return False
    have = {k for k, v in {**known, **found}.items() if v and k in ("incident_type", "zone", "severity")}
    if len(have) == 3 or len(low.split()) <= 6:
        return True
    if "incident_type" not in have:
        return False
    if "severity" not in have and _PRIORITY_CUE.search(low):
        return False
    return not ("zone" not in have and _SITE_CUE.search(low))
