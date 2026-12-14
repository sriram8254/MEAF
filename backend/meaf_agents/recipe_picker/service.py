"""Function-call entry point for the recipe-picker agent."""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from meaf_agents.common.aio import run_async
from meaf_agents.common.config import env_int
from meaf_agents.recipe_picker.agent import (
    _build_tools_markdown,
    _sum_token_usage,
    recommend_migration_artifact,
)
from meaf_agents.target_advisor.models import MigrationTarget
from meaf_agents.version_detection.models import CurrentWorkspaceProfile


def pick_recipes(
    profile: dict | CurrentWorkspaceProfile,
    target: dict | MigrationTarget,
    *,
    tools_report_path: Path | None = None,
    timeout: float | None = None,
) -> dict[str, Any]:
    """Find the OpenRewrite YAML artifact(s) for `profile` -> `target`.

    Blocking; call from a worker thread. Returns {elapsed_seconds, token_usage, artifacts, notes}.
    Raises RuntimeError on configuration / connectivity / timeout problems.
    """
    p = profile if isinstance(profile, CurrentWorkspaceProfile) else CurrentWorkspaceProfile(**profile)
    t = target if isinstance(target, MigrationTarget) else MigrationTarget(**target)

    start = time.monotonic()
    try:
        output, tools, messages = run_async(
            recommend_migration_artifact(p, t),
            timeout=timeout or env_int("MEAF_RECIPE_TIMEOUT", 300),
        )
    except TimeoutError as exc:
        raise RuntimeError("Recipe picker agent timed out.") from exc
    elapsed = round(time.monotonic() - start, 2)
    usage = _sum_token_usage(messages)

    if tools_report_path:
        try:                    # the report is a debugging aid: never let it fail the search itself
            tools_report_path.write_text(
                _build_tools_markdown(
                    tools, messages, target_technology=t.technology, target_version=t.to_version or "",
                    elapsed_seconds=elapsed, token_usage=usage,
                ),
                encoding="utf-8",
            )
        except Exception:  # noqa: BLE001
            pass
    return {"elapsed_seconds": elapsed, "token_usage": usage, **output}
