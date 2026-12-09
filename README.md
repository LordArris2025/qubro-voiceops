# Qubro VoiceOps

A real-time voice AI agent for incident intake. A field IT technician with busy hands phones a number and reports a system fault in plain speech. The agent extracts the issue type, site and priority, reads them back, files a ticket **only after a spoken "yes"**, then gives a reference code and the first runbook step and raises a demo alert for the on-call engineer. Built for the Twilio Voice AI Hackathon, Track 1 (The Voice AI Agent).

> **Demo system.** All sites, runbooks and on-call engineers are synthetic. The agent says so at the start of every call. It is not a real emergency line, and the on-call alert is only recorded on the console: no message is sent.

Version: v6 (whole-number versions: v1, v2, v3, ...). See [`VERSION`](VERSION) and [`CHANGELOG.md`](CHANGELOG.md). Licence: [AGPL-3.0-only](LICENSE). Copyright (C) 2026 Hasrizal Husin.

## Status (v6)

What exists and is tested locally against simulators: the Conversation Relay WebSocket handler, state machine, barge-in handling, LLM chain with failover and fault injection, tools, SQLite, console, benchmark harness (80 tests).

**Measured, Meta Model API from a Mac, 20 benchmark prompts, one run each (9 Dec 2026):** v4: first useful output median 3048 ms, p95 4049 ms, valid and correct tool call 72 percent. v5: median 2627 ms, p95 3864 ms, tool call 100 percent, on prompts written by the project itself. Latency targets (700 and 1500 ms) are not met. **Not yet tested against live services:** a real Twilio call, the Gemini endpoint, a real local model, real SMS, the Twilio `Balance.json` check, and whether the `end` message cuts off the last spoken sentence. Other latency figures below are design targets.

### What the agent understands

| Detail | Values |
|---|---|
| Issue type | network outage, server down, power/UPS, CCTV offline, access control, cooling |
| Site | Block A, Block B, Block C, Data Hall 1, Data Hall 2 |
| Priority | P1 (most urgent) to P4. "critical"/"urgent" count as P1; "high", "medium", "low" priority as P2 to P4 |

In code and in the database these three fields are still called `incident_type`, `zone` and `severity`.

## How it works

```
Caller (PSTN number or browser softphone)
   -> Twilio Voice + Conversation Relay   (Twilio does speech-to-text and text-to-speech; we exchange text)
   -> FastAPI WebSocket orchestrator      (state machine, barge-in, guardrails)
   -> LLM chain: Muse Spark -> local model -> deterministic mode
   -> deterministic tools + SQLite
```

- **Twilio does the speech.** The LLM only ever sees text.
- **The model only extracts details.** Confirmation, read-back, tool execution and the closing script are code. A ticket cannot be created by the model: `create_dispatch_ticket` is not exposed to it, and a tool call for anything but `record_details` counts as a malformed call and triggers failover.
- **State machine:** GREETING, COLLECTING, CONFIRMING, EXECUTING, CLOSING, plus HANDOFF/ENDED (DTMF 0, caller asks for an operator, time cap). One ticket per call (idempotency key).
- **Barge-in:** on `interrupt` the running turn is cancelled immediately, unsent tokens are dropped, and the conversation history is cut at `utteranceUntilInterrupt` so the model knows what the caller actually heard. Barge-in never changes state; a ticket in flight is not cancelled and its result is still announced.
- **Rules first** (`RULES_FIRST=true`): when keyword rules can read a report clearly, the agent answers without calling a model. The model is used when the rules find nothing, the caller sounds unsure, or a detail seems to be mentioned but not read. The read-back and spoken "yes" still guard every ticket.
- **LLM chain** (`LLM_CHAIN=meta,local,deterministic`; a tier without a key is left out): per-tier circuit breaker (skipped for `BREAKER_COOLDOWN_S` after `BREAKER_FAILURES` consecutive failures). Failover on: connection error, HTTP 5xx or 429, no first event within `LLM_FIRST_TOKEN_TIMEOUT_S`, malformed or disallowed tool call, empty reply. A failure mid-sentence continues on the next tier after a short bridge phrase. The deterministic tier needs no LLM (keyword extraction plus fixed questions) and still files tickets, so a call never dead-ends.
- **Tokens are streamed straight to Twilio** (`last:false`, then `last:true`).

