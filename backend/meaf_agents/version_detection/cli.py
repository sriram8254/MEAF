from __future__ import annotations
import argparse
import json
import shutil
from pathlib import Path
from meaf_agents.common.config import load_env, log_dir
from meaf_agents.version_detection.agent import run_investigation
from meaf_agents.version_detection.workspace import prepare_input

def main() -> None:
    parser = argparse.ArgumentParser(description='General-purpose workspace discovery agent (filesystem MCP)')
    parser.add_argument('input', help='Workspace directory or ZIP file')
    parser.add_argument('--profile-out', default=None)
    parser.add_argument('--report-out', default=None)
    args = parser.parse_args()
    root, temp_dir = prepare_input(args.input)
    try:
        load_env()
        logs_dir = log_dir()
        result = run_investigation(root, logs_dir)
        profile_json = json.dumps(result.profile.model_dump(mode='json'), indent=2)
        print('===== MACHINE PROFILE =====')
        print(profile_json)
        print()
        print('===== DETAILED REPORT =====')
        print(result.detailed_report)
        print()
        print(f'Session: {result.session_id}')
        print(f'Log: {result.log_path}')
        if args.profile_out:
            Path(args.profile_out).write_text(profile_json, encoding='utf-8')
        if args.report_out:
            Path(args.report_out).write_text(result.detailed_report, encoding='utf-8')
    finally:
        if temp_dir:
            shutil.rmtree(temp_dir, ignore_errors=True)
if __name__ == '__main__':
    main()
