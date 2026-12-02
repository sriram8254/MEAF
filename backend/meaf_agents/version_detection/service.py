"""Function-call entry point for the version-detection agent."""
from __future__ import annotations
import shutil
from dataclasses import dataclass
from pathlib import Path
from meaf_agents.common.config import env_int, log_dir
from meaf_agents.version_detection.agent import run_investigation
from meaf_agents.version_detection.models import AgentResponse
from meaf_agents.version_detection.workspace import prepare_input

@dataclass
class DetectionResult:
    profile: dict
    report: str
    response: AgentResponse

def detect_workspace(source: Path | str, *, logs_dir: Path | None=None, timeout: float | None=None) -> DetectionResult:
    root, temp_dir = prepare_input(str(source))
    try:
        resp = run_investigation(root, logs_dir or log_dir(), timeout=timeout or env_int('MEAF_DETECTION_TIMEOUT', 900))
    except TimeoutError as exc:
        raise RuntimeError('Version detection agent timed out.') from exc
    finally:
        if temp_dir:
            shutil.rmtree(temp_dir, ignore_errors=True)
    return DetectionResult(profile=resp.profile.model_dump(mode='json'), report=resp.detailed_report, response=resp)
