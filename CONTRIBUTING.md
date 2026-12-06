# Contributing

Read [docs/README.md](docs/README.md) before changing code. Use Python 3.11+.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e . build
.venv/bin/python -m unittest discover -s tests -t . -q
.venv/bin/python scripts/package.py --check
.venv/bin/python -m build --wheel
bash -n scripts/install-systemd.sh scripts/install-notifications.sh scripts/install-monitor.sh
```

Tests must use synthetic tasks, credentials and transports. CI must never need
real account access, invoke live Stepik submissions, or execute model-generated
code. Cover meaningful failure paths: incomplete audits, wrong ownership, uncertain
POSTs, report binding, quota/restart behaviour and invalid model output.

Keep secrets, answers, reports, state, model files and deployment-specific data
outside the repository and distribution. Share sanitized failure codes and
aggregate metrics in issues. See [SECURITY](SECURITY.md).

Preserve model/prompt binding and journal compatibility during refactors. Explain
any deliberate change that invalidates earlier live proofs or checkpoints. Run
fresh live probes only on your own account, with an explicit bounded canary.
Document which checks are offline and which were verified against real services.

The project is MIT-licensed. Keep the runtime lightweight; add dependencies only
when their benefit justifies the installation and resource cost.

See the [source layout and migration guide](docs/development.md) for module ownership,
CLI entry points, packaging and updating an existing installation.
