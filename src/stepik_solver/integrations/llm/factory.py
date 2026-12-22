import os

from stepik_solver.integrations.llm.local import LOCAL, ChatModel


def configured_model(values=None, *, read_only=False):
    values = os.environ if values is None else values
    provider = values.get("LLM_PROVIDER", "local")
    if provider == 'priority':
        from stepik_solver.application.model_routing import PriorityModel
        from stepik_solver.infrastructure.config import DEFAULT_STATE
        from stepik_solver.infrastructure.model_routing import DEFAULT_ROUTING, RoutingStore, read_routing
        from stepik_solver.integrations.llm.cloudflare import CloudflareModel
        from stepik_solver.integrations.llm.groq import GroqModel
        config = read_routing(values.get('LLM_ROUTING_FILE', DEFAULT_ROUTING))
        if config['account'] != int(values.get('STEPIK_EXPECTED_USER_ID', '0')):
            raise ValueError('routing_account_mismatch')
        options = dict(max_tokens=config.get('max_tokens', 4096), proxy_url=config.get('proxy_url'))
        models = {'cloudflare': CloudflareModel(config_file=config['cloudflare_config'], **options),
                  'groq': GroqModel(key_file=config['groq_key'], busy_seconds=0, **options)}
        from stepik_solver.domain.model_routing import routing_identity
        binding = routing_identity(config['identities'])['digest']
        store = RoutingStore(values.get('STATE_DIR', DEFAULT_STATE), config['account'], binding)
        return PriorityModel(models, config['identities'], store, record=not read_only)
    if provider == "groq":
        from stepik_solver.integrations.llm.groq import BASE, MODEL, GroqModel
        return GroqModel(values.get("LLM_MODEL", MODEL), base_url=values.get("LLM_BASE_URL", BASE),
                         key_file=values.get("LLM_API_KEY_FILE"), max_tokens=int(values.get("LLM_MAX_TOKENS", "4096")),
                         proxy_url=values.get("LLM_PROXY_URL"))
    if provider == "cloudflare":
        from stepik_solver.integrations.llm.cloudflare import (
            DEFAULT_CONFIG,
            MODEL,
            CloudflareModel,
        )
        return CloudflareModel(values.get("LLM_MODEL", MODEL),
            config_file=values.get("LLM_API_KEY_FILE", str(DEFAULT_CONFIG)), base_url=values.get("LLM_BASE_URL"),
            max_tokens=int(values.get("LLM_MAX_TOKENS", "4096")), proxy_url=values.get("LLM_PROXY_URL"))
    if provider != "local":
        raise ValueError("unsupported_llm_provider")
    return ChatModel(values.get("LLM_MODEL", "raspberry-llm"),
                     base_url=values.get("LLM_BASE_URL", LOCAL), key_file=values.get("LLM_API_KEY_FILE"),
                     max_tokens=int(values.get("LLM_MAX_TOKENS", "384")))
