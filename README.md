<img src="docs/logo.svg" alt="Qubro VoiceOps logo: a voice waveform followed by a check mark" width="88" align="right">

# Qubro VoiceOps

**A phone number that a voice AI agent answers.** A field IT technician with busy hands calls, reports a system fault in plain speech, and the agent extracts the issue type, site and priority, reads them back, and files a ticket **only after a spoken "yes"**. It then gives a reference code and the first runbook step, and records a demo alert for the on-call engineer. Built for the Twilio Voice AI Hackathon, **Track 1: The Voice AI Agent**.

> **Demo system.** All sites, runbooks and on-call engineers are synthetic, and the agent says so at the start of every call. It is not a real emergency line. The on-call alert is only recorded on the console: no message is sent.

**Call:** +1 425 699 3672 (US number) · **Console and web simulator:** https://qubro-voiceops.onrender.com · **For judges:** [JUDGES.md](JUDGES.md) · **Demo video:** https://youtu.be/lN6jeq5N9C4

Version v26 (whole-number versions, see [`VERSION`](VERSION) and [`CHANGELOG.md`](CHANGELOG.md)). Licence: [AGPL-3.0-only](LICENSE). Copyright (C) 2026 Hasrizal Husin.

## Try it (about 1 minute)

1. Open the console https://qubro-voiceops.onrender.com and wait for it to load. The free host sleeps when idle, so the first load can take up to a minute.
2. **Phone:** call +1 425 699 3672 and say *"Network outage in Data Hall 2, priority one."* When asked "Is that correct?" say *"Yes."*, then *"Goodbye."* Your carrier's international rate applies if you are outside the US.
   **Or web simulator:** press **Start simulator call** on the console and type those sentences. No telephony, no call charge.
3. Watch the console: live transcript, the three details filling in, the ticket, and which provider answered each turn.

