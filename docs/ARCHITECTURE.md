# Architecture

Qubro VoiceOps is one small Python service (FastAPI, asyncio, SQLite) between Twilio and a language model. This page says what the parts are, how a call flows, what protects the ticket, and where it can fail. Everything here is written from the code in this repository (`app/`); where something is only a design intention or has not been measured, it says so.

Contents: [1 Components](#1-components) · [2 A call, step by step](#2-a-call-step-by-step) · [3 State machine](#3-state-machine) · [4 What the model does and does not do](#4-what-the-model-does-and-does-not-do) · [5 LLM chain and failover](#5-llm-chain-and-failover) · [6 Barge-in](#6-barge-in) · [7 Guard rails](#7-guard-rails) · [8 Data](#8-data) · [9 Failure modes](#9-failure-modes) · [10 Known limitations](#10-known-limitations)

## 1. Components

```mermaid
flowchart LR
  P["Caller<br/>phone (PSTN)"] --> T["Twilio Voice<br/>+ Conversation Relay<br/>speech to text, text to speech"]
  W["Browser console<br/>web simulator"] -- "WebSocket /ws/sim" --> S
  T -- "HTTP POST /twiml" --> S
  T -- "WebSocket /ws/voice (text)" --> S
  S["Qubro VoiceOps server<br/>FastAPI on Render"]
  S --> R["Rules (keywords)<br/>answer clear reports"]
  S --> L["LLM chain<br/>Meta Muse Spark, then<br/>deterministic fallback"]
  S --> D[("SQLite<br/>calls, turns, tickets,<br/>tool events")]
  S -- "SSE /api/feed" --> C["Console<br/>live transcript, state,<br/>tickets, provider events"]
```

| Part | File | Job |
|---|---|---|
| HTTP and WebSocket endpoints | `app/main.py` | `/twiml` webhook, `/ws/voice` (Twilio), `/ws/sim` (browser simulator), console, health |
| Conversation Relay session | `app/ws_relay.py` | Reads Twilio's messages, runs one turn at a time, cancels it on barge-in, sends `text` and `end` |
| Dialogue and state machine | `app/agent.py` | Greeting, collecting, read-back, confirmation, ticket, closing |
| Keyword rules | `app/nlu.py` | Reads issue type, site and priority from plain sentences; yes/no and closing intents |
| LLM chain | `app/llm_chain.py`, `app/llm_openai.py` | Tries Meta Muse Spark, fails over to the deterministic tier; circuit breaker; fault injection for demos |
| Tools and storage | `app/tools.py`, `app/db.py` | Runbook lookup, ticket creation (idempotent), mock SMS receipt, SQLite |
| Limits | `app/guards.py` | Daily caps, concurrency, per-visitor and per-number counters, credit check |
| Console | `web/index.html` | Plain HTML and JavaScript, no external requests, no framework |

Twilio does the speech. The server only ever exchanges **text** with Twilio. Speech-to-text and text-to-speech are Conversation Relay providers chosen in the TwiML (`CR_TRANSCRIPTION_PROVIDER`, default Deepgram, and `CR_TTS_PROVIDER`, default ElevenLabs).

## 2. A call, step by step

```mermaid
sequenceDiagram
  autonumber
  participant C as Caller
  participant T as Twilio
  participant S as Server
  participant M as Meta model
  C->>T: dials the demo number
  T->>S: POST /twiml (signed)
  S->>S: check signature, daily limits
  S-->>T: TwiML: ConversationRelay + short-lived token
  T->>S: WebSocket /ws/voice, setup message
  S->>S: check token, create call record
  T->>C: plays greeting (synthetic-data notice)
  C->>T: speaks the fault
  T->>S: prompt (text)
  alt keywords are clear
    S->>S: rules fill issue type, site, priority
  else unclear
    S->>M: short prompt with what is known so far
    M-->>S: record_details tool call or one question
  end
  S-->>T: read-back: "Is that correct?"
  C->>T: "Yes."
  T->>S: prompt (text)
  S->>S: look up runbook, create ticket (one per call)
  S-->>T: reference code, first runbook step
  C->>T: "Goodbye."
  S-->>T: end
```

1. **Webhook.** Twilio posts to `/twiml`. The server validates `X-Twilio-Signature` with the account's Auth Token and the public URL, then checks the daily, per-number and concurrency limits. If a limit is reached it answers with a short spoken message and hangs up.
2. **Handshake.** The TwiML carries a short-lived token (HMAC of the `CallSid`, valid 180 s). The WebSocket `setup` message must carry it, or the connection is closed.
3. **Greeting.** Played by Twilio from `welcomeGreeting`. It says this is a demo with synthetic data.
4. **Collecting.** The agent needs three details: issue type, site, priority. Each caller sentence goes through the keyword rules first; only if the rules cannot read it does a model get involved (see 5).
5. **Confirming.** When all three are known the agent reads them back and waits. Only a clear short "yes" continues; anything else returns to collecting.
6. **Executing.** Runbook lookup, then ticket creation with an idempotency key (`call-<id>`), so a retry cannot create a second ticket. A demo alert for the on-call role is recorded on the console; **no message is sent**.
7. **Closing.** The agent says the reference code digit by digit and the first runbook step, then waits for "goodbye" (or "SMS" or "repeat"). With SMS off, "SMS" only records a mock receipt.

## 3. State machine

```mermaid
stateDiagram-v2
  [*] --> GREETING
  GREETING --> COLLECTING: first caller sentence
  COLLECTING --> CONFIRMING: issue type, site and priority known
  CONFIRMING --> EXECUTING: spoken yes
  CONFIRMING --> COLLECTING: no, a correction, or a longer sentence
  EXECUTING --> CLOSING: ticket created
  CLOSING --> ENDED: goodbye
  COLLECTING --> HANDOFF: caller asks for an operator, or presses 0
  CONFIRMING --> HANDOFF
  CLOSING --> HANDOFF
  HANDOFF --> ENDED
  ENDED --> [*]
```

A time cap (`MAX_CALL_SECONDS`, 180 s) ends any call with a spoken goodbye. Operator transfer is **not available** on the demo line: asking for an operator or pressing 0 gets a spoken explanation and the call ends.

## 4. What the model does and does not do

- The model **only extracts details**. It sees one tool, `record_details`. `create_dispatch_ticket` is not exposed to it, and a call to any other tool counts as a malformed reply and triggers failover.
- Read-back, the yes/no gate, ticket creation and the closing script are code, not model output.
- A ticket exists only after the state machine reaches EXECUTING, which is reachable only from CONFIRMING after an explicit spoken yes. Tests cover this (nothing is filed before the yes).
- Caller speech is treated as untrusted input: the system prompt says so, and tool arguments are validated against a schema (allowed issue types, sites and priorities only).

## 5. LLM chain and failover

`LLM_CHAIN` lists tiers in order. On the public demo it is `meta,deterministic`.

| Tier | What it is | Notes |
|---|---|---|
| meta | Meta Model API, model `muse-spark-1.2`, OpenAI-compatible endpoint | Needs `META_API_KEY`. The `-contributor` variant (which lets Meta train on data) is deliberately not used. |
| deterministic | Keyword extraction plus fixed questions, no model | Always last. Still files tickets, so a call never dead-ends. |

Optional tiers (`gemini`, `local`) exist in the code and are not used on the public demo.

**Rules first.** Clear sentences ("Network outage in Data Hall 2, priority one") are answered by keyword rules in milliseconds, without a model. Very short scraps with no details ("Hello?", "Fine.") are also answered directly with the next question. A model is used when the rules find nothing in a longer sentence.

**Wait notice (v20).** If the model has produced nothing after `WAIT_NOTICE_S` (default 1.5 s, `0` = off), the agent says `WAIT_NOTICE_TEXT` ("One moment.") once in that turn and keeps waiting for the same request. It only fills the silence: the failover limit does not change, and the notice is not counted as the first reply token in the per-turn timing. Not yet tested on a real phone call.

**Failover.** A tier is abandoned when: connection error, HTTP 5xx or 429, no first output within `LLM_FIRST_TOKEN_TIMEOUT_S` (3.5 s since v9), a malformed or disallowed tool call, or an empty reply. A circuit breaker skips a tier for `BREAKER_COOLDOWN_S` (60 s) after 3 consecutive failures. If a failure happens mid-sentence, the next tier continues after a short bridge phrase. The console shows each failover under "Provider events".

## 6. Barge-in

When the caller speaks over the agent, Twilio sends `interrupt` with `utteranceUntilInterrupt`. The server cancels the running turn at once, drops unsent tokens and cuts the stored conversation at what the caller actually heard. Barge-in never changes state. A ticket already in progress is not cancelled, and its result is still announced.

## 7. Guard rails

| Risk | Protection |
|---|---|
| Fake webhook calls | `X-Twilio-Signature` validated on `/twiml` (`VALIDATE_TWILIO_SIGNATURE=true`) |
| Direct WebSocket connections | `setup` must carry the HMAC token issued by `/twiml` for that `CallSid` (180 s) |
| Duplicate tickets | One ticket per call via an idempotency key |
| Model misbehaviour | Single low-risk tool, schema validation, failover on malformed calls |
| Cost and abuse | Daily caps (phone and simulator), per-number and per-visitor limits, length cap per call, concurrency cap, optional credit check |
| Secrets | Environment variables only; `.env.example` has placeholders; gitleaks runs in pre-commit and CI |

The exact limits are in [JUDGES.md](../JUDGES.md#limits-and-what-you-see-when-one-is-reached).

## 8. Data

SQLite tables: `calls` (id, call SID, channel, masked caller number, times, end reason, duration, failover count), `turns` (every caller and agent sentence with timing and provider), `tickets`, `tool_events` (tool name and arguments), `runbooks` (seeded runbook steps and on-call role per issue type and site), `sms_receipts`. What is kept, for how long and who can see it: [PRIVACY.md](../PRIVACY.md).

The runbook content and on-call roles are **synthetic** and seeded at start-up.

## 9. Failure modes

| What breaks | What the caller experiences | Evidence |
|---|---|---|
| Meta slow or down | Caller waits up to the first-token timeout (after `WAIT_NOTICE_S`, 1.5 s, the agent says "One moment." once, since v20), then the deterministic tier takes the turn; call continues | Failover seen live on 11 Dec 2026 (timeout at 5.0 s under v8) and in simulator tests |
| Twilio mishears | Wrong or missing words; rules and the read-back catch most of it | Seen live: "core" heard as "cross" and "call" |
| Render free instance asleep | First request can take about a minute | Documented by Render; seen on the first visit |
| Server restarts | In-memory counters and SQLite contents are lost (no persistent disk) | By design for the demo |
| Daily limit reached | Spoken explanation, pointer to the web simulator | Tests in `tests/test_limits.py` |
| Twilio account out of credit | Phone line declines politely when the balance check is on; simulator keeps working | Balance check **not** yet tested against a live account |

## 10. Known limitations

- End-to-end latency (caller stops speaking until the agent starts) has **not been measured**. The console reports server-side time from receiving the text to sending the first token, which excludes speech recognition, speech synthesis and the network.
- The Meta model is slow compared with the original design target: in six successful live turns the first output arrived after 1.45 to 4.16 s (median about 3.0 s). The rules path is what keeps most turns fast.
- Whether the `end` message cuts off the last spoken sentence on a real call is not yet confirmed. `END_DELAY_PER_CHAR_S` is a guess.
- English only. Malay is not listed among the supported languages in the Twilio documentation the author checked, and was not tested.
- Keyword rules cover common phrasings only; a sentence they misread is caught only by the read-back.
- One server instance, in-memory limits that reset on restart, no persistent storage.
- No penetration test was done.
