# Cloudflare Workers AI

This optional adapter uses only `@cf/openai/gpt-oss-120b` at Cloudflare's official
account-scoped HTTPS API. It does not host weights on the Pi. Create an account
and a Workers AI API token with Read/Edit access through the Workers AI dashboard.
Use your own token and account ID. Never put tokens in argv, Git, reports or chat.

Save a private `~/.config/stepik-daily-bot/cloudflare.json` outside the checkout:

```json
{
  "account_id": "YOUR_ACCOUNT_ID",
  "api_token": "YOUR_API_TOKEN",
  "model": "@cf/openai/gpt-oss-120b"
}
```

The directory must be mode 0700 and the file mode 0600. The file is ignored by
Git and excluded from source distributions. Enter the actual token with hidden
terminal input; the JSON above documents the schema, not a command containing a
secret. The existing Groq key remains separate.

After installing/updating the package:

```bash
.venv/bin/stepik-solver configure-cloudflare --check-only
.venv/bin/stepik-solver configure-cloudflare --smoke-test
```

The first command performs a GET-only catalog/authorization check. The second
makes one generation request using a synthetic arithmetic task. Both keep
configuration, daily plans and Stepik state unchanged and submit no Stepik
answers. Their safe output contains statuses and token/time metrics only.
Neither command activates Cloudflare as the daily provider.

The adapter preserves the existing prompt, strict JSON Schema, 4096-token
completion limit, medium reasoning and local answer validation. Generation uses
OpenAI-compatible `/ai/v1/chat/completions`; preflight uses the official read-only
model catalog. Only a fixed model, validated account ID and official endpoint
are accepted. Environment proxies are disabled; only an explicitly configured
loopback HTTP/SOCKS proxy is supported. Provider responses/keys/reasoning are not
logged. Provider quota, authentication and transport errors stop the write worker;
generation requests are never automatically replayed on an ambiguous timeout.

Factory configuration uses `LLM_PROVIDER=cloudflare`,
`LLM_MODEL=@cf/openai/gpt-oss-120b`, `LLM_API_KEY_FILE` pointing to the private JSON,
and the account-specific Cloudflare `/ai/v1` base URL. This is a new provider and
model binding: switching these values does not transfer Groq's canary/trial/daily
proofs. Before production activation, compare graded tasks without submissions,
then perform the account's staged canary/owner review/trial/target-day workflow.
Never copy old proofs or disable checks to make the new provider run.

Cloudflare's free allocation is measured in Neurons, not requests. Monitor actual
usage and establish whether the free budget covers your task volume. A successful
smoke test does not establish accuracy on your courses, sustained free capacity
or reboot behavior. Use the provider's current pricing/limits as the source of
truth, and do not silently enable paid billing.

Sources: [REST API](https://developers.cloudflare.com/workers-ai/get-started/rest-api/),
[OpenAI compatibility](https://developers.cloudflare.com/workers-ai/configuration/open-ai-compatibility/),
[model](https://developers.cloudflare.com/workers-ai/models/gpt-oss-120b/),
[pricing](https://developers.cloudflare.com/workers-ai/platform/pricing/).

After both providers have demonstrated their own verified target day, an explicitly
authorized [Cloudflare-first quota failover policy](model-routing.md) can retain
Groq as a fallback. It has a separate policy binding and does not copy native probes.
