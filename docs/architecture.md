# Architecture

Quota failover is a separate application policy: `application.model_routing`
coordinates injected native adapters, pure `domain.model_routing` rules and the
private `infrastructure.model_routing` store. It cannot submit Stepik answers.
Only a typed definite provider quota rejection triggers another API. Native proof
days are rechecked by `application.routing_authorization`; the composite policy
has its own marker and digest, preserving native probes. The notification domain
only reads fixed local provider events. See [routing operations](model-routing.md).

```text
systemd timer (optional)
  → application.daily
    → reconcile saved writes
    → application.inventory: complete read-only course/profile inventory
    → application.solving: fresh access/progress/history checks
      → Groq HTTPS chat/completions (strict JSON)
      → validate reply locally
      → Stepik attempt / submission / verdict / progress
      → fsync journal and count confirmed new successes
```

`integrations.stepik` authenticates using the installation owner's OAuth application,
validates account identity, and records timing without URLs containing IDs or
response bodies. An explicit read-only flag rejects attempt/submission writes.
OAuth token acquisition itself is an authentication POST.

`application.inventory` stores account/scope/parameter-bound SQLite checkpoints. History pages
and sections can be resumed. Changed manifests or history anchors trigger the
necessary refresh; cache absence never proves that a step is new. API errors
are separate from expected exclusions. A choice audit covers all accessible
sections for that profile and cannot authorize other task types.

`integrations.llm.groq` is pinned to `openai/gpt-oss-120b` and the official HTTPS endpoint.
It uses strict JSON Schema, medium reasoning, a 4096-token completion budget and
no streaming. It bounds 429 Retry-After waiting and rejects truncated/invalid
outputs. Task input is bounded to 24000 UTF-8 bytes. No SDK or local weights are
needed. Provider metadata and prompt version form the model binding; a remote
weights SHA cannot be verified.

`application.solving` rechecks fresh Stepik progress/history before creating an attempt and
again before submitting. `sending` plus the reply is persisted before POST.
Uncertain writes are reconciled via GET without blind replay. Only a new,
owned `correct` with full score, passed progress and consistent server time enters
the UTC-day count. Failed and pending results do not count.

`application.daily` starts with reconcile, audits a course, and passes its exact report to
the write worker. Every child has a random run ID and a unique report. The parent
checks mode/account/day/course/timestamps and exit status. Missing worker output
is an error; shared `latest` files do not determine the current child's outcome.
The daily plan can move among the account's enrolled courses as inventory depletes.

Private state is installation-specific. Copying another user's success markers
or changing an account/model/profile is not a valid way to authorize automation.
The staged user flow and daily target-day proof are checked in code.

Optional [notifications](telegram.md) form a separate boundary. A read-only adapter
turns journal/report data into day facts. Pure policy produces a safe event, an
independent outbox persists delivery state, and the Telegram adapter handles HTTP.
Neither policy nor transport imports the solver, Stepik or model adapters.
The notification poller and deadline watchdog are scheduled independently; their
failure cannot change solving or grading. Whole-host failure needs an external
monitor and is not detectable reliably from that same host.

## Source boundaries

All modules live under the installed `stepik_solver` namespace. The
[development guide](development.md) maps modules to responsibilities. Domain
rules import only the standard library and other domain/shared modules. They do
not create clients, parse CLI arguments or read private files. Application
scenarios coordinate those rules with explicit API/model objects and storage.
CLI modules construct adapters and handle terminal interaction. Importing the
package or asking for help makes no network requests.

Notifications retain their own policy, ports, outbox and read-only source;
`integrations.telegram` implements the delivery port. They never import solving,
Stepik or LLM clients. Shared journal queries live in `domain.reporting`.


## Diagnostics and external monitoring

`application.diagnostics` runs independent read-only probes and collects safe
`domain.diagnostics.Check` results. Filesystem/client probes live in
`infrastructure.diagnostics`; CLI only formats them. Diagnostics do not generate
model completions, send alerts, mutate journals or control services.

`monitoring.domain` evaluates safe DayFacts and the current UTC-day deadline.
`monitoring.application` reads those facts and sends independent empty host/goal
pulses through its PingSender port. A separate timer runs this flow even if the
solver or Telegram poller fails. Tuna detects missing signals when Pi itself is
offline. OAuth/model/Telegram credentials are never sent to that service.

A daily Cron heartbeat is emitted only for a genuine current-day target; an early
proof is followed by a fresh deadline proof. Private delivery markers deduplicate
both stages and retain their existing account/target/settings binding.
`integrations.tuna_monitors` owns HTTPS and exact ACK validation. It uses only
private signal URLs, without the account key or tunnel control.
See [Tuna monitoring](tuna-monitoring.md) for owner setup and live tests.

The optional public dashboard export is separate from network heartbeats.
`monitoring.domain.public_summary` defines its allowlist and result policy;
`monitoring.dashboard` reads local DayFacts and atomically publishes the public
snapshot. The HTTP dashboard consumes only that snapshot; it never imports the
solver or reads credentials. Its independent timer cannot authorize submissions.

The optional `integrations.llm.cloudflare` adapter owns only Cloudflare transport,
private account/token configuration and model discovery. `integrations.llm.chat`
owns the shared pure request/reply contract; Groq's existing prompt version and
binding stay unchanged. Provider identity remains distinct. Read-only setup checks
cannot activate the daily workflow or transfer successful proof records.
