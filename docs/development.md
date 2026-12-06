# Development and repository layout

Install the package before running it, including from a source checkout:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e . build
.venv/bin/stepik-solver --help
.venv/bin/python -m unittest discover -s tests -t . -q
.venv/bin/python scripts/package.py --check
.venv/bin/python -m build --wheel
```

`pyproject.toml` owns package metadata, runtime dependencies and the console entry
point. There is no separate requirements list to keep in sync. A normal user can
use `pip install .`; editable installation is useful for source development.
Neither installation nor `--help` authenticates, submits answers or enables timers.

## Module map

```text
src/stepik_solver/
├── cli/                 # input, output, argument parsing, adapter composition
├── domain/              # answer validation, progress, audit/report contracts
├── application/         # inventory, solving, daily, verification, setup
├── integrations/
│   ├── stepik.py        # OAuth, course/progress/history/submission HTTP
│   ├── telegram.py      # Bot API delivery and nonce pairing
│   ├── tuna_monitors.py # external heartbeat transport
│   └── llm/             # Groq, existing local gateway, provider factory
├── infrastructure/      # config, atomic journal, checkpoints, bound reports
├── notifications/       # separate notification policy, ports, source, outbox
├── monitoring/          # Tuna heartbeat policy, ports, configuration, scenario
└── shared/              # UTC timestamps, safe errors, canonical digest

deploy/systemd/          # all service/timer templates
scripts/                 # installers and source ZIP builder
tests/
├── unit/                # policies and scenarios with synthetic collaborators
├── integration/         # wire contracts and cross-component operation
└── support/             # synthetic accounts, tasks and transports
```

Domain modules depend only on the standard library and `domain`/`shared` code.
Infrastructure owns files and SQLite. Integration adapters own HTTP and provider
protocols. Application scenarios receive API/model collaborators explicitly and
coordinate domain rules with persistence. CLI owns prompts and process options.
Do not move task eligibility or grading rules into a transport or CLI.

Notifications are independently scheduled and use their own delivery port. They
read journal summaries but cannot invoke the solver. Their transport knows no
Stepik or model APIs. Boundary tests reject dependencies that cross these rules.

Keep package `__init__.py` files free of runtime composition and side effects.
Subcommands load lazily. Daily children use `sys.executable -m stepik_solver bot`,
so neither worker discovery nor imports depend on a loose script beside a module.

## Commands

| Previous script | Installed command |
| --- | --- |
| `configure.py` | `stepik-solver setup` |
| `bot.py` | `stepik-solver bot` |
| `daily.py` | `stepik-solver daily` |
| `daily_status.py` | `stepik-solver status` |
| `configure_groq.py` | `stepik-solver configure-groq` |
| `configure_telegram.py` | `stepik-solver configure-telegram` |
| `rotate_oauth.py` | `stepik-solver rotate-oauth` |
| `notify.py` | `stepik-solver notify` |
| New diagnostic | `stepik-solver doctor` |
| External monitor | `stepik-solver monitor` / `configure-monitor` |

Existing arguments follow the command unchanged. Within the same environment,
`python -m stepik_solver COMMAND` is equivalent. Old flat-script imports are no
longer a public interface. The package is installable locally; no PyPI release
or registry upload is implied by its version.

## Updating an existing installation

1. Wait until all solver and notification services are inactive. Prevent scheduled
   invocations during deployment with a maintenance window or existing locks.
   Never interrupt a possible submission just to update files.
2. Back up the deployed code and systemd units outside the checkout. Preserve the
   existing private configuration, WAL, SQLite and notification delivery records.
3. Install the new package into the same virtual environment with `pip install .`
   (or `pip install -e .` for an installation maintained from source). Do not run
   setup again or reset audit/canary/trial/daily authorization.
4. Change service ExecStart to the environment's Python followed by
   `-m stepik_solver daily --run`, `-m stepik_solver notify --poll`, or
   `-m stepik_solver notify --watchdog`. Preserve installation-specific VPN,
   network, user and sandbox settings. An ExecStart drop-in avoids overwriting
   those settings. Run `systemd-analyze verify` and `systemctl daemon-reload`.
5. Check every timer's enabled state and next calendar time. Do not start a manual
   solve to test migration. Use `--help`, `configure-groq --check-only`,
   `notify --check`, and read-only status verification. Old root scripts can be
   removed only after units and the installed package use the new entry points.

All persistent file paths, JSON schemas, checkpoint version and model/prompt
binding are preserved by this layout change. No daily authorization is granted
by installing the package. A complete host reboot remains a separate live check.

## Distribution

The wheel contains only `stepik_solver` and package metadata/license. The source
ZIP is built from the explicit allowlist in `scripts/package.py`; it includes
public guides, templates and offline tests, excludes private/runtime files, and
scans sources for credential patterns. Add new public files to that allowlist.
CI builds the wheel and checks the ZIP alongside tests on supported Python versions.
