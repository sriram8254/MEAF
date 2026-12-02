"""python -m meaf_agents.target_advisor.cli profile.json [--no-llm]"""
import argparse
import json
from meaf_agents.common.config import load_env
from meaf_agents.target_advisor.advisor import discover_targets

def main() -> None:
    ap = argparse.ArgumentParser(description='Suggest migration targets for a detected workspace profile.')
    ap.add_argument('profile', help='JSON file written by the detection agent')
    ap.add_argument('--no-llm', action='store_true')
    a = ap.parse_args()
    load_env()
    raw = json.load(open(a.profile, encoding='utf-8'))
    print(discover_targets(raw.get('profile', raw), use_llm=not a.no_llm).model_dump_json(indent=2))
if __name__ == '__main__':
    main()
