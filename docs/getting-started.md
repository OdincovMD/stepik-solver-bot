# Setup and first run

Use your own Stepik account and your own Groq key. Python 3.11+ on Linux/POSIX is
required; systemd is only needed for scheduling. There is one runtime dependency,
`requests` with its lightweight SOCKS extra. No database server, container or local model is required.

## 1. Create your credentials

Create a Stepik OAuth application while logged into **your account** at
[OAuth applications](https://stepik.org/oauth2/applications/). Select **Confidential**
and **Client credentials**. The token must have `read write` scope, which the client
checks. Find your numeric Stepik user ID in your profile.

Create your own API key at [Groq Console](https://console.groq.com/keys).
The supported model is `openai/gpt-oss-120b`; availability and account limits are
controlled by Groq. See its [model documentation](https://console.groq.com/docs/model/openai/gpt-oss-120b).
The bot sends task text/options to this external model provider.

## 2. Install and configure

```bash
git clone https://github.com/OdincovMD/stepik-solver-bot.git
cd stepik-solver-bot
python3 -m venv .venv
.venv/bin/python -m pip install .
.venv/bin/stepik-solver setup
```

Enter your Stepik Client ID, Client Secret, user ID and Groq key in your own
interactive terminal. Secret input is hidden. Do not place keys in shell arguments,
Git, issues or shared logs. Setup checks OAuth ownership/scopes and Groq access
using authentication and GET requests; it creates no Stepik attempts/submissions.

Defaults:

| Setting | Default |
| --- | --- |
| Private config | `~/.config/stepik-daily-bot/stepik.env` |
| Groq key | `~/.config/stepik-daily-bot/groq.key` |
| Private state/reports | `~/.local/state/stepik-daily-bot/` |
| Target / profile | 25 new correct steps per UTC day / choice |
| Groq connection | Direct HTTPS |
| Output / reasoning | 4096 tokens / medium |

Files are mode 600; the config directory is mode 700. `.env.example` is a reference,
not an automatically loaded credential file. Existing configuration is never
overwritten by first setup. Custom `--env-file`, `--state-dir`, and `--daily-target`
are available; use the same `--env-file` in subsequent manual commands.
The systemd installer uses the default per-user configuration path.

If your environment requires an **already configured** local HTTP or SOCKS5h proxy:

```bash
.venv/bin/stepik-solver setup --proxy-url http://127.0.0.1:8080
```

The project does not install or supply a proxy. There is no implicit author-specific
proxy port or shared endpoint. Both the API key and network access must be your own.

## 3. Read-only audit

In the following commands, replace `COURSE_ID` with one of your enrolled course IDs.
Do not use the literal placeholder. Keep the profile `choice` for the first run.

```bash
.venv/bin/stepik-solver bot --check-account
.venv/bin/stepik-solver bot --dry-run --course-id COURSE_ID --task-type choice
```

The audit saves resumable checkpoints. An interrupted or errored audit does not
authorize writing. Rerun the same command to resume. Candidates have no fresh
attempt dataset yet and are not guaranteed solvable. Start with one course;
a full-account history can be much larger.

## 4. One canary, then a small trial

These commands **send answers**. Run the canary only after a complete audit:

```bash
.venv/bin/stepik-solver bot --canary --course-id COURSE_ID --task-type choice --max-submissions 1
```

Check its verdict in Stepik and its submission ID in the output. If it is wrong,
partial, pending or ambiguous, stop and inspect the private report; do not mark it
approved. A valid canary must be a new `correct`, full `score=1`, passed progress
with matching ownership and server time. Record your visual check interactively:

```bash
.venv/bin/stepik-solver bot --approve-canary
.venv/bin/stepik-solver bot --trial --course-id COURSE_ID --task-type choice --max-submissions 3
```

The trial sends at most three answers. It may produce fewer than three correct
solutions. Review the results before continuing. Daily mode requires a verified
canary and at least three accepted trial steps for this account/model binding.

## 5. First target day and scheduling

After approving the canary and checking the trial, an explicit submit run can
complete today's target, counting earlier accepted steps:

```bash
.venv/bin/stepik-solver bot --submit --course-id COURSE_ID --task-type choice
```

This stops at the daily target, attempt budget or an error. Re-audit another own
course before selecting it if the first has insufficient candidates. Wrong,
partial, pending and previously solved steps never count toward new successes.

Only after a real, fully verified target day, authorize the daily plan:

```bash
.venv/bin/stepik-solver daily --authorize --prefer-course COURSE_ID --task-type choice
bash scripts/install-systemd.sh --enable
```

The authorization repeats GET checks for the day's proof submissions and binds
account, model, target and task types. It never fabricates visual verification.
The timer runs daily at **05:00 UTC**, uses your enrolled courses, and refreshes
a course audit before writing. Run the installer as your normal user; it uses
sudo for system units. An existing enabled timer is not touched by setup.

See [operations](operations.md) for diagnostics, safe recovery and updates.
