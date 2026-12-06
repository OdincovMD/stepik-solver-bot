# Read-only diagnostics

```bash
.venv/bin/stepik-solver doctor
.venv/bin/stepik-solver doctor --json
.venv/bin/stepik-solver doctor --offline
```

The default command checks private config permissions/required fields, the local
proxy listener when configured, journal ownership and unresolved writes, daily
plan binding, today's journal result, Stepik OAuth identity, model availability,
Telegram bot/chat identity, timers and recent delivery/monitoring status.

It makes no answer/attempt POSTs, generates no model completion, sends no Telegram
message or external monitoring ping, controls no service and writes no report or state.
OAuth token acquisition and Telegram identity methods use authentication/identity
POSTs. They do not submit answers or deliver messages. `--offline` skips all
network probes, including the loopback proxy probe; its success is local-only.
Network probes use the existing configured routes. There is no new VPN setup.

A failing check does not prevent independent checks from running. Errors never
include exception text, URLs, paths, account IDs, proofs, credentials or task
contents. `--json` includes safe booleans, counters and timer schedule metadata.
Keep real raw service logs/state private; doctor is intended for sharing safe
failure codes, not for printing private inputs.

Exit status: **0** healthy, **2** warning, **1** error. Unconfigured optional
features are `skip`, not failed. Configured but disabled timers are warnings.
A clean systemd oneshot is normally inactive between runs; its timer should be
active/enabled. An active writer is distinct from an abandoned unresolved write.

Today's result is read from existing journal confirmations and the day's bound
report. This does not re-verify every accepted step against live Stepik. Use
`stepik-solver status --day YYYY-MM-DD --verify` for that separate GET-only check.
Before the default 05:00 UTC start, an absent report is `not_yet_due`. While the
writer holds its lock, work is reported as in progress. After a finished run,
shortfall, unresolved writes or failure stop reasons are errors.

| Code | Meaning / next action |
| --- | --- |
| `configuration_missing` / `check_failed` | Check private local configuration and permissions; no secrets are requested in output |
| `oauth_account_mismatch` | Access belongs to a different account; do not authorize writes |
| `model_binding_changed` | Provider identity differs from the authorized plan; inspect before running new live probes |
| `unresolved_submission` | Use GET-only reconcile; do not clear the journal or blindly resubmit |
| `daily_report_missing` | Check the daily timer and private service log |
| `daily_target_or_run_failed` | Inspect the aggregate daily report for shortfall or an error |
| `timer_inactive_or_disabled` | Check the configured feature's timer; doctor does not enable it |
| `pending_delivery_or_stale_poller` | Check Telegram delivery/poller connectivity |
| `external_monitor_not_activated` | Save/check external URLs and enable the independent heartbeat timer |
| `external_ping_missing_failed_or_stale` | Check external-monitor configuration, timer and route |

Custom paths: `--env-file`, `--telegram-settings`, `--monitor-settings`. If the
monitor path is omitted, doctor uses `monitor.json` beside the selected env file.
