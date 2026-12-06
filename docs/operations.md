# Operations

All commands assume the project directory and its `.venv`. Default configuration
is per-user; runtime credentials, model keys, state and reports are outside Git.
Do not delete `progress.json` or checkpoint SQLite files during an update.

## Quick diagnosis

Use `.venv/bin/stepik-solver doctor` or `doctor --offline --json` for independent
safe checks. See [diagnostics](diagnostics.md). Optional
[external monitoring](external-monitoring.md) detects missing signals without a VPS.

## Inspect a day without submitting

Replace DAY with an ISO UTC date, for example YYYY-MM-DD:

```bash
.venv/bin/stepik-solver status --day DAY --verify
```

This rechecks saved correct submissions, attempts, ownership, step progress and
server time through GET only. A future scheduled day reports `not_yet_due` and
`shortfall=null`. The report also distinguishes POST intents, known submission IDs
and unresolved writes. It is saved privately as `reports/day-check-DAY.json`.

`reports/daily-latest.json` contains the target, actual accepted count, shortfall,
worker exit codes, course audit/write reasons and timings. Network time inside an
audit is part of audit wall time; do not add overlapping metrics.
`reports/runs/` holds individual, invocation-bound worker reports. Reports contain
personal account/course/step metadata and must remain private.

## Timer and recovery

```bash
systemctl list-timers --all stepik-daily-bot.timer
systemctl status stepik-daily-bot.service stepik-daily-bot.timer --no-pager
sudo journalctl -u stepik-daily-bot.service -n 60 --no-pager
```

The oneshot service is normally inactive after a successful run. The timer should
be enabled/active. Default schedule: 05:00 UTC, Persistent=true, up to 11 hours of
work, 12-hour service timeout, and no new writes within 20 minutes of UTC midnight.
Exit 2 is a normal budget/time/inventory shortfall. Error exit 3 retries after
15 minutes with a three-starts-per-hour limit. The report explains the outcome.

Only one writer is allowed. After an interrupted or uncertain submission:

```bash
.venv/bin/stepik-solver bot --reconcile
```

Reconcile does not create attempts or send answers. An unresolved POST stays in
the journal and blocks further writes; do not clear it or blindly retry.
To stop scheduling and any running worker:

```bash
sudo systemctl disable --now stepik-daily-bot.timer
sudo systemctl stop stepik-daily-bot.service
```

Installing units with `bash scripts/install-systemd.sh` leaves the timer disabled.
Use `--enable` only after successful checks and `stepik-solver daily --authorize`. Unit templates
require only network-online; optional local proxy/model services are your deployment's
responsibility. Add their ordering through a systemd drop-in when needed.

## Credentials

GET-only validation of the configured Groq key:

```bash
.venv/bin/stepik-solver configure-groq --check-only
```

This inherits the configured private key path and explicit proxy. To replace the
Groq key interactively, run `stepik-solver configure-groq` without a mode. Existing OAuth and
daily target are retained. The candidate key is checked before replacement.
`--proxy-url ''` selects direct access; an explicit loopback HTTP/SOCKS5h URL configures a proxy.

To replace the Stepik OAuth application after creating your own new application:

```bash
.venv/bin/stepik-solver rotate-oauth
.venv/bin/stepik-solver rotate-oauth --check-current
```

It checks the same account and scopes before replacing just the two OAuth values.
An active writer, unresolved POST, invalid pair or wrong account blocks replacement.
The previous configuration remains available until validation succeeds. Complete
revocation of the previous OAuth application in your Stepik browser afterwards.
This tool does not revoke applications or store a backup of the old secret.

## Updating

Stop an active writer before replacing runtime files; preserve private config,
state, proofs and checkpoints. Check upstream changes and run the offline suite.
Changes to the prompt, model metadata, inference limits or task profile require
new live probes; a source refactor alone does not reset successful proof records.
Do not change credentials or reset a working timer just to update documentation.

## Updating from the flat source layout

The package now requires installation into the virtual environment. Follow the
[migration procedure](development.md#updating-an-existing-installation) before
removing old root scripts. Installed systemd units do not update merely because
the checkout changed. Keep existing VPN dependencies and private state.
