"""Calls the three agents as plain Python functions (no subprocesses).

The agents live in the `meaf_agents` package next to `app/`. Each call blocks, so the
routes invoke them from background threads. Timeouts come from the environment:

  MEAF_DETECTION_TIMEOUT   seconds, default 900
  MEAF_ADVISOR_TIMEOUT     seconds, default 120
  MEAF_RECIPE_TIMEOUT      seconds, default 300

MISTRAL_API_KEY / GITHUB_PERSONAL_ACCESS_TOKEN are read from backend/.env or the environment.
"""
from __future__ import annotations

import json
from pathlib import Path

from meaf_agents import detect_workspace, discover_targets, pick_recipes
from meaf_agents.common.run_logging import current_run, event
from meaf_agents.target_advisor.models import MigrationTarget


def run_detection(zip_path: Path, workdir: Path) -> tuple[dict, str]:
    """Analyse the uploaded zip. Returns (profile dict, markdown report)."""
    result = detect_workspace(zip_path)
    event("DETECTION_PROFILE", result.profile)
    event("DETECTION_REPORT", result.report)
    if current_run() is None:
        (workdir / "profile.json").write_text(json.dumps(result.profile, indent=2), encoding="utf-8")
        (workdir / "report.md").write_text(result.report, encoding="utf-8")
    return result.profile, result.report


def run_target_discovery(profile: dict) -> dict:
    """Which migration targets make sense for this profile? Returns TargetSuggestions as a dict."""
    return discover_targets(profile).model_dump(mode="json")


def run_recipe_picker(profile: dict, target: dict, workdir: Path) -> dict:
    """Find the OpenRewrite recipe artifact(s) for profile -> target."""
    return pick_recipes(profile, MigrationTarget(**target), tools_report_path=None if current_run() else workdir / f"recipe_tools_{target['id']}.md")
