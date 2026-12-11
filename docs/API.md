# API reference

All endpoints belong to the one FastAPI service (`app/main.py`). There is no login: the endpoints below that are public are listed as such.

## HTTP

| Method and path | Who calls it | What it does |
|---|---|---|
| `GET` or `HEAD /health` | Uptime monitors, anyone | `{"status","version","active_calls","simulator_mode","chain","tickets","phone_configured","fault_api","faults"}`. `chain` shows each LLM tier's breaker state (`closed`, `open`, `always-on`). `phone_configured` is a boolean only; no number or key is shown. |
| `GET /` | Browsers | The console (`web/index.html`) |
| `GET /api/tickets` | Console, anyone | The 20 newest tickets, every column of the `tickets` table (reference code, issue type, site, priority, summary, time and internal ids) |
| `GET /api/feed` | Console, anyone | Server-sent events: live call events, preceded by a replay of the last 300 events held in memory |
| `GET /api/whoami` | Owner, once after deploying | Shows the visitor their own address as the server reads it (for choosing `TRUSTED_PROXY_HOPS`); rate limited |
| `GET /api/token` | Browser softphone (not enabled) | Issues a 5-minute Twilio access token when `TWILIO_API_KEY_SID`, `TWILIO_API_KEY_SECRET` and `TWILIO_TWIML_APP_SID` are set. Not configured on the live service; returns 503 `softphone_unavailable`. |
| `POST /api/fault` | Owner (demo recording only) | Makes an LLM tier fail on purpose. **Disabled (404) unless `FAULT_ADMIN_TOKEN` is set**; needs header `X-Admin-Token`; affects every call and expires after 120 s. |
| `POST /twiml` | Twilio only | The voice webhook. Requires a valid `X-Twilio-Signature`. Returns TwiML with `<Connect><ConversationRelay>` or a short `<Say>` plus `<Hangup>` when a limit applies. |

## WebSockets

### `/ws/voice` (Twilio Conversation Relay)

Messages **from Twilio** that the server handles:

| `type` | Fields used | Meaning |
|---|---|---|
| `setup` | `callSid`, `from`, `customParameters.wsToken` | Start of the call. The token must verify, or the socket is closed with code 1008. Nothing else is accepted before a valid `setup`. |
| `prompt` | `voicePrompt`, `last` | What the caller said, as text. Only final prompts (`last: true`) start a turn. |
| `interrupt` | `utteranceUntilInterrupt` | The caller spoke over the agent. See [barge-in](ARCHITECTURE.md#6-barge-in). |
| `dtmf` | `digit` | A key press. `0` ends the call with the operator-unavailable message. |
| `error` | `description` | Twilio reports a problem; the call is ended. |

Messages **sent to Twilio**:

| `type` | Fields | Meaning |
|---|---|---|
| `text` | `token`, `last` | Text for Twilio to speak. Tokens are streamed (`last: false`) and closed with `last: true`. |
| `end` | optional `handoffData` (JSON string) | Hang up. On the phone channel the server first waits a short, length-based delay so the last sentence can be spoken. |

The socket closes with 1013 when the server already has the maximum number of concurrent calls.

### `/ws/sim` (browser simulator)

The same protocol, with no telephony. The server sends the greeting itself as a `text` message. When a simulator limit is reached the server sends `{"type":"limit","reason","message"}` and closes with 1013. Reasons: `daily_cap`, `ip_cap`, `busy`.

## Events on `/api/feed`

Each event is JSON with `seq`, `ts` and `type`. The types: `call_started`, `call_ended`, `call_rejected`, `transcript`, `state`, `slots`, `provider`, `failover`, `tier_skipped`, `tool`, `ticket`, `oncall`, `sms`, `turn`, `interrupt`, `dtmf`, `twilio_error`, `fault`. Caller numbers appear only masked (first three and last two characters).

## Configuration

Settings are read from environment variables (see `.env.example` for every name and its placeholder). Secrets are never in the repository.
