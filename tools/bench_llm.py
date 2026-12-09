#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Hasrizal Husin
"""Benchmark LLM tiers against the Week 1 gates. Run it ON the real VPS spec; Twilio is not needed.

    python tools/bench_llm.py --tier local --runs 3
    python tools/bench_llm.py --tier all --out bench_results.json

Gates (design targets, not measurements): time to first useful output median < 700 ms and p95 < 1500 ms,
valid tool call >= 95 percent, no mid-stream stall, replies of one or two sentences.
"First useful output" = first spoken Token or first complete ToolCall.
Nothing in this file claims a result: it prints what it measured.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import nlu  # noqa: E402
from app.agent import Slots, build_messages  # noqa: E402
from app.config import Settings  # noqa: E402
from app.llm_base import ProviderError, Started, Token, ToolCall  # noqa: E402
from app.llm_chain import make_openai_provider  # noqa: E402
from app.llm_openai import OpenAICompatProvider  # noqa: E402
from app.tools import LLM_TOOL_SPECS, validate_tool_call  # noqa: E402

STALL_GAP_MS = 1500


def providers(settings: Settings, which: str) -> dict[str, OpenAICompatProvider]:
    out: dict[str, OpenAICompatProvider] = {}
    if which in ("local", "all"):
        out["local"] = make_openai_provider("local", settings, timeout_s=30)
    if which in ("meta", "all") and settings.meta_api_key:
        out["meta"] = make_openai_provider("meta", settings, timeout_s=30)
    if which in ("gemini", "all") and settings.gemini_api_key:
        out["gemini"] = make_openai_provider("gemini", settings, timeout_s=30)
    return out


def pct(values: list[float], p: float) -> float:
    if not values:
        return float("nan")
    s = sorted(values)
    return s[min(len(s) - 1, int(round(p / 100 * (len(s) - 1))))]


async def one(provider, prompt: dict) -> dict:
    messages = build_messages(Slots(), [{"role": "user", "content": prompt["text"]}])
    t0 = time.perf_counter()
    first_useful = None
    last_event = t0
    max_gap = 0.0
    text = ""
    tool_ok = None
    tool_match = None
    error = None
    first_chunk = None
    tool_args = []
    try:
        async for ev in provider.stream(messages, LLM_TOOL_SPECS, {"user_text": prompt["text"]}):
            now = time.perf_counter()
            max_gap = max(max_gap, (now - last_event) * 1000) if first_useful else max_gap
            last_event = now
            if isinstance(ev, Started):
                first_chunk = now
            if isinstance(ev, Token):
                text += ev.text
                first_useful = first_useful or now
            elif isinstance(ev, ToolCall):
                first_useful = first_useful or now
                tool_args.append(ev.args)
                try:
                    model = validate_tool_call(ev.name, ev.args)
                    tool_ok = True
                    got = {k: v for k, v in {
                        "incident_type": nlu.normalize_incident_type(model.incident_type),
                        "zone": nlu.normalize_zone(model.zone),
                        "severity": nlu.normalize_severity(model.severity)}.items() if v}
                    exp = prompt["expected"]
                    tool_match = all(got.get(k) == v for k, v in exp.items()) and all(k in exp for k in got)
                except ProviderError:
                    tool_ok = False
    except ProviderError as exc:
        error = str(exc)
    total = (time.perf_counter() - t0) * 1000
    sentences = len([s for s in text.replace("?", ".").replace("!", ".").split(".") if s.strip()])
    expects_tool = bool(prompt["expected"])
    return {
        "prompt": prompt["text"], "error": error, "first_useful_ms": None if first_useful is None else (first_useful - t0) * 1000,
        "total_ms": total,
        "first_chunk_ms": None if first_chunk is None else (first_chunk - t0) * 1000, "tool_args": tool_args, "max_gap_ms": max_gap, "tool_valid": tool_ok, "tool_matches_expected": tool_match,
        "expects_tool": expects_tool, "sentences": sentences, "text": text[:160],
    }


def summarise(rows: list[dict]) -> dict:
    ttft = [r["first_useful_ms"] for r in rows if r["first_useful_ms"] is not None]
    tool_rows = [r for r in rows if r["expects_tool"]]
    valid = sum(1 for r in tool_rows if r["tool_valid"] and r["tool_matches_expected"])
    valid_rate = 100 * valid / len(tool_rows) if tool_rows else float("nan")
    stalls = sum(1 for r in rows if r["max_gap_ms"] > STALL_GAP_MS)
    long_replies = sum(1 for r in rows if r["sentences"] > 2)
    errors = sum(1 for r in rows if r["error"])
    med, p95 = (statistics.median(ttft) if ttft else float("nan")), pct(ttft, 95)
    return {
        "n": len(rows), "errors": errors, "ttft_median_ms": med, "ttft_p95_ms": p95,
        "tool_valid_and_correct_pct": valid_rate, "stalls": stalls, "replies_over_2_sentences": long_replies,
        "gate_ttft_median": med < 700, "gate_ttft_p95": p95 < 1500, "gate_tool_valid": valid_rate >= 95,
        "gate_no_stall": stalls == 0, "gate_short_replies": long_replies == 0,
    }


async def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tier", choices=["meta", "local", "gemini", "all"], default="all")
    ap.add_argument("--runs", type=int, default=1, help="passes over the prompt set")
    ap.add_argument("--prompts", default=str(Path(__file__).with_name("bench_prompts.json")))
    ap.add_argument("--out", default="")
    ap.add_argument("--warmup", type=int, default=2, help="requests to discard (model load, connection setup)")
    args = ap.parse_args()

    settings = Settings()
    prompts = json.loads(Path(args.prompts).read_text())
    provs = providers(settings, args.tier)
    if not provs:
        print("No provider configured (set META_API_KEY, LOCAL_* and/or GEMINI_API_KEY).", file=sys.stderr)
        return 2
    report: dict = {}
    for name, prov in provs.items():
        for p in prompts[: args.warmup]:
            await one(prov, p)
        rows = []
        todo = [p for _ in range(args.runs) for p in prompts]
        for i, p in enumerate(todo, 1):
            row = await one(prov, p)
            rows.append(row)
            print(f"   [{name} {i}/{len(todo)}] {row['total_ms'] / 1000:.1f} s {row['error'] or 'ok'}", flush=True)
        report[name] = {"summary": summarise(rows), "rows": rows}
        s = report[name]["summary"]
        print(f"\n== {name} ({prov.model}) n={s['n']} errors={s['errors']}")
        print(f"   first useful output: median {s['ttft_median_ms']:.0f} ms, p95 {s['ttft_p95_ms']:.0f} ms")
        print(f"   valid and correct tool call: {s['tool_valid_and_correct_pct']:.0f} %")
        print(f"   stalls (> {STALL_GAP_MS} ms gap): {s['stalls']}; replies over 2 sentences: {s['replies_over_2_sentences']}")
        chunks = [r["first_chunk_ms"] for r in rows if r["first_chunk_ms"] is not None]
        if chunks:
            limit = settings.llm_first_token_timeout_s
            late = sum(1 for c in chunks if c > limit * 1000)
            print(f"   first data from server: median {statistics.median(chunks):.0f} ms, max {max(chunks):.0f} ms; "
                  f"{late} of {len(chunks)} over the {limit} s failover limit")
        for r in rows:
            wrong = r["expects_tool"] and not (r["tool_valid"] and r["tool_matches_expected"])
            if wrong and not r["error"]:
                print(f"   missed: {r['prompt']!r} -> {r['tool_args']}")
        if s["errors"] == s["n"]:
            print("   every request failed: is the server running and are LOCAL_*/META_*/GEMINI_* set? No gate result.")
            continue
        gates = {k: v for k, v in s.items() if k.startswith("gate_")}
        print("   gates: " + ", ".join(f"{k[5:]}={'PASS' if v else 'FAIL'}" for k, v in gates.items()))
    if args.out:
        Path(args.out).write_text(json.dumps(report, indent=1))
        print(f"\nwrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
