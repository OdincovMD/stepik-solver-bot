# Changelog

## Unreleased — public setup and repository cleanup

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
