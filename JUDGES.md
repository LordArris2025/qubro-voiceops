# Qubro VoiceOps: one page for judges and reviewers

<!-- VERIFY before submission: criteria names and rule wording against the official rules page. -->

| | |
|---|---|
| Phone number to call | **Given in the Devpost submission** (a US number; not published in this repository) |
| Web simulator and live console | https://qubro-voiceops.onrender.com |
| Demo video | Not recorded yet. The link will be added here and in the Devpost submission. |
| Source code and licence | This repository, AGPL-3.0-only (`LICENSE`) |
| Hackathon and track | Twilio Voice AI Hackathon, Track 1: The Voice AI Agent |
| Status of this page | Written against version 16, 14 December 2026 |

Qubro VoiceOps is a phone line for reporting an IT fault by voice. A technician with busy hands calls, says what is wrong in plain speech ("Network outage in Data Hall 2, priority one"), and the agent extracts the issue type, site and priority, reads them back, and files a ticket **only after a spoken "yes"**. It then says a reference code and the first runbook step, and records a demo alert for the on-call engineer. All sites, runbooks and engineers are synthetic, and the agent says so at the start of each call.

## Try it in 30 seconds

1. **Open the console first:** https://qubro-voiceops.onrender.com . The server runs on a free hosting plan that sleeps when idle, so the first load can take up to a minute.
2. **Either call the number given in the Devpost submission** and say: *"Network outage in Data Hall 2, priority one."* (These words were recognised best on our test calls; other wording works too, but the word "switch" has often been mis-heard.) Then, when asked "Is that correct?", say *"Yes."* Then say *"Goodbye."* **Or** press **Start simulator call** on the console and type the same sentences (no telephony, no cost to you).
3. Watch the console: live transcript, the three details filling in, the ticket, and which provider answered each turn.

More to try: say "no" at the read-back to correct a detail, speak over the agent to interrupt it, say "operator" (the demo line has none, and says so). Full walkthrough with a real call transcript: [docs/USER_GUIDE.md](docs/USER_GUIDE.md).

Calling a US number from another country uses your own carrier's international rate. The web simulator has no call charge.

## The rules, and where the evidence is

Status is as of 14 December 2026. "Pending" means not done yet.

| Requirement | Status | Evidence |
|---|---|---|
| Voice AI agent built on Twilio Voice and Conversation Relay | Done | `app/twiml.py` builds the `<ConversationRelay>` TwiML; `app/ws_relay.py` handles the protocol. Real phone calls were made on 11 and 12 December 2026 (first set: 5 calls, 4 tickets filed; more calls on 12 December, see "Numbers we measured") |
| A phone number judges can dial, listed in the submission | Number bought and working; listing in the Devpost submission **pending** | given in the submission only |
| Free to use and unrestricted for judges until the judging period ends | Working, with stated usage limits (below); paid hosting from submission to 16 February **planned, not done** | [Limits](#limits-and-what-you-see-when-one-is-reached) |
| Public repository with an open-source licence | AGPL-3.0-only, `LICENSE` present. The repository is kept private during development and is made public before submission after the history is reviewed and scanned for secrets (**pending**) | `LICENSE`, `.github/workflows/ci.yml` (tests and gitleaks on every push) |
| No secrets in the code | Done | Environment variables only; `.env.example` has placeholders; gitleaks in pre-commit and CI |
| Description in English | Done | [README.md](README.md) |
| Demo video under 3 minutes | **Pending** | Script not yet recorded |
| Use of AI tools in building the project | The author used an AI assistant while writing the code. A question to the organisers about how to describe this in the submission is **open** | Will be stated in the submission text |

## The judging criteria, and where to look

These are the five criteria as the author reads them from the official rules. Each row says honestly where the project is weaker.

| Criterion | What we did | Where to look | Honest limits |
|---|---|---|---|
| **Technological implementation** | Real Conversation Relay integration: signed webhook, per-call WebSocket token, barge-in that cancels the running turn and cuts the history at what was heard, a state machine with a spoken-yes gate before any ticket, an idempotency key (one ticket per call), a model chain that fails over to a no-model tier, a circuit breaker, and fault injection to demonstrate it | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), `tests/` (109 tests pass), the live console | End-to-end latency is **not measured**. The language model is slow (see numbers below), so most turns are answered by keyword rules instead. Whether `end` cuts the last spoken sentence is not yet confirmed |
| **Design** | Short spoken turns, a read-back before acting, correction at any time, a polite spoken message at every limit, a console that shows what the agent is doing | [docs/USER_GUIDE.md](docs/USER_GUIDE.md) | Voice quality and speech recognition come from Twilio's providers, not from this project. On real calls from Malaysia, domain words were often misheard ("Data Hall 2" as "the Tahoe 2", "P1" as "T write t 1", "core" as "cross") and the agent was cut off by barge-in many times; the cause is not known. On 13 December one priority was mis-heard ("one" as "two") and a ticket was filed with the wrong priority after the caller said "yes" to the read-back: the read-back protects only if the caller listens to it. Three speech models (Deepgram `flux`, Google `telephony`, Deepgram `nova-3-general`) were each tried on a handful of calls without a clear winner; the live service runs `nova-3-general`. English only |
| **Potential impact** | A technician who cannot type can still get a complete, confirmed ticket with a reference code and a first step | README, "The problem" | No real users. Impact is argued from the author's experience in operations centres, not measured |
| **Quality of the idea** | Hands-busy field reporting into a structured ticket, with a deliberately narrow, checkable agent (it can only file one kind of ticket, and only after "yes") | README | IT intake bots exist. The difference claimed is the narrow scope and the safety gate, not novelty of the category. This is the weakest criterion |
| **Presentation** | Public documentation set, live console, number and simulator for judges | This page, README, `docs/` | The video is not recorded yet |

