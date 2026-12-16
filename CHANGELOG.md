# Changelog

All notable changes to Qubro VoiceOps. Every change bumps `VERSION` by one whole number: v1, v2, v3, ...

## v26 - 2026-12-16

Tools and tests only. The service behaves exactly as v25.

- `tools/submission_check.py`: in a git folder it now checks only the files git tracks (a local, git-ignored `.env` or `key.json` is no longer reported as a failure; a tracked one still is), and it takes the GitHub repository from the git remote (or `--repo owner/name`).
- 3 more tests in `tools/test_submission_check.py` (13 in total).

## v25 - 2026-12-16

Tools and tests only. The service behaves exactly as v24.

- Added `tools/submission_check.py`: a read-only checker for the hackathon rules (licence, README basics, links, phone number, placeholders, secrets, version agreement; with `--online` also GitHub, YouTube and the live service). It prints PASS, FAIL, WARN or MANUAL per item and no score.
- Added `tools/test_submission_check.py` (10 tests, run with `python -m pytest -q tools/test_submission_check.py`). They are kept outside `tests/`, so the service suite is still 116 tests.

## v24 - 2026-12-16

Documentation only. No code change; behaviour is the same as v23.

- Added the demo video link (https://youtu.be/lN6jeq5N9C4) to README and JUDGES.

## v23 - 2026-12-16

Documentation only. No code change; behaviour is the same as v22.

- README and ARCHITECTURE now describe the wait notice added in v20 (`WAIT_NOTICE_S`, `WAIT_NOTICE_TEXT`).

## v22 - 2026-12-16

Documentation only. No code change; behaviour is the same as v21.

- JUDGES.md: removed the table row about the tools used in building the project.

## v21 - 2026-12-16

Documentation only. No code change; behaviour is the same as v20.

- The phone number is written again in README, JUDGES and the user guide, as it was in v18: the repository must let judges call the demo. v19 and v20 had removed it by mistake. The number stays out of the demo video and the public Devpost fields.

## v20 - 2026-12-16

- `META_MODEL` default changed from `muse-spark-1.3` to `muse-spark-1.2` (code, `.env.example`, PRIVACY, ARCHITECTURE, README). The live service already used 1.2. Mac benchmarks, 20 prompts each, one run per sitting: 1.2 median 1,566 ms (14 Dec) and 1,500 ms (15 Dec), p95 2,046 and 2,535 ms; 1.3 median 2,562 ms (14 Dec) and 2,983 ms (15 Dec), p95 4,175 and 4,748 ms. Latency gates (median under 700 ms, p95 under 1,500 ms) still FAIL for both models. Few runs; not proof for every time of day.
- New wait notice: if the model has produced nothing after `WAIT_NOTICE_S` (default 1.5 s, 0 = off), the agent says "One moment." once per turn, and keeps waiting for the same request. The failover limit (3.5 s) is unchanged. The filler is not counted as the first-token time. New event `wait_notice` on the console log. Does not shorten the wait; it only fills the silence.
- 4 new tests (116 pass): wait event sent once and the answer follows; none when the model is quick or the notice is off; failover still at the limit after a notice; end to end through the simulator with a slow model and a filed ticket.

## v19 - 2026-12-15

Documentation only. No code change; behaviour is the same as v18.

- The phone number is no longer written in README, JUDGES or the user guide (the repository is to be public). Judges get the number from the Devpost submission. Older commits still contain the number.
- System documentation and presentation rebuilt as v19 without the number.

## v18 - 2026-12-14

Found on a real call on 14 December (live service on `muse-spark-1.2`): a Meta turn logged `FAILOVER ... no output within 3.5s (waited 5203 ms, cleanup 0 ms)` and the turn took 5,208 ms before the deterministic tier answered, although the limit is 3.5 s. The 5.3 and 5.6 s turns of 13 December look like the same thing. `cleanup 0 ms` shows the extra time was not spent closing the stream afterwards. The time went into cancelling the pending request: `asyncio.wait_for` waits until the cancelled request has finished before it raises. Why that cancellation is slow was not found.

- The first-event limit no longer waits for the cancelled request: the request is cancelled in the background and the next tier starts at the limit. New file `tests/test_first_event.py` (3 tests, including a provider that takes 1 s to finish after it is cancelled); the two timing tests fail on the old code and pass on the new. 112 tests pass.
- Not yet shown on a real call: whether failover turns now take about 3.5 s on the live service.
- Meta benchmark on a Mac, 14 December, one run of 20 prompts each, back to back: `muse-spark-1.2` median 1,566 ms, p95 2,046 ms, max 3,300 ms; `muse-spark-1.3` median 2,562 ms, p95 4,175 ms, max 4,210 ms; tool call 100 percent and no stalls for both. The latency gates still FAIL for both. One run each, so this does not show that 1.2 is always faster. The live service was switched to `muse-spark-1.2` by hand (Render variable `META_MODEL`); the code default stays `muse-spark-1.3`. One Meta call on 1.2 on a real call timed out (the 5,203 ms case above).
- README, JUDGES: results added; 4 real calls on 14 December with the new read-back were in v17.

## v17 - 2026-12-14

Documentation only. No code change; behaviour is the same as v16.

- README, JUDGES: results of four real calls on the live v16 service (14 December, one per priority P1 to P4, short sentences, one caller). The new read-back said "critical, priority one", "high, priority two", "medium, priority three" and "low, priority four"; all four tickets had the right priority. Call 1 had two Meta timeouts at 3.5 s (deterministic tier answered), the others used rules only. The wrong-priority problem is **not** shown to be solved: four calls, short sentences, one caller. A barge-in on the agent's "Got it" appeared on every call.
- System documentation rebuilt as v17.

## v16 - 2026-12-14

Found on real calls (13 and 14 December): twice a mis-heard priority ("one" heard as "two") became a ticket with the wrong priority after the caller said yes to a read-back that said "priority two". The cause of the mis-hearing is not known.

- Read-back now says a word next to the priority number: "I have a critical, priority one, network outage at Data Hall 2. Is that correct?" (P1 critical, P2 high, P3 medium, P4 low). The words sound very different from each other, so a mis-heard number is easier to notice. The caller still says "P1", "priority one" or the word. **Not yet tested on a real call.** New test for the read-back wording; the happy-path test expects the new text.
- `CR_SPEECH_MODEL` default is now `nova-3-general` (it was `flux` in v13 to v15), the model the live service runs since 14 December; Google `telephony` and `flux` stay available through the settings.
- Suggested example sentence for callers (README, JUDGES, USER_GUIDE, console placeholder) is now "Network outage in Data Hall 2, priority one": "switch" and "core switch" were mis-heard often ("fish", "Coke fish"). The real 11 December call transcript in USER_GUIDE is unchanged. The limitation is still documented.
- README, JUDGES: 14 December results added (5 calls on `nova-3-general`, 5 tickets, one wrong priority), model comparison status corrected.
- 109 tests pass.

## v15 - 2026-12-13

Found on real calls on 13 December: the turn after a Meta timeout took 5,644 ms and 5,287 ms before the rules tier spoke, although the limit is 3.5 s (on 12 December such turns took about 3.5 s). The cause is not known.

- Diagnostics only, no change in behaviour: the `failover` event now carries `waited_ms` (time from the start of the attempt until the failure was detected) and `cleanup_ms` (time spent closing the abandoned stream). The console shows both in the Provider events line. The test for failover on timeout, 500 and malformed replies checks that both numbers are present.
- README and JUDGES: results of 13 December added (four real calls on `flux` and Google `telephony`, one mis-heard priority giving a wrong ticket, Meta benchmark repeated on a Mac: median 2,953 ms, p95 3,929 ms). The live service runs Google `telephony` through the Render environment; the code defaults (Deepgram `flux`) are unchanged.
- Four calls do not show that either speech model is better.

## v14 - 2026-12-12

Documentation only. No code change; the behaviour is the same as v13 (Deepgram Flux speech model, still untested on a real call).

- README and JUDGES brought up to date: version, 108 tests, the 3.5 s model time limit, and the speech recognition problems and slow Meta turns seen on real calls on 12 December (small samples, cause not known).
- README: the line saying an outbound-call trigger is off by default is corrected: outbound calling is not implemented; only unused `OUTBOUND_*` settings exist.
- System documentation rebuilt as v14: adds the `CR_*` speech settings and the 12 December observations.
- Rollback of the speech model: set `CR_SPEECH_MODEL` to `nova-3-general` (documented Deepgram default). An empty value is not verified on Render.

## v13 - 2026-12-12

Found on real phone calls from Malaysia to the US number (12 Dec): the speech recogniser mis-heard domain words ("switch" as "fish", "Data Hall" as "Tahoe"), and the agent was cut off repeatedly (many barge-in events). The cause is not yet known (line quality, accent, speaker echo, or the recogniser model). This version only makes the recogniser settings configurable and switches the model; it has not been tested on a real call yet.

- New settings, each sent to Conversation Relay only when set: `CR_SPEECH_MODEL` (now `flux`, Deepgram Flux; empty = provider default `nova-3-general`), `CR_ECHO_PROMPT_FILTERING`, `CR_INTERRUPT_SENSITIVITY`, `CR_IGNORE_BACKCHANNEL`, `CR_SPEECH_TIMEOUT`. Defaults other than the model keep the old behaviour. Roll back the model by setting `CR_SPEECH_MODEL` to `nova-3-general` in the Render environment (an empty value was suggested here first; whether Render accepts an empty value is not verified, see v14).
- Whether `flux` works with this account, language and hints, and whether it improves accuracy, are not verified; compare with the same sentences before and after.
- Tests: the TwiML tests now cover the new attributes.

## v12 - 2026-12-11

- Logo: a voice waveform followed by a check mark, drawn from basic shapes (`docs/logo.svg`). It is inlined in the console header and used as the browser tab icon (a data address inside the page, so the console still makes no outside requests), and shown at the top of the README. A test checks that the console page carries it.

## v11 - 2026-12-11

Documentation only; no code changes (the running behaviour is the same as v10).

- New judge-facing documentation set: `JUDGES.md` (how to try it, rules and criteria with evidence, limits, real versus simulated, numbers measured and not measured), `PRIVACY.md` (written from the code, including that the console is public), `THIRD_PARTY.md` (licences read from package metadata), `docs/ARCHITECTURE.md` (with Mermaid diagrams), `docs/USER_GUIDE.md` (with a real call transcript), `docs/API.md`.
- README: new short top for readers (call number, console address, try it, documentation table); the previous README is kept below as "Detailed notes", with its status updated to what was tested live on 11 December 2026 (five real calls, Render deployment).
- Every statement of a number says what it is and what it is not (for example, the console's per-turn time is server-side, not end-to-end).

## v10 - 2026-12-11

Found on a v9 phone call: the recogniser heard "Hello?" as "Fine.", so the greeting-word rule did not catch it and the turn went to Meta.

- While collecting details, any one or two words that name no issue type, site or priority ("Fine.", "Okay") are answered at once with "Sorry, I didn't catch that." and the next question, without a model call. "Hello", "hi", "hey" and "uh" still get "I am here." Sentences of three words or more still go to the model. Short real answers ("P1", "Block A", "power") are unaffected because the keyword rules find their details first.
- Known gap, not changed: "goodbye" before any details also counts as a scrap here, and gets the same "didn't catch that" as in v8.
- 107 tests pass (2 new; one old test now uses a longer sentence so that it still reaches the model).

## v9 - 2026-12-11

Found on the first real phone calls (11 Dec): a 5 s silence, a repeated confirmation and a missing space.

- A short scrap of speech with no details ("Down.") while the agent waits for yes or no no longer goes to the model. The agent stays in CONFIRMING and says "please say yes if that is correct, or no to change it." Before, the scrap cost a model call (4158 ms in the call) and the agent asked for confirmation a second time. Longer corrections still go on to collecting.
- "Hello?" (or "uh", "hi") while collecting is answered at once with "I am here." and the next question, without a model call. In the v8 call this turn waited the full 5 s for Meta, then failed over.
- A space is now kept between model text and the read-back (was "P1.I have").
- `LLM_FIRST_TOKEN_TIMEOUT_S` default 5 to 3.5. This is a trade-off, not a measured optimum: in the v5 benchmark p95 was 3.9 s, so some Meta replies will now fail over to the deterministic tier. Raise it on the host if failovers are too frequent. Render keeps its own copy of the value: change it in the service Environment tab too.
- Not changed: speech recogniser mishearing ("core" as "cross" or "call"). Whether Conversation Relay accepts word hints is [VERIFY] and has not been checked.
- 105 tests pass (4 new: scrap while confirming, longer correction still collected, "Hello?" without model, space before read-back).

## v8 - 2026-12-10

- Fairer limits. The all-visitors simulator limit `SIM_DAILY_CAP` (default 30) is now a backstop of 100, and each visitor also has `SIM_PER_IP_DAILY_CAP` (default 5 per UTC day). One visitor using their allowance no longer blocks everyone else.
- Phone: `PHONE_PER_NUMBER_DAILY_CAP` (default 3 per caller number per UTC day) on top of `DAILY_CALL_CAP` (10 for everyone). The caller's number is checked from the Twilio request; hidden or odd numbers are not limited per number.
- The per-visitor and per-number counters are kept in memory only: no address or number is written to the database or the log. They start again from zero on restart.
- Reading the visitor's address behind a proxy: `TRUSTED_PROXY_HOPS` (default 0) takes the entry the trusted proxy added to `X-Forwarded-For`, so a faked first entry does not count. Addresses that cannot tell visitors apart (private, loopback) are not limited per visitor, and IPv6 counts per /64.
- `GET /api/whoami` shows the caller their own address as the server reads it, to choose `TRUSTED_PROXY_HOPS` after deploying. The existing token and fault rate limits use the same address reading.
- `render.yaml`: `SIM_PER_IP_DAILY_CAP` starts at 0 (off) until `TRUSTED_PROXY_HOPS` is verified on the live service; new defaults for the other limits.
- README: limits table, "Per-visitor limits", privacy note. 101 tests pass on Python 3.11 (17 new).

## v7 - 2026-12-10

- Web simulator has its own daily limit, `SIM_DAILY_CAP` (default 30 per UTC day, `0` turns it off). Simulator calls use paid model tokens and were not limited by the day before. When a limit is reached the console now shows why (`limit` message) instead of closing silently; this also covers "busy". Phone calls and simulator calls are counted separately.
- Default limits changed: `DAILY_CALL_CAP` 40 to 10, `MAX_CALL_SECONDS` 240 to 180. Both are settings and can be raised on the host.
- `/health` also answers HEAD, for uptime monitors that use it.
- `render.yaml` added (Render Blueprint, no secrets; keys are typed in the Render dashboard). Python is pinned to 3.11.9. Not yet tried on a real Render service.
- README: "Limits, and testing instructions for judges", "Deploy on Render" and hosting notes.
- `owner/run.sh` sets `SIM_DAILY_CAP=1000` for local testing.
- 84 tests (4 new, 1 changed) pass on Python 3.11.

## v6 - 2026-12-09

- `LLM_FIRST_TOKEN_TIMEOUT_S` default raised from 2.5 to 5: in the v5 benchmark (Mac, 20 prompts, one run) 10 of 20 Meta requests took over 2.5 s to send data. The same run: first useful output median 2627 ms, p95 3864 ms, valid and correct tool call 100 percent.
- Console: details from the previous call are cleared when a new call starts; the phone pill no longer says "live" without a configured number (`/health` adds `phone_configured`).

## v5 - 2026-12-09

- Rules first (`RULES_FIRST=true`): clear reports are handled by keyword rules without a model call.
- Prompt and tool description now map priority words (critical, high, medium, low) and describe each issue type.
- Benchmark shows progress, time to first data against the failover limit, and what the model sent on missed prompts.
- First live Meta benchmark, on v4, from a Mac, 20 prompts, one run: first useful output median 3048 ms, p95 4049 ms; valid and correct tool call 72 percent. The v5 prompt change is not yet measured.

## v4 - 2026-12-09

- Keys can be kept in `owner/key.json`. Priority: environment variable, then `owner/key.json`, then `.env`. Empty environment variables are ignored. `KEY_FILE` changes the path or, if empty, turns the file off.
- `owner/` and `*key*.json` are git-ignored and excluded from the Docker build; `.DS_Store` is ignored.
- Tests no longer read real keys from the key file or the shell.

## v3 - 2026-12-08

- New `meta` tier: Meta Model API, `muse-spark-1.3`, `reasoning_effort=minimal`, `max_completion_tokens`. Not yet tested against the live API.
- Default `LLM_CHAIN` is `meta,local,deterministic`. Gemini stays available as an optional tier.
- `tools/bench_llm.py --tier meta`.

## v2 - 2026-12-08

- Persona changed to a field IT technician. Issue types: network outage, server down, power/UPS, CCTV offline, access control, cooling. Sites: Block A, B, C, Data Hall 1, 2. Priority P1 to P4. Greeting, questions, read-back, closing, console labels, speech hints, benchmark prompts and tests updated. Tool and field names are unchanged.
- Synthetic runbooks replace SOPs; an on-call engineer role replaces "units". The on-call alert is a console record only. Table `sop_zones` is replaced by `runbooks`.
- Keyword rules no longer fill slots from "server room", "high temperature", "block a port" or negated mentions ("not Block A"); handoff needs an explicit request, so "operator workstation" does not end the call.
- Default `LLM_CHAIN` is `gemini,local,deterministic`.
- Gemini tier: `reasoning_effort=low`, separate `GEMINI_MAX_TOKENS` (1024), no `temperature`. An empty model reply now triggers failover. `LOCAL_REASONING_EFFORT` added.
- Protected fault injection: `POST /api/fault` and console controls, enabled by `FAULT_ADMIN_TOKEN`, with expiry and breaker reset.
- README: local model on a Mac M1 8 GB; failure demonstration.
- Fixed: `python-multipart` was missing, so `/twiml` failed on a clean install.
- Fixed: `openai` pinned below 3 (3.x rejects the HTTP client settings used and the app did not start).
- Fixed: console could erase the greeting and did not scroll to the latest reply; closing a simulator call logged a traceback.

## v1 - 2026-12-07

Initial foundation (Week 1 repo). No performance numbers have been measured yet; all latency figures in the docs are design targets.

- Repository scaffold under AGPL-3.0-only.
- FastAPI orchestrator with a Twilio Conversation Relay WebSocket handler (`setup`, `prompt`, `interrupt`, `dtmf`, `error`), TwiML webhook with `X-Twilio-Signature` validation, per-call signed WebSocket token, `/health`, `/api/feed` (SSE), `/api/token`.
- Call state machine: GREETING, COLLECTING, CONFIRMING, EXECUTING, CLOSING, HANDOFF/END. Tickets are created only after verbal confirmation, with a per-call idempotency key.
- LLM chain (`local`, `gemini`, `deterministic`) with per-tier circuit breaker, first-token timeout, malformed tool-call detection and fault injection hooks. Local and Gemini tiers share one OpenAI-compatible provider.
- Barge-in: cancel the in-flight turn and truncate history at `utteranceUntilInterrupt`.
- SQLite storage (`calls`, `turns`, `tickets`, `tool_events`, `sms_receipts`, `sop_zones`) with synthetic SOP data.
- Operations console with live feed and a simulator mode that needs no Twilio.
- `tools/bench_llm.py` benchmark harness, simulator-driven test suite, Dockerfile, CI, gitleaks config.
- Muse Spark dropped from the design; no `llm_muse.py`.
