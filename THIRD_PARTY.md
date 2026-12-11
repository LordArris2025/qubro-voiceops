# Third-party software and services

This project's own code is licensed AGPL-3.0-only (see `LICENSE`). It depends on the open-source packages below, installed from PyPI at build time and **not** copied into this repository. Versions and licences were read from the installed package metadata on 11 December 2026; check each package for its current licence.

| Package | Version checked | Licence (from package metadata) | Used for |
|---|---|---|---|
| fastapi | 0.167.0 | MIT | HTTP and WebSocket server |
| uvicorn | 0.54.0 | BSD-3-Clause | ASGI server |
| pydantic | 2.13.5 | MIT | Validating tool arguments |
| pydantic-settings | 2.16.4 | MIT | Reading settings from environment variables |
| aiosqlite | 0.22.1 | MIT | SQLite access |
| openai | 2.54.0 | Apache-2.0 | OpenAI-compatible client, used for the Meta Model API |
| httpx | 0.29.0 | BSD-3-Clause | HTTP client (balance check) |
| twilio | 9.14.0 | MIT | Request signature validation, access tokens |
| python-multipart | 0.0.32 | Apache-2.0 | Reading the form body of the Twilio webhook |

Development only: pytest and pytest-asyncio (see `requirements-dev.txt`), and gitleaks for secret scanning (pre-commit hook and CI).

## Services

| Service | Role | Terms |
|---|---|---|
| Twilio Voice and Conversation Relay | Phone number, speech-to-text and text-to-speech | Twilio's terms; the speech providers are chosen in the TwiML |
| Meta Model API (Muse Spark) | Language model for unclear reports | Meta's terms. The `-contributor` variant is not used |
| Render | Hosting | Render's terms |

No model weights, audio or fonts are included in this repository. The logo (`docs/logo.svg`, also inlined in the console) was drawn for this project from basic shapes and is covered by the same licence as the code. The console uses no external assets.
