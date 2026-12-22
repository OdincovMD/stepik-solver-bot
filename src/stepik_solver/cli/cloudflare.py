"""Read-only provider setup checks; never activate credentials or send Stepik answers."""
import argparse
import json
from pathlib import Path

from stepik_solver.infrastructure.config import DEFAULT_ENV, read_env
from stepik_solver.integrations.llm.cloudflare import DEFAULT_CONFIG, CloudflareModel
from stepik_solver.shared.errors import safe_error


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, default=DEFAULT_CONFIG)
    parser.add_argument('--env-file', type=Path, default=DEFAULT_ENV)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument('--check-only', action='store_true')
    modes.add_argument('--smoke-test', action='store_true')
    args = parser.parse_args()
    try:
        values = read_env(args.env_file)
        model = CloudflareModel(config_file=args.config, proxy_url=values.get('LLM_PROXY_URL'))
        model.preflight()
        result = {'provider': 'cloudflare', 'model': model.model, 'authenticated': True,
                  'configuration_activated': False, 'stepik_submissions': 0, 'generation_requests': 0}
        if args.smoke_test:
            reply = model.solve({'block': {'name': 'choice', 'text': 'What is 2 + 2?'}},
                                {'dataset': {'options': ['4', '5'], 'is_multiple_choice': False}})
            if reply != {'choices': [True, False]}:
                raise ValueError('cloudflare_smoke_answer_incorrect')
            result.update(generation_requests=1, smoke_test='passed', metrics=model.metrics)
        print(json.dumps(result))
        return 0
    except Exception as error:
        print('cloudflare_check_error: ' + safe_error(error))
        return 1
