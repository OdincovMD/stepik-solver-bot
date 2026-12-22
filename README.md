# Stepik Solver Bot

[Русский](README.ru.md) · [Setup](docs/getting-started.md) · [Operations](docs/operations.md) · [Architecture](docs/architecture.md)

Optional [Cloudflare-first quota failover to Groq](docs/model-routing.md) with private keys and Telegram model notifications.

A small Python CLI that audits **your own Stepik courses**, asks a language model
for answers, and counts only newly solved steps confirmed by Stepik as
`correct`, `score=1`, with passed progress.

The default goal is **25 new correct steps per UTC day**. The recommended profile
is `choice` (single and multiple choice). Groq runs the model remotely; no GPU,
local model download, Raspberry Pi, VPN or public web server is required.

## Bring your own credentials

Every installation uses its owner's:

- Stepik OAuth application: Client ID and Client Secret, plus the expected Stepik user ID.
- Groq API key with access to `openai/gpt-oss-120b`.

There is no shared key, account, proxy or hosted backend. Questions and answer
options are sent to Groq; Stepik OAuth credentials stay on your machine.
The project neither supplies model access nor guarantees that every task can be solved.

## Quick start

Python **3.11+**, a POSIX system (Linux recommended), and `venv` are required.
Systemd is optional and used only for the daily schedule on Linux.

```bash
git clone https://github.com/OdincovMD/stepik-solver-bot.git
cd stepik-solver-bot
python3 -m venv .venv
.venv/bin/python -m pip install .
.venv/bin/stepik-solver setup
```

The interactive wizard hides credential input, checks the Stepik identity and
Groq access, and creates private files under `~/.config/stepik-daily-bot/`.
Existing configuration is preserved. Setup creates no Stepik attempts or answers
and does not enable a timer.

Start with a **read-only** audit of one of your enrolled courses. Replace `COURSE_ID`
with its numeric ID:

```bash
.venv/bin/stepik-solver bot --check-account
.venv/bin/stepik-solver bot --dry-run --course-id COURSE_ID --task-type choice
```

Candidates are potential tasks, not proven solutions. Follow the
[staged first-run guide](docs/getting-started.md) for a one-answer canary, manual
verification, a three-answer trial, and explicit daily authorization.
The daily timer is enabled only after these checks and a verified target day.

## What the bot does

- Resumes audits using account/scope/profile-bound checkpoints.
- Checks current course access, step progress and history before answering.
- Validates model JSON locally; counts only full, confirmed new successes.
- Persists a write-ahead journal and reconciles uncertain requests using GET.
- Binds each worker report to its invocation; a missing report is an error.
- Records audit, model and Stepik HTTP timing separately.
- Offers optional [Telegram summaries and a deadline watchdog](docs/telegram.md).
- Stops at the daily goal, attempt budget, unresolved write or UTC cutoff.

Wrong answers and skips are possible. The default budget is 100 new attempts per
UTC day, with one active writer. Do not copy another user's state or credentials.

The Groq adapter is deliberately limited to one tested model and strict JSON output.
An [optional existing local llama.cpp setup](docs/local-model.md) is supported separately.

## Repository layout

Runtime code is in [`src/stepik_solver`](src/stepik_solver), unit/integration tests
in [`tests`](tests), systemd templates in [`deploy/systemd`](deploy/systemd), and
guides in [`docs`](docs/README.md). All commands use `stepik-solver`;
`python -m stepik_solver` is equivalent inside the installed environment.
See [development and migration](docs/development.md) for the module map.

## Development

```bash
.venv/bin/python -m pip install -e .
.venv/bin/python -m unittest discover -s tests -t . -q
python3 scripts/package.py --check
```

Tests use synthetic credentials, tasks and transports. They need no Stepik/Groq
keys. See [CONTRIBUTING](CONTRIBUTING.md), [SECURITY](SECURITY.md), and
[CHANGELOG](CHANGELOG.md). Licensed under [MIT](LICENSE).

Read-only health checks: `.venv/bin/stepik-solver doctor` ([guide](docs/diagnostics.md)).
Optional [Tuna monitoring](docs/tuna-monitoring.md) detects missing host signals
and unconfirmed daily goals, with external email alerts and no VPS.
