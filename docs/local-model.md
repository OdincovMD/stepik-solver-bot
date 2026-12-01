# Optional existing local model

The default installation uses Groq. A compatibility adapter also supports an
**already running** local `raspberry-llm` API at `http://127.0.0.1:18085/v1`.
The inference server, gateway, weights and their deployment are separate projects
and are not installed or bundled by this repository.

For this existing deployment, first setup can use:

```bash
.venv/bin/python configure.py --provider local
```

Provide the gateway's own private bearer key in the generated `llm.key` path on
your machine (mode 600). Do not use a shared key. The adapter checks runtime props,
model identity and the loaded GGUF fingerprint using the local systemd service.
It expects the existing alias/service and is not a generic remote OpenAI client.

Local inference still has the same audit, ownership, trial, WAL and daily-count
checks. Switching between providers changes the model binding and requires new
live probes. Existing installations with `LLM_PROVIDER=local` remain supported;
first setup does not overwrite any existing config.
