# Privacy note

Qubro VoiceOps is a hackathon demo. This note says what it handles, written from the code in this repository. It is not a legal document, and the demo is for synthetic reports only: **please do not say or type real personal information, real company data or a real emergency.**

## What the system handles

| Data | Where it goes | Kept? |
|---|---|---|
| **Your voice (phone calls)** | Twilio converts it to text using the speech-to-text provider set in the TwiML (`CR_TRANSCRIPTION_PROVIDER`, default Deepgram) and speaks the agent's reply with the text-to-speech provider (`CR_TTS_PROVIDER`, default ElevenLabs) | **Our server never receives audio, and does not record it.** The TwiML has no recording setting. Twilio and its providers handle audio under their own terms; Twilio keeps its own call records (such as caller number and call time) for the account owner |
| **What you said, as text** | Received by our server; stored in the SQLite `turns` table; shown on the live console (see below) | Until the server restarts or is redeployed. No persistent disk is configured. There is no automatic deletion job |
| **What the agent said, as text** | Same as above | Same as above |
| **Text sent to the language model** | When the keyword rules cannot read a sentence, the recent conversation (up to 8 messages), the details found so far and the system prompt are sent to Meta's model API (`muse-spark-1.2`) | Meta's own terms apply; the author has not reviewed Meta's data retention terms and does not claim a retention period. The variant that lets Meta train on prompts (`-contributor`) is deliberately not used |
| **Your phone number (phone calls)** | Sent by Twilio in the webhook | Stored **masked only** (first three and last two characters, for example `+14*******34`) in the database and shown masked on the console. The full number is kept **in memory only**, as the key for the "3 calls per number per day" limit, and is gone on restart or when the UTC day changes. If SMS were switched on (it is off), the number would be used to send one receipt. |
| **Your network address (web simulator)** | Seen by the server | Used only as an in-memory key for the per-visitor daily limit (IPv6 grouped by /64). Never written to the database or the log. The limit is currently switched off on the live service (`SIM_PER_IP_DAILY_CAP=0`) until the proxy check is done |
| **Tickets** | Created from what you confirmed (issue type, site, priority, a short summary) | Until restart or redeploy |

## The console is public

Anyone who opens the service address can watch **all calls live**: transcripts of what callers and the agent say, the tickets, tool calls and provider events. There is no login. A newly opened console also replays the last 300 events held in memory. Caller numbers appear masked. This is deliberate (judges can see the agent working), and it is the reason for the warning at the top: whatever you say or type may be seen by someone else.

## What the system does not do

- No account, login, name, e-mail or location is asked for.
- No cookies, no browser storage, no analytics, no advertising, no tracking. The console page makes requests only to its own server, and loads no outside scripts, fonts or images.
- Audio is not recorded or stored by this application.
- Nothing is sold or shared for advertising or profiling.
- No attempt is made to identify callers. The masked number is stored only to show that calls came from different places.

## What other companies keep

The hosting provider (Render), Twilio and the speech providers keep their own logs, which can include network addresses, call times and numbers. The author does not use them for anything else and does not control their retention.

## Deleting something

Everything held by this application disappears when the server restarts. To ask for earlier data to be removed sooner, or for questions, contact the author through the Devpost project page or by opening an issue in the GitHub repository.
