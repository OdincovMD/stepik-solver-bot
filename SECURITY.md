# Security and privacy

External monitor Ping URLs are secrets: anyone with one can spoof a health signal.
Store them only in the private `monitor.json`, enter them through hidden local
input, and never paste them in issues, logs or chat. External monitoring sends
empty HTTPS requests; it does not transmit Stepik/Groq/Telegram credentials,
tasks, answers or private reports. Diagnostic output omits raw exceptions and
private values; diagnostics never send test messages or health pings.

Each user supplies their own Stepik OAuth application and Groq key. The software
has no shared credentials, hosted inference proxy or central account. Model task
text is sent to Groq as part of normal inference.

Configuration/keys are stored outside Git with mode 600, in a mode-700 directory.
State contains answer replies and account/task identifiers. Treat state and all
reports as private, even when they contain no tokens. Never attach them wholesale
to a public issue or enable HTTP debug logging around credentials.

If a key is exposed, revoke it in the provider's console and replace it through
the local hidden-input helper. For Stepik OAuth, validate the new application
before retiring the old one. Do not paste either old or new values into an issue.

For a vulnerability, use a private GitHub security advisory if that channel is
available. Otherwise open an issue containing only a sanitized description and
ask for a private reporting channel. Do not publish an exploit involving another
user's credentials, task content or account state.

The bot does not guarantee model correctness or daily availability. Review the
first live results and use only accounts/courses you are authorized to access.