Conversation Relay messages used (checked against Twilio's current WebSocket message docs): in `setup`, `prompt`, `interrupt`, `dtmf`, `error`; out `text` (`token`, `last`) and `end` (`handoffData`).

## Quick start (no Twilio, no GPU needed)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env            # then edit; never commit .env
# or keep the key in owner/key.json: {"META_API_KEY": "..."} (git-ignored)
python -m pytest -q             # simulator-driven tests, no network
LLM_CHAIN=deterministic uvicorn app.main:app --port 8000
# open http://localhost:8000 and press "Start simulator call"
```

The console's simulator runs the real agent over the same protocol Twilio uses, so judges can see the agent work even if telephony credit runs out. `SIMULATOR_ONLY=true`, or a Twilio balance below `CREDIT_MIN_BALANCE_USD`, makes the phone webhook politely decline new calls and leaves the simulator running.

## LLM tiers

All model tiers speak the OpenAI-compatible chat API, so they are interchangeable.

**meta** (primary for the public demo): Meta Model API at `https://api.meta.ai/v1`. Set `META_API_KEY`; `META_MODEL` defaults to `muse-spark-1.3`. The model always reasons and reasoning tokens count against the limit, so the app sends `META_REASONING_EFFORT=minimal`, `max_completion_tokens` from `META_MAX_TOKENS=1024` and no `temperature`. Do not switch to `muse-spark-1.3-contributor`: it lets Meta train on prompts and replies. Usage is billed per token, **including calls made in the web simulator**, which `DAILY_CALL_CAP` does not count. If the first output often takes longer than `LLM_FIRST_TOKEN_TIMEOUT_S`, the chain will fail over: check with the benchmark.

**gemini** (optional, e.g. `LLM_CHAIN=meta,gemini,deterministic`): Gemini API through its OpenAI-compatible endpoint. Set `GEMINI_API_KEY`; `GEMINI_MODEL` defaults to `gemini-3.8-flash`. That model thinks by default (`medium`), so the app sends `GEMINI_REASONING_EFFORT=low`, allows `GEMINI_MAX_TOKENS=1024` (thinking tokens count against the limit) and sends no `temperature` (deprecated). If its first output often takes longer than `LLM_FIRST_TOKEN_TIMEOUT_S`, the chain will fail over: check with the benchmark.

**local** (second tier, only if it passes the benchmark): any OpenAI-compatible server, for example Ollama or llama.cpp `llama-server`. Avoid long reasoning modes: latency risk.

### Local model on a Mac M1 with 8 GB

For development only. The public demo must not depend on this machine. These steps have **not** been run on an M1 by the project yet.

Candidates: Gemma 4 E2B first, E4B only to compare. Download sizes on the [Ollama tag list](https://ollama.com/library/gemma4/tags) at the time of writing: `gemma4:e2b-it-qat` 4.3 GB, `gemma4:e4b-it-qat` 6.1 GB. Memory use at run time is higher than the file size, so on 8 GB expect E4B to swap. Close other heavy apps and watch Memory Pressure in Activity Monitor.

Ollama:

```bash
OLLAMA_KEEP_ALIVE=-1 ollama serve        # keep the model loaded; skip "serve" if the Ollama app already runs
ollama pull gemma4:e2b-it-qat            # in a second terminal
```

```bash
# .env
LLM_CHAIN=local,deterministic
LOCAL_BASE_URL=http://localhost:11434/v1
LOCAL_MODEL=gemma4:e2b-it-qat
LOCAL_REASONING_EFFORT=none              # otherwise thinking can use up LLM_MAX_TOKENS
```

llama.cpp instead of Ollama: get a 4-bit GGUF of Gemma 4 E2B from a source you trust, run `llama-server -m <file>.gguf --jinja -c 4096 --port 8080`, and keep `LOCAL_BASE_URL=http://localhost:8080/v1`. `--jinja` enables the chat template needed for tool calls; check your build's documentation, and how it turns thinking off.

Then benchmark before trusting it: `python tools/bench_llm.py --tier local --runs 3`.

### Picking the primary: benchmark first

```bash
python tools/bench_llm.py --tier all --runs 3 --out bench_results.json
```

Run it on the real VPS spec. Gates (design targets): first useful output median under 700 ms and p95 under 1500 ms; valid and correct tool call at least 95 percent; no mid-stream stall; replies of one or two sentences. The script prints what it measured and does not assume a result. The tier that passes and is fastest becomes first in `LLM_CHAIN`.

### Model licences (weights are never bundled)

| Model | Licence (verify before use) |
|---|---|
| Gemma 4 (E2B, E4B) | Check the licence on the model page you download from |
| Muse Spark via API | Meta Model API terms |
| Gemini via API | Google Gemini API terms |

## Twilio setup

1. Upgrade the Twilio account (Conversation Relay is not available on trial accounts) and apply the hackathon promo code at upgrade. Buy a voice-capable number.
2. Host this app behind HTTPS/WSS and set `PUBLIC_BASE_URL` to that public URL.
3. Point the number's voice webhook (HTTP POST) at `https://<host>/twiml`.
4. Fill `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, and a random `WS_SIGNING_SECRET`. Keep `VALIDATE_TWILIO_SIGNATURE=true`.
5. For the browser softphone (Week 2): create a TwiML App pointing at `/twiml`, plus a dedicated API Key; set `TWILIO_API_KEY_SID`, `TWILIO_API_KEY_SECRET`, `TWILIO_TWIML_APP_SID`. `/api/token` issues 5-minute tokens.

Voice settings (`CR_LANGUAGE`, `CR_TRANSCRIPTION_PROVIDER`, `CR_TTS_PROVIDER`, `CR_VOICE`) map to the `<ConversationRelay>` attributes. The agent is English only.

## Security and cost guardrails

- `X-Twilio-Signature` is validated on `/twiml`. The WebSocket accepts a call only if its `setup` carries a short-lived HMAC token that `/twiml` signed for that `CallSid`.
- Caller speech is untrusted input: the system prompt says so, tool arguments are schema-validated, the model can reach exactly one low-risk tool.
- Limits: `MAX_CALL_SECONDS`, `MAX_CONCURRENT_CALLS`, `DAILY_CALL_CAP`, plus the credit kill-switch above. Phone numbers are masked in storage and logs.
- Outbound-call trigger and SMS are **off by default** (`OUTBOUND_ENABLED`, `SMS_ENABLED`). With SMS off, a mock receipt is recorded and shown in the console.
- Secrets live only in environment variables, `.env` or `owner/key.json`; the last two are git-ignored and `.env.example` holds placeholders. The key file is not copied into the Docker image, so containers use `.env`. gitleaks runs as a pre-commit hook and in CI (`pre-commit install` once).

## Demonstrating a provider failure

1. Set `FAULT_ADMIN_TOKEN` (`openssl rand -hex 32`) and restart. Without it the endpoint returns 404 and the console hides the controls.
2. In the console, under "Provider events", paste the token, pick a tier and a mode, press **Inject failure**, then report a fault.
3. Press **Clear** to remove faults and reset the circuit breakers before the next take.

A fault affects **every** call on the server, including other people's, and expires after `FAULT_TTL_S` (120 s). Leave the token empty while judges are testing unless you are recording. Failover only shows on turns that use a model (collecting details), not on the "yes" or the closing; rules-first is switched off while a fault is active so every collecting turn uses the chain. The same thing by hand: `POST /api/fault` with header `X-Admin-Token` and body `{"tier": "meta", "mode": "500"}` (`{}` clears).

## Known gaps and things to verify

- Live call not yet tested: the `end` message may cut off Twilio's TTS. `END_DELAY_PER_CHAR_S` (a guess) delays `end`; tune it on a real call.
- SMS sending and the balance check (`Balance.json`) are written from the Twilio REST docs but untested against a live account.
- Malay (ms-MY) is not listed for Twilio STT/TTS; English only until tested.
- Agent Connect was not adopted: this project stays on Conversation Relay for full control of barge-in, failover and telemetry.
- `FAULT_INJECT=local:timeout` forces a failure from start-up, for development; leave it empty on the public server.
- Keyword rules (deterministic mode) cover common phrasings only. The spoken read-back is the safety net.
- Upgrading from v1: delete the old `data/voiceops.db`, which holds v1 demo tickets.

## Layout

```
app/        main.py (HTTP, webhook, WS endpoints)  ws_relay.py (protocol session)  agent.py (state machine)
            llm_chain.py (router, breaker, faults)  llm_openai.py (provider)  tools.py  nlu.py  db.py  config.py
web/        index.html (operations console and simulator)
tests/      simulator scenarios, unit, API and provider tests
tools/      bench_llm.py, bench_prompts.json
```
