# User guide

Qubro VoiceOps is a demo phone line for reporting an IT fault by voice. You do not need an account, a login or any software.

## 1. Two ways to try it

| | Phone | Web simulator |
|---|---|---|
| How | Call the **US number given in the Devpost submission** | Open https://qubro-voiceops.onrender.com and press **Start simulator call** |
| You talk by | Speaking | Typing what the caller would say |
| Speech recognition and voice | Twilio's (real) | None (text only) |
| Cost to you | Your carrier's rate for calling the US from where you are | None |
| Limits | 3 calls per number per day, 10 per day for everyone, 3 minutes per call | See [JUDGES.md](../JUDGES.md#limits-and-what-you-see-when-one-is-reached) |

The web simulator runs the **same agent over the same protocol** that Twilio uses, so it shows the same behaviour without telephony.

**First visit:** the server runs on a free hosting plan that goes to sleep when idle. The first page load or call after a quiet period can take up to about a minute. Open the console page first and wait for it to appear before you dial.

## 2. What to say

The agent needs three things: the **issue type**, the **site** and the **priority**. You can give them in one sentence or one at a time.

| Detail | Say something like | Understood values |
|---|---|---|
| Issue type | "switch down", "network outage", "server down", "power failure", "CCTV offline", "door access problem", "cooling" | network outage, server down, power/UPS, CCTV offline, access control, cooling |
| Site | "Data Hall 2", "Block A" | Block A, Block B, Block C, Data Hall 1, Data Hall 2 |
| Priority | "priority one", "P1", "critical" | P1 (most urgent) to P4 |

A good first sentence: **"Network outage in Data Hall 2, priority one."** (Short, common words work best on a phone line: "switch" has often been mis-heard, see the README.)

Tip for the phone: speak the whole sentence without a long pause. The speech recogniser sometimes splits a sentence at a pause, and it sometimes mishears a word (for example "core" has been heard as "cross" and "call"). The agent reads everything back, so you can correct it.

## 3. A real call

This is a call made on 11 December 2026 (the reference code is different every time):

| Who | Said |
|---|---|
| Agent (greeting, played by Twilio) | "Hello, this is the Qubro VoiceOps demo line. This is a demonstration with synthetic data, not a real emergency service. Please tell me the issue type, the site, and the priority." |
| Caller | "Switch down in Data Hall 2." |
| Agent | "Got it. What priority is it: P1, P2, P3 or P4?" |
| Caller | "Priority 1." |
| Agent | "I have a priority one network outage at Data Hall 2. Is that correct?" |
| Caller | "Yes." |
| Agent | "Ticket filed. Your reference code is Q V, 1 2 0 6. The on-call network engineer has been notified in this demo. First step: Check the upstream link and the switch power. Say SMS for a receipt, or say goodbye." |
| Caller | "Goodbye." |
| Agent | "Thank you. This was a demo. Goodbye." |

Things worth trying:

- **Correct it.** After the read-back say "no" or "actually, Block B". The agent goes back and fixes it.
- **Interrupt it.** Start talking while the agent is speaking. It stops and listens.
- **Ask for a person.** Say "operator" or press 0. The demo line has no operator, so the agent says so and ends the call.
- **After the ticket,** say "repeat" to hear the code again, or "SMS" to see a mock receipt on the console (no text message is sent).

## 4. The console

Open https://qubro-voiceops.onrender.com while a call is running to watch it live:

- **Live transcript** with the three details filling in as they are understood.
- **Per-turn latency:** server-side time from receiving the caller's text to sending the first reply token, and which provider answered (`rules`, `meta`, `deterministic` or `static`). This is **not** end-to-end latency: it leaves out speech recognition, speech synthesis and the network.
- **Tool calls and tickets:** the ticket table and the log of tool calls, including the demo on-call alert (recorded here only; nothing is sent).
- **Provider events:** which tier answered, and any failover (for example "FAILOVER from meta: timeout").

The console is public and shows every call on the server, including other people's. Do not say or type personal information. See [PRIVACY.md](../PRIVACY.md).

## 5. When something goes wrong

| What you see or hear | What it means |
|---|---|
| The page or the call is slow the first time | The free host was asleep. Wait up to a minute and try again. |
| "This demo line is paused. Please use the web simulator." | Phone calls are switched off (owner setting, or Twilio credit is low). The simulator still works. |
| "The demo line has reached its daily limit." | The 10 phone calls for the day are used. The count restarts at 00:00 UTC (08:00 in Malaysia). Use the simulator. |
| "This number has reached its daily limit." | Your number made its 3 calls for the day. |
| "The demo line is busy." | Two calls are already running. Try again in a minute. |
| "Sorry, I didn't catch that." | The agent heard too little to find a detail. Say the issue type, site and priority again. |
| "We have reached the time limit for this demo call." | A call lasts at most 3 minutes. |
| The agent seems to wait a few seconds | The language model is slow on some turns (1.5 to 4 s measured). If it takes longer than 3.5 s the agent switches to its built-in rules. |

This is a demonstration with synthetic data. It is not an emergency service. Do not use it to report a real fault.
