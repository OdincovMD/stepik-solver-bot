# Public dashboard integration

The optional exporter publishes only today's UTC date, target, accepted new
correct/score=1 count, known submission count, shortfall, unresolved count and a
small result state. Counts come from the bot's confirmed journal and daily report;
exporting does not reverify Stepik remotely, generate answers or submit anything.
Account/course/step IDs, answers, raw errors, model/OAuth/Telegram keys and Tuna
signal URLs are excluded by an explicit allowlist.

```bash
bash scripts/install-dashboard.sh --enable
systemctl list-timers --all stepik-dashboard.timer
```

This installs a separate read-only oneshot and one-minute timer. The existing
solver, notification and external-monitor timers are preserved. No network
address family is available to the exporter except local Unix sockets. Its sole
writable directory is `/run/stepik-dashboard`, recreated by systemd after boot.
The runtime directory persists across oneshot exits. Its public `status.json` is
mode 0644 inside a 0755 directory; private configuration/state retain their modes.

The `monitor --export-status PATH` mode reads local facts without sending Tuna
pings and does not require Tuna configuration. Keep PATH separate from private
configuration and state. A failed export leaves the preceding timestamp intact;
consumers must reject snapshots older than 180 seconds, from another UTC day or
with a future timestamp. Unknown source counters are null, never invented zeros.
A result without a successful daily report cannot be marked complete. A running
writer, unresolved POST, error or shortfall remains distinguishable from success.
The display's default daily deadline is 18:00 UTC.

PI Hardbox consumes this public file and separately reads fixed systemd properties
to show the daily timer, next run and notification schedules. The web service
needs neither access to private files nor a new token. Browsing the site only
reads its cached monitoring result. Installation of this exporter grants no
solver authorization and does not change the daily target or task profile.

For diagnosis, inspect `systemctl status stepik-dashboard.service` and
`journalctl -u stepik-dashboard.service`; exporter output contains only a success
flag and zero submission/ping counts. To disconnect the dashboard integration,
disable `stepik-dashboard.timer`; the other four timers continue independently.