Usage limits (calls per day, call length) are listed in [JUDGES.md](JUDGES.md#limits-and-what-you-see-when-one-is-reached).

## Documentation

| Document | What it covers |
|---|---|
| [JUDGES.md](JUDGES.md) | One page: how to try it, the rules and criteria with evidence, limits, what is real and what is simulated, numbers measured, what is not |
| [docs/USER_GUIDE.md](docs/USER_GUIDE.md) | What to say, a real call transcript, the console, troubleshooting |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Components, call flow, state machine, model chain and failover, guard rails, failure modes, known limitations (with diagrams) |
| [docs/API.md](docs/API.md) | HTTP endpoints, WebSocket protocol, console events |
| [PRIVACY.md](PRIVACY.md) | What data is handled, what is kept, who can see it |
| [THIRD_PARTY.md](THIRD_PARTY.md) | Dependencies, licences and services |
| [CHANGELOG.md](CHANGELOG.md) | What changed in each version |
| [`tools/submission_check.py`](tools/submission_check.py) | Pre-submission checker: `python3 -I tools/submission_check.py --online`. Pass or fail per item, no score |

## The problem

Someone fixing a system cannot type, but a spoken report depends on a person listening, noting and re-typing it, so tickets are late, incomplete and unconfirmed. A phone menu is too rigid, and a chatty bot that does nothing in a real system is no help. Qubro VoiceOps turns one spoken report into a confirmed, structured ticket with a reference code, and keeps the agent deliberately narrow: it can only file one kind of ticket, and only after the caller says yes.

## What it uses

- **Twilio Voice and Conversation Relay:** Twilio does speech-to-text and text-to-speech; the server exchanges text over a WebSocket.
- **FastAPI, asyncio, SQLite:** one small service.
- **Keyword rules first, language model second:** clear reports are read by rules in milliseconds; unclear ones go to Meta's Muse Spark model, with a no-model fallback so a call never dead-ends.
- **Render** for hosting.

Architecture, flow diagrams and failure modes: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

---

# Detailed notes for the owner and reviewers

## Status (v26)

What exists: the Conversation Relay WebSocket handler, state machine, barge-in handling, LLM chain with failover and fault injection, tools, SQLite, console, daily limits for the phone line and the web simulator (all visitors together, and per visitor), a benchmark harness, and 112 automated tests (Python 3.11).

**Tested live on 11 and 12 December 2026:** the service runs on Render (Free plan, Oregon) with a Twilio US number. Five real phone calls were made from one mobile number; four reached a ticket. The Twilio signature check, the per-call WebSocket token, the Meta model tier (including one failover on timeout) and the web simulator all worked against the live services.

**13 December 2026 (v14, one caller, speakerphone because the phone's cable was broken, small samples):** four real calls. With the Deepgram `flux` model: one call reached a ticket (QV-6119, network outage, Data Hall 2, P1; "network outage" was heard as "there was outage" and "network office") and one did not ("server down" was heard as "fiber down" and "Double down"; the caller hung up at 64 s). After setting `CR_TRANSCRIPTION_PROVIDER=Google` and `CR_SPEECH_MODEL=telephony` in the Render environment (the code defaults are unchanged): two calls reached a ticket (QV-7728 server down, Data Hall 2, P2; QV-7316 network outage, Data Hall 2, **P2, although the caller says he said "priority one"**, so a mis-heard priority became a wrong ticket after a "yes" to a read-back that said "priority two"). Google `telephony` was accepted together with the `hints`. Four calls are far too few to say that one model is better than the other.

**14 December 2026 (v15, Deepgram `nova-3-general` set in the Render environment, one caller, speakerphone, distance from the phone varied and was not recorded):** five real calls, five tickets. Three calls with plain sentences were fully right (QV-9520 network outage, Data Hall 2, P1; QV-2690 server down, Data Hall 1, P2; QV-8864 power or UPS, Block B, P3). Two calls with "core switch down in Data Hall 2": "core switch" was heard as "Coke fish" and "core switched", "Data Hall 2" as "Gotta hold 2" and "the Tahoe 2"; one call needed about seven turns and 100 s before a ticket (QV-1698, P1), the other produced QV-8643 with **P2 although the caller says he said "priority one"** (a second mis-heard priority; the first was on 13 December). The Meta model answered in 3,059 and 3,051 ms when asked and timed out once (`waited 3501 ms, cleanup 0 ms`, turn 3,506 ms). Short one-detail answers ("Data Hall 2.", "Priority 1.", "Yes.") were heard correctly every time in these calls. The per-number limit rejected two calls as designed. Calls made on 12 December with the same model (before the setting existed, Twilio's default) were badly mis-heard, so the model alone does not explain the difference; line quality and the caller's distance from the phone are other possible causes.

**Measured again on 13 December 2026, Meta Model API from a Mac, the same 20 prompts, one run:** first useful output median 2,953 ms, p95 3,929 ms, correct tool call 100 percent, slowest first data 5,098 ms. The latency targets are still not met. On the live service two failover turns took 5,644 and 5,287 ms before the rules tier spoke, more than the 3.5 s limit; the cause is not known, and v15 adds timing numbers to the failover event (`waited_ms`, `cleanup_ms`) to find it.

**Measured, Meta Model API from a Mac, 20 benchmark prompts, one run each (9 Dec 2026):** v4: first useful output median 3048 ms, p95 4049 ms, valid and correct tool call 72 percent. v5: median 2627 ms, p95 3864 ms, tool call 100 percent, on prompts written by the project itself. Latency targets (700 and 1500 ms) are not met. Live, six successful Meta turns took 1.45 to 4.16 s to first output (median about 3.0 s). The rules path answers in milliseconds, server-side.

**Not yet tested or measured:** end-to-end delay as heard on the phone, whether the `end` message cuts off the last spoken sentence, the Gemini endpoint, a real local model, real SMS, the Twilio `Balance.json` check, the `/api/whoami` proxy check, several simultaneous callers. Other latency figures below are design targets.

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
- **LLM chain** (`LLM_CHAIN=meta,local,deterministic`; a tier without a key is left out): per-tier circuit breaker (skipped for `BREAKER_COOLDOWN_S` after `BREAKER_FAILURES` consecutive failures). Failover on: connection error, HTTP 5xx or 429, no first event within `LLM_FIRST_TOKEN_TIMEOUT_S`, malformed or disallowed tool call, empty reply. A failure mid-sentence continues on the next tier after a short bridge phrase. The deterministic tier needs no LLM (keyword extraction plus fixed questions) and still files tickets, so a call never dead-ends. If the model is silent for `WAIT_NOTICE_S` (1.5 s) the agent says "One moment." once and keeps waiting (v20; not yet tested on a real call; `0` turns it off).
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

The console's simulator runs the real agent over the same protocol Twilio uses, so judges can see the agent work even if telephony credit runs out. `SIMULATOR_ONLY=true`, or a Twilio balance below `CREDIT_MIN_BALANCE_USD`, makes the phone webhook politely decline new calls and leaves the simulator running. For local testing set `SIM_DAILY_CAP` high (for example `SIM_DAILY_CAP=1000`), or the default of 100 simulator calls a day applies. The per-visitor limit does not apply on your own computer (see "Per-visitor limits").

## Limits, and testing instructions for judges

The project is free to use and needs **no login, account or access code**. There are two ways to try it:

1. **Phone:** call the demo number (the number is given in the submission; it is a Twilio US number, so your own carrier's international rates apply when you call from outside the US).
2. **Web simulator:** open the public address of the server, press **Start simulator call** and type what the caller says. No telephony is used, so there is no call charge.

To keep cost and abuse bounded, the server applies these limits. They are settings, not code, and they are stated here so nobody is surprised. Each visitor has an allowance of their own, so one person using theirs up does not block anyone else; the all-visitors limits are a backstop for the owner's costs.

| Limit | Setting | Default | What the user sees when it is reached |
|---|---|---|---|
| Simulator calls per visitor per UTC day | `SIM_PER_IP_DAILY_CAP` | 5 | The console says this visitor reached the daily limit and that it resets at 00:00 UTC. `0` = no per-visitor limit. |
| Simulator calls per UTC day, all visitors | `SIM_DAILY_CAP` | 100 | The console says the simulator reached its daily limit for all visitors. `0` turns the simulator off. |
| Phone calls per caller number per UTC day | `PHONE_PER_NUMBER_DAILY_CAP` | 3 | The line says this number reached its daily limit. `0` = no per-number limit. |
| Phone calls per UTC day, all callers | `DAILY_CALL_CAP` | 10 | The line says it reached its daily limit and points to the web simulator. |
| Length of one call or simulator session | `MAX_CALL_SECONDS` | 180 | The call ends. |
| Calls at the same time (phone and simulator together) | `MAX_CONCURRENT_CALLS` | 2 | The line says it is busy; the console asks to try again in a minute. |

Notes:
- The UTC day starts at 08:00 in Malaysia and, in winter, at 16:00 the previous day in US Pacific time.
- The all-visitors counters come from the database. The per-visitor and per-number counters are kept **in memory only**. If the host restarts, all of them start again from zero, so these are working limits and not a hard guarantee.
- Web simulator calls use paid model tokens (see "LLM tiers"); that is why they have limits of their own.
- If a limit blocks a judge during the Judging Period (4 to 16 February 2027), the owner can raise it by changing the environment variable on the host and restarting; no code change is needed.

### Per-visitor limits

- **Privacy:** a visitor's address and a caller's number are used only as keys in memory for the current UTC day. They are never written to the database or the log (stored calls keep only a masked number, as before).
- **What counts as one visitor:** the address the server sees. IPv6 visitors count per /64 block, so changing the last half of the address does not give a fresh allowance. People who share an address (an office, a university, a mobile network) share an allowance. A visitor who changes network (for example with a VPN) gets a new one, which is why the all-visitors limits stay.
- **Not limited per visitor:** private and loopback addresses (your own computer, tests), because visitors cannot be told apart there. Likewise a hidden or unusual caller number is not limited per number. The all-visitors limits still apply to them.
- **Behind a proxy (Render):** the server sees the proxy's address unless it is told how many proxies sit in front of it. `TRUSTED_PROXY_HOPS` is that number. The server then takes the address the trusted proxy added at the **end** of `X-Forwarded-For`, so a first entry faked by the visitor is ignored. A wrong value is harmful: too low and visitors can fake their address, too high and everyone falls back to the proxy's address. After deploying:
  1. Open `https://<your-service>/api/whoami` in a browser. It shows only your own address as the server reads it: `client_ip`, `socket_ip`, `x_forwarded_for`, `trusted_proxy_hops` and `per_visitor_limit_applies`.
  2. With `TRUSTED_PROXY_HOPS=0` (default), `client_ip` is the proxy's address and `per_visitor_limit_applies` is probably `false`. Set `TRUSTED_PROXY_HOPS` to 1, restart, and open the page again: `client_ip` should now be your real public address. Check it against a "what is my IP" site, and open the page from a phone on mobile data to see a different address.
  3. If `x_forwarded_for` lists more than one address and `client_ip` is still not yours, try 2. Do not guess: confirm with your own address each time.
  4. Only then set `SIM_PER_IP_DAILY_CAP=5` (in `render.yaml` it starts at `0`, off, until this check is done).
  This has **not** been done on the live service yet (the per-visitor simulator limit is therefore off there).

## Deploy on Render

Deployed on Render (Free plan) on 11 December 2026 from this Blueprint; `/health` and real calls work. The file [`render.yaml`](render.yaml) describes the service and contains no secrets. Values marked `sync: false` in a Blueprint were not created as rows when left blank at creation: add them under the service's **Environment** tab.

1. In Render, create a **Blueprint** from this GitHub repository. Render reads `render.yaml`.
2. When Render asks for values, type them there (never in the repository): `META_API_KEY`, `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_PHONE_NUMBER`, and `PUBLIC_BASE_URL`. Render asks only when the Blueprint is first created; to change a value later, use the service's **Environment** tab. `WS_SIGNING_SECRET` is generated by Render.
3. `PUBLIC_BASE_URL` must be the exact `https://` address of the service, without a trailing slash. After the first deploy, check the real address on the service page and correct the variable if it differs from what you typed.
4. Open `https://<your-service>/health`. It should answer `{"status":"ok", ...}`.
5. Do the `/api/whoami` check in "Per-visitor limits" above, then switch the per-visitor limit on.
6. In Twilio, set the number's voice webhook (HTTP POST) to `https://<your-service>/twiml`.

`render.yaml` pins `PYTHON_VERSION` to the version the tests run on (3.11.9). Render's own default is newer and has not been tested with this project.

### Hosting

- **While building:** the Render Free plan plus a monitor such as UptimeRobot that opens `/health` every few minutes. Per Render's documentation the Free plan sleeps after a period without traffic and its files are lost on restart, so tickets in SQLite disappear (acceptable for synthetic demo data). **[VERIFY]** the current limits on render.com. The Free plan is not meant for production use.
- **Judging period:** change `plan: free` to a paid plan before 4 February 2027, so the project is always awake and does not depend on the monitor. **[VERIFY]** the current price on render.com.
- The region is left at Render's default. Its effect on call latency has not been measured.

## LLM tiers

All model tiers speak the OpenAI-compatible chat API, so they are interchangeable.

**meta** (primary for the public demo): Meta Model API at `https://api.meta.ai/v1`. Set `META_API_KEY`; `META_MODEL` defaults to `muse-spark-1.2` (since v20; the live service has used it since 14 December after Mac benchmarks: 1.2 median 1,566 ms and 1,500 ms in two runs, 1.3 median 2,562 ms to 2,983 ms in three runs; 20 prompts each, one run per sitting, latency gates still FAIL). The model always reasons and reasoning tokens count against the limit, so the app sends `META_REASONING_EFFORT=minimal`, `max_completion_tokens` from `META_MAX_TOKENS=1024` and no `temperature`. Do not switch to `muse-spark-1.3-contributor`: it lets Meta train on prompts and replies. Usage is billed per token, **including calls made in the web simulator**, which `DAILY_CALL_CAP` does not count; `SIM_DAILY_CAP` and `SIM_PER_IP_DAILY_CAP` limit them instead. If the first output often takes longer than `LLM_FIRST_TOKEN_TIMEOUT_S`, the chain will fail over: check with the benchmark.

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
5. Optional browser softphone (not enabled on the live service; see "Known gaps"): create a TwiML App pointing at `/twiml`, plus a dedicated API Key; set `TWILIO_API_KEY_SID`, `TWILIO_API_KEY_SECRET`, `TWILIO_TWIML_APP_SID`. `/api/token` issues 5-minute tokens.

Voice settings (`CR_LANGUAGE`, `CR_TRANSCRIPTION_PROVIDER`, `CR_TTS_PROVIDER`, `CR_VOICE`) map to the `<ConversationRelay>` attributes. Since v13 the speech recognition can be tuned the same way (`CR_SPEECH_MODEL`, `CR_ECHO_PROMPT_FILTERING`, `CR_INTERRUPT_SENSITIVITY`, `CR_IGNORE_BACKCHANNEL`, `CR_SPEECH_TIMEOUT`; see `.env.example`); `CR_SPEECH_MODEL` defaults to `nova-3-general` since v16 (v13 to v15: `flux`), which is also what the live service runs; Deepgram `flux` and Google `telephony` (`CR_TRANSCRIPTION_PROVIDER=Google`) were each tried on a few real calls only. The other settings have not been tried. The agent is English only.

## Security and cost guardrails

- `X-Twilio-Signature` is validated on `/twiml`. The WebSocket accepts a call only if its `setup` carries a short-lived HMAC token that `/twiml` signed for that `CallSid`.
- Caller speech is untrusted input: the system prompt says so, tool arguments are schema-validated, the model can reach exactly one low-risk tool.
- Limits: `MAX_CALL_SECONDS`, `MAX_CONCURRENT_CALLS`, `DAILY_CALL_CAP`, `PHONE_PER_NUMBER_DAILY_CAP`, `SIM_DAILY_CAP`, `SIM_PER_IP_DAILY_CAP` (see "Limits" above), plus the credit kill-switch above. Phone numbers are masked in storage and logs.
- **Outbound calling is not implemented.** The `OUTBOUND_*` settings exist in the configuration but no code uses them. SMS is off by default (`SMS_ENABLED`); with SMS off, a mock receipt is recorded and shown in the console.
- Secrets live only in environment variables, `.env` or `owner/key.json`; the last two are git-ignored and `.env.example` holds placeholders. The key file is not copied into the Docker image, so containers use `.env`. gitleaks runs as a pre-commit hook and in CI (`pre-commit install` once).

## Demonstrating a provider failure

1. Set `FAULT_ADMIN_TOKEN` (`openssl rand -hex 32`) and restart. Without it the endpoint returns 404 and the console hides the controls.
2. In the console, under "Provider events", paste the token, pick a tier and a mode, press **Inject failure**, then report a fault.
3. Press **Clear** to remove faults and reset the circuit breakers before the next take.

A fault affects **every** call on the server, including other people's, and expires after `FAULT_TTL_S` (120 s). Leave the token empty while judges are testing unless you are recording. Failover only shows on turns that use a model (collecting details), not on the "yes" or the closing; rules-first is switched off while a fault is active so every collecting turn uses the chain. The same thing by hand: `POST /api/fault` with header `X-Admin-Token` and body `{"tier": "meta", "mode": "500"}` (`{}` clears).

## Known gaps and things to verify

- Live calls work, but it is not yet confirmed whether the `end` message cuts off the last spoken sentence. `END_DELAY_PER_CHAR_S` (a guess) delays `end`; tune it on a real call.
- SMS sending and the balance check (`Balance.json`) are written from the Twilio REST docs but untested against a live account.
- Malay (ms-MY) is not listed for Twilio STT/TTS in the documentation checked; English only until tested.
- **A mis-heard priority became a wrong ticket (two cases, 13 and 14 December 2026):** the caller says he said "priority one", the recogniser produced "two", the agent read back "priority two" and filed P2 after "yes". The read-back only protects when the caller listens to it. Since v16 the read-back also says a word next to the number ("a high, priority two, server down incident"), which sounds very different from "critical, priority one"; **tested on four real calls on 14 December (one per priority P1 to P4, short sentences, one caller): the read-back said "critical, priority one", "high, priority two", "medium, priority three" and "low, priority four" and all four tickets had the right priority; too few calls to say the problem is solved**. No alias was added to hide the problem.
- **Speech recognition problems seen on real calls from Malaysia (12 December 2026, small samples):** "Data Hall 2" heard as "the Tahoe 2", "P1" as "T write t 1", "switch" reported as "fish", "core" as "cross" or "call", and the agent was cut off many times by barge-in events. The cause is **not known** (line quality on a long-distance call, accent, speaker echo, or the recogniser model are all possible). Deepgram `flux`, Google `telephony` and Deepgram `nova-3-general` were each tried on a handful of real calls (13 and 14 December) and no clear winner was shown; the other `CR_*` settings have not been tried. The TwiML sends a list of expected terms as `hints`; whether the chosen provider honours them has not been checked.
- Agent Connect was not adopted: this project stays on Conversation Relay for full control of barge-in, failover and telemetry.
- `FAULT_INJECT=local:timeout` forces a failure from start-up, for development; leave it empty on the public server.
- Keyword rules (deterministic mode) cover common phrasings only. The spoken read-back is the safety net.
- Upgrading from v1: delete the old `data/voiceops.db`, which holds v1 demo tickets.

## Layout

```
app/        main.py (HTTP, webhook, WS endpoints)  ws_relay.py (protocol session)  agent.py (state machine)
            llm_chain.py (router, breaker, faults)  llm_openai.py (provider)  tools.py  nlu.py  db.py  config.py
web/        index.html (operations console and simulator)
render.yaml Render Blueprint (no secrets)
tests/      simulator scenarios, unit, API and provider tests
tools/      bench_llm.py, bench_prompts.json
```