## Limits, and what you see when one is reached

The project is free and needs no login. To keep cost and abuse bounded the server applies these limits. They are settings on the host and can be raised if a judge is blocked.

| Limit | Value on the live service | What you see or hear |
|---|---|---|
| Phone calls per caller number per UTC day | 3 | "This number has reached its daily limit on the demo line. Please try again tomorrow or use the web simulator." |
| Phone calls per UTC day, everyone together | 10 | "The demo line has reached its daily limit. Please use the web simulator." |
| Web simulator calls per UTC day, everyone together | 100 | The console explains that the simulator has reached its limit |
| Web simulator calls per visitor per day | **Off** on the live service for now (the check that makes it safe behind Render's proxy has not been done) | n/a |
| Length of one call | 180 seconds | "We have reached the time limit for this demo call. Goodbye." |
| Calls at the same time | 2 | "The demo line is busy. Please try again shortly." |

The UTC day starts at 00:00 UTC: 08:00 in Malaysia, 16:00 the previous day in US Pacific time. Counters reset when the server restarts. If a limit blocks you during the judging period, please say so in the Devpost comments.

## What is real and what is simulated

| Real | Simulated or mocked |
|---|---|
| The phone number, Twilio's speech recognition and voice, the agent's logic, the ticket and its reference code, the language model calls | All sites, runbook steps and on-call engineers (synthetic data). The on-call alert is only recorded on the console: **no message is sent**. SMS receipts are mock (SMS is off). The tickets are not connected to any real ticket system |

## Numbers we measured

Everything here comes from real runs on 11, 12, 13 and 14 December 2026 unless stated. The samples are small.

| What | Result | Conditions |
|---|---|---|
| Real phone calls | First set: 5 calls from one Malaysian mobile number to the US number; 4 reached a ticket, 1 was hung up early. On 12 December: at least 5 more calls; one recorded call reached a ticket, two later calls did not (one ended by caller hang-up at 97.9 s) | One caller, one network, two days. Speech recognition errors and many barge-in events were seen (see Design above) |
| Server-side time from receiving the caller's text to sending the first reply token, rules path | 1.6 to 39 ms | From the console's per-turn table. **Not end-to-end latency**: excludes speech recognition, speech synthesis and the network |
| Meta model, time to first output, successful turns | 1.45 to 4.16 s, median about 3.0 s (6 turns) | Live service on Render, region Oregon. Two further turns hit the 5 s time limit under version 8 and failed over. On 12 December (limit now 3.5 s): two failovers on timeout were logged (13:38:54 and 13:42:07 Malaysia time), Meta first-event times in one call were 1,808 and 3,128 ms, and two further 3.5 s turns on the rules tier look like timeouts (inferred, no failover event seen). Each timeout means about 3.5 s of silence on the phone. Small sample |
| Meta model benchmark | First useful output median 2,627 ms, p95 3,864 ms; correct tool call 100 percent | 9 December 2026, from a Mac, 20 prompts written by the project, one run each |
| Meta model benchmark, 14 December, two models | `muse-spark-1.2`: median 1,566 ms, p95 2,046 ms, max 3,300 ms. `muse-spark-1.3`: median 2,562 ms, p95 4,175 ms, max 4,210 ms. Tool call 100 percent, no stalls, both | From a Mac, same 20 prompts, one run each, back to back. Latency gates FAIL for both. One run each: not proof that 1.2 is always faster. The live service runs `muse-spark-1.2` (Render variable `META_MODEL`); the code default is 1.2 since v20. A second 1.2 run on 15 December: median 1,500 ms, p95 2,535 ms, max 2,797 ms, 0 of 20 over the 3.5 s limit |
| Failover turn that overran the limit, 14 December | One live Meta call (on `muse-spark-1.2`) hit the 3.5 s limit and the turn took 5,208 ms (waited 5203 ms, cleanup 0 ms) | The extra 1.7 s was spent cancelling the pending request (asyncio `wait_for`), not closing the stream. v18 starts the next tier at the limit; not yet shown on a real call |
| Meta model benchmark, repeated | Median 2,953 ms, p95 3,929 ms, correct tool call 100 percent, slowest first data 5,098 ms | 13 December 2026, from a Mac, same 20 prompts, one run. Targets (700 ms and 1,500 ms) are not met |
| Real phone calls, 14 December, v16 | 4 calls on the live service (v16), Deepgram `nova-3-general`, speakerphone, one caller, one short sentence per priority: 4 tickets (QV-3204 network outage Data Hall 2 P1; QV-5608 cooling Data Hall 2 P2; QV-2701 CCTV offline Block B P3; QV-7473 access control Block A P4), all with the right fields and priority. The read-back said "critical, priority one", "high, priority two", "medium, priority three", "low, priority four". Calls 2 to 4 had no model calls and no failovers; call 1 had two Meta timeouts at 3.5 s (the deterministic tier answered) | Four calls, one caller, short sentences, so this does not show the wrong-priority problem is solved. A barge-in on the agent's "Got it" was logged on every call without changing the result |
| Real phone calls, 14 December (early, v15) | 5 calls (v15), Deepgram `nova-3-general`, speakerphone, one caller: 5 tickets. Plain sentences: 3 of 3 fully right. Sentences with "core switch": mis-heard ("Coke fish", "Gotta hold 2", "the Tahoe 2"); one needed about seven turns, one filed **P2 although the caller says he said "priority one"** | Small sample, distance from the phone not recorded. Short one-detail answers were always heard correctly. v16 changes the read-back to "a critical, priority one, ..." / "a high, priority two, ..." so a mis-heard number is easier to notice; tested afterwards on four calls (next row above) |
| Real phone calls, 13 December | 4 calls (v14), speakerphone, one caller. Deepgram `flux`: 1 ticket, 1 no ticket ("server down" heard as "fiber down", "Double down"). Google `telephony` (set in the Render environment): 2 tickets, one with a **wrong priority** (P2 filed, the caller says he said "priority one") | Four calls cannot show that one speech model is better. Two failover turns took 5.3 and 5.6 s (limit 3.5 s), cause not known; v15 logs timing to find it |
| Automated tests | 116 pass | `python -m pytest -q` (Python 3.13 in the author's sandbox; CI uses 3.11) |

**Not measured:** end-to-end response delay as heard on the phone, voice quality, whether the Deepgram Flux speech model (v13) or any other speech setting improves recognition, Twilio cost per call, behaviour under several simultaneous callers, long-running stability, frame or CPU load.

## Safety design

- The model only extracts details. It cannot create a ticket: that tool is not exposed to it, and any other tool call is treated as an error.
- Nothing is filed without an explicit spoken yes after a read-back.
- Caller speech is untrusted input; tool arguments are validated against a schema.
- Webhook signature and per-call token are checked; secrets are only in environment variables.
- A failing model never ends the call: the deterministic tier takes over.

## More

[README.md](README.md) · [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · [docs/USER_GUIDE.md](docs/USER_GUIDE.md) · [docs/API.md](docs/API.md) · [PRIVACY.md](PRIVACY.md) · [THIRD_PARTY.md](THIRD_PARTY.md) · [CHANGELOG.md](CHANGELOG.md)
