# Changelog

## Cloudflare-first quota routing

- Explicit Cloudflare → Groq failover on HTTP 429; persisted Retry-After/daily cooldowns.
- Independent live-verified provider target days authorize the ordered policy;
  native canary/trial/daily markers and global UTC budgets remain intact.
- Actual provider/native digest in jobs and reports; Telegram selection/quota/switch
  events with durable delivery and model names in the daily summary.
- Private activation backups, GET-only setup checks and read-only routing diagnostics.

## Unreleased

- Add an optional Cloudflare Workers AI adapter and non-activating catalog/smoke
  checks, with explicit provider binding and safe quota/transport failure handling.
- Share the pure chat request/reply contract while preserving Groq prompt metadata.

- Add an optional local public dashboard export with a separate read-only timer,
  strict result allowlist and no Stepik/LLM/network activity.

- Remove the unused Healthchecks backend and provider switch; keep existing Tuna
  settings and delivery records compatible.
- Accept Tuna's live HTTP 201 Created heartbeat acknowledgement while rejecting error bodies.
- Add Tuna monitoring with private signal URLs, current-day-only goal proofs and separate early/deadline delivery markers.
- Add read-only doctor diagnostics with safe output and independent failure checks.
- Move runtime into an installable `src/stepik_solver` package with a unified CLI.
- Separate domain rules, application scenarios, adapters and persistence.
- Group systemd templates and split tests into unit/integration/shared fixtures.
- Preserve private state schemas, model binding and existing daily/notification policies.
- Document package installation and migration of deployed service entry points.

- Separate notification domain, read-only day facts, durable outbox and Telegram adapter.
- Independent result polling and UTC deadline watchdog; solver never depends on Telegram.
- Hidden token input and nonce pairing to a private chat, optional existing VPN proxy.
- No shared credentials; whole-host outage monitoring remains an external responsibility.

- MIT license, English/Russian entry points and general installation/operations docs.
- One interactive Groq-first setup with the user's own Stepik OAuth and model key.
- Direct HTTPS by default; optional explicit proxy and portable per-user paths.
- Shared atomic private-file helper; existing configuration and daily target preserved.
- Removed the copied inference-server project, local hardware probes and personal
  session notes from the current source tree. Historical commits remain intact.
- Portable systemd template without author-specific model/VPN dependencies.
- Offline CI and a source-only distribution with explicit contents checks.

## Existing functionality

Resumable read-only audits, strict answer validation, model/account-bound probes,
UTC-day full-score counting, WAL reconciliation, invocation-bound worker reports,
network/model timing and an optional daily systemd timer. Compatibility with an
existing local model remains available as an advanced option.
