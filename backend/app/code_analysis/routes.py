"""Code-analysis flow:
  (1) detect what the codebase is      (version-detection agent)
  (2) discover possible targets        (target advisor: catalog + LLM)  -> user picks ONE option per technology (several technologies at once)
  (3) check the combination            (compat rules: Spring Boot 3 needs Java 17, ...)
  (4) pick an OpenRewrite recipe PER target (recipe-picker agent)
  (5) list the recipes in the YAMLs, apply them in a Docker container (apply_service.py), download.

Jobs are held in memory (single-process use). Each job owns a folder under MEAF_JOBS_DIR
(default backend/data/jobs/<job_id>) holding the upload, the project copy, job.json, result.json and
execution.log, and a session log under MEAF_LOG_DIR (default backend/logs/<job_id>/session.txt).
"""
from __future__ import annotations

import shutil
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel, Field

from meaf_agents.common.config import env_int
from meaf_agents.common.run_logging import RunLog, job_stage, record_job
from meaf_agents.target_advisor.compat import has_errors, validate_selection
from meaf_agents.target_advisor.models import MigrationTarget

from .. import console
from . import agent_runner, apply_service, docker_runner
from .profile_view import detected_source_version, flatten_profile
from .yaml_recipes import load_recipes

router = APIRouter(prefix="/api/code-analysis", tags=["code-analysis"])

SOURCE_LANGUAGES = ["Java"]
MAX_UPLOAD_MB = 100
MAX_TARGETS = 8
EXECUTION_LOG_LIMIT = 2 * 1024 * 1024

_JOBS: dict[str, dict] = {}
_LOCK = threading.Lock()


def _stage(status: str = "idle") -> dict:
    return {"status": status, "error": None, "started_at": None, "finished_at": None}


def _get(job_id: str) -> dict:
    job = _JOBS.get(job_id)
    if not job:
        raise HTTPException(404, "Unknown job id. Jobs are kept in memory, so they disappear when the backend restarts.")
    return job


def _elapsed(stage: dict) -> float | None:
    if not stage["started_at"]:
        return None
    return round((stage["finished_at"] or time.time()) - stage["started_at"], 1)


def active_job_ids() -> set[str]:
    return {jid for jid, j in _JOBS.items()
            if any(j[s]["status"] == "running" for s in ("analysis", "targets", "recipe_search", "apply"))}


def _public(job: dict) -> dict:
    a, t, r = job["analysis"], job["targets"], job["recipe_search"]
    profile = job.get("profile")
    return {
        "job_id": job["id"],
        "source_language": job["source_language"],
        "file_name": job["file_name"],
        "log_file": str(job["run_log"].path) if job.get("run_log") else None,
        "log_error": job["run_log"].error if job.get("run_log") else None,
        "analysis": {"status": a["status"], "error": a["error"], "elapsed_seconds": _elapsed(a)},
        "detected_source_version": detected_source_version(profile) if profile else None,
        "rows": flatten_profile(profile) if profile else [],
        "profile": profile,
        "targets": {"status": t["status"], "error": t["error"], "elapsed_seconds": _elapsed(t)},
        "target_suggestions": job.get("target_suggestions"),
        "selected_targets": job.get("selected_targets") or [],
        "recipe_search": {"status": r["status"], "error": r["error"], "elapsed_seconds": _elapsed(r), "items": r.get("items", [])},
        "recipe_result": job.get("recipe_result"),
        "apply": {"status": job["apply"]["status"], "error": job["apply"]["error"], "elapsed_seconds": _elapsed(job["apply"])},
        "apply_result": job.get("apply_result"),
    }


def _project(job: dict) -> str:
    return Path(job.get("file_name") or job["id"]).stem


@router.get("/options")
def options():
    # Targets are not listed here: they are discovered per project (see /jobs/{id}).
    return {"source_languages": SOURCE_LANGUAGES, "max_upload_mb": MAX_UPLOAD_MB}


@job_stage("targets")
def _run_target_discovery(job: dict) -> None:
    """Never fails the job: if discovery breaks the user can still type a custom target."""
    t = job["targets"]
    console.tag("TARGET ADVISOR", f"Started - job {job['id']}")
    try:
        job["target_suggestions"] = agent_runner.run_target_discovery(job["profile"])
        t["status"] = "done"
        targets = job["target_suggestions"].get("targets") or []
        recommended = [x["label"] for x in targets if x.get("recommended")]
        console.tag("TARGET ADVISOR", f"Completed in {console.duration(time.time() - t['started_at'])} - "
                    f"{len(targets)} target(s)" + (f", recommended: {', '.join(recommended)}" if recommended else ""))
        for note in (job["target_suggestions"].get("notes") or "").splitlines():
            if note.strip():
                console.tag("TARGET ADVISOR", f"Note: {note.strip()}")
    except Exception as exc:  # noqa: BLE001
        t["status"], t["error"] = "failed", str(exc)
        console.tag("TARGET ADVISOR", f"Failed - {exc}")
    finally:
        t["finished_at"] = time.time()


@job_stage("analysis")
def _run_analysis(job: dict) -> None:
    a = job["analysis"]
    console.tag("VERSION DETECTION", f"Started - job {job['id']}")
    try:
        profile, report = agent_runner.run_detection(job["zip_path"], job["job_dir"])
        job["profile"], job["report"] = profile, report
        # Start the target stage *before* flipping analysis to done so the UI never sees "idle".
        job["targets"] = _stage("running")
        job["targets"]["started_at"] = time.time()
        a["status"] = "done"
        langs = ", ".join(profile.get("language_versions") or profile.get("language") or ["language not detected"])
        techs = len(profile.get("technologies") or [])
        console.tag("VERSION DETECTION", f"Completed in {console.duration(time.time() - a['started_at'])} - {langs}, "
                    f"build: {profile.get('build_system') or 'not detected'}, {techs} technolog{'y' if techs == 1 else 'ies'}")
        for warning in profile.get("warnings") or []:
            console.tag("VERSION DETECTION", f"Warning: {warning}")
    except Exception as exc:  # noqa: BLE001
        a["status"], a["error"] = "failed", str(exc)
        console.tag("VERSION DETECTION", f"Failed - {exc}")
        return
    finally:
        a["finished_at"] = time.time()
    _run_target_discovery(job)  # same worker thread; the user reads the version table meanwhile


@job_stage("recipe_search")
def _run_recipe_search(job: dict, targets: list[MigrationTarget]) -> None:
    """One recipe-picker run per selected target (they are independent). A failure of one target does
    not discard the others; the stage only fails if no target produced anything."""
    r = job["recipe_search"]
    items = r["items"]
    console.tag("RECIPE SEARCH", f"Started - job {job['id']}, {len(targets)} target(s): {', '.join(t.label for t in targets)}")

    def one(i: int, t: MigrationTarget) -> dict:
        items[i].update(status="running", started_at=time.time())
        try:
            res = agent_runner.run_recipe_picker(job["profile"], t.model_dump(mode="json"), job["job_dir"])
            items[i].update(status="done", elapsed_seconds=res.get("elapsed_seconds"))
            arts = res.get("artifacts") or []
            found = f"found {arts[0].get('recipe_id') or arts[0].get('artifact_path')} ({arts[0].get('match') or 'match not rated'})" if arts else "no recipe found"
            console.tag("RECIPE SEARCH", f"{t.label}: {found}")
            return {"target": t, "result": res, "error": None}
        except Exception as exc:  # noqa: BLE001
            items[i].update(status="failed", error=str(exc))
            console.tag("RECIPE SEARCH", f"{t.label}: failed - {exc}")
            return {"target": t, "result": None, "error": str(exc)}

    try:
        with ThreadPoolExecutor(max_workers=max(1, env_int("MEAF_RECIPE_CONCURRENCY", 1))) as pool:
            context = copy_context()
            outcomes = list(pool.map(lambda a: context.copy().run(one, *a), enumerate(targets)))

        artifacts, per_target, tokens = [], [], {}
        for o in outcomes:
            t, res = o["target"], o["result"] or {}
            arts = res.get("artifacts") or []
            for k, a in enumerate(arts):
                artifacts.append({**a, "target_id": t.id, "target_label": t.label, "primary": k == 0})
            per_target.append({"target_id": t.id, "target_label": t.label, "status": "failed" if o["error"] else ("done" if arts else "none"),
                               "error": o["error"], "notes": res.get("notes") or "", "elapsed_seconds": res.get("elapsed_seconds")})
            for key, val in (res.get("token_usage") or {}).items():
                if isinstance(val, (int, float)):
                    tokens[key] = tokens.get(key, 0) + val
        job["recipe_result"] = {
            "artifacts": artifacts, "per_target": per_target, "token_usage": tokens,
            "elapsed_seconds": round(sum(p["elapsed_seconds"] or 0 for p in per_target), 2), "notes": "",
        }
        for a in artifacts:
            if not a.get("primary") or not a.get("artifact_link"):
                continue
            key = (a.get("artifact_link"), a.get("recipe_id"))
            if key not in job["recipes_cache"]:
                try:
                    job["recipes_cache"][key] = load_recipes(a.get("artifact_link"), a.get("recipe_id"))
                except Exception:  # noqa: BLE001 - best-effort pre-load; _build_groups surfaces errors on view
                    pass
        found = sum(1 for p in per_target if p["status"] == "done")
        if artifacts or not any(o["error"] for o in outcomes):
            r["status"] = "done"
            console.tag("RECIPE SEARCH", f"Completed in {console.duration(time.time() - r['started_at'])} - "
                        f"recipes found for {found}/{len(per_target)} target(s)")
        else:
            r["status"], r["error"] = "failed", "; ".join(f"{o['target'].label}: {o['error']}" for o in outcomes if o["error"])
            console.tag("RECIPE SEARCH", "Failed - no target could be searched")
    except Exception as exc:  # noqa: BLE001
        r["status"], r["error"] = "failed", str(exc)
        console.tag("RECIPE SEARCH", f"Failed - {exc}")
    finally:
        r["finished_at"] = time.time()


@router.post("/jobs")
async def create_job(
    file: UploadFile = File(...),
    source_language: str = Form("Java"),
):
    if source_language not in SOURCE_LANGUAGES:
        raise HTTPException(422, f"Unsupported source language: {source_language}")
    if not (file.filename or "").lower().endswith(".zip"):
        raise HTTPException(422, "Please upload the source code as a .zip file.")

    docker_runner.cleanup_old_jobs(active_job_ids())
    job_id = uuid.uuid4().hex[:12]
    job_dir = docker_runner.jobs_root() / job_id
    job_dir.mkdir(parents=True)
    zip_path = job_dir / "source.zip"
    size = 0
    with zip_path.open("wb") as out:
        while chunk := await file.read(1024 * 1024):
            size += len(chunk)
            if size > MAX_UPLOAD_MB * 1024 * 1024:
                out.close()
                shutil.rmtree(job_dir, ignore_errors=True)
                raise HTTPException(413, f"File is larger than {MAX_UPLOAD_MB} MB.")
            out.write(chunk)

    job = {
        "id": job_id, "job_dir": job_dir, "zip_path": zip_path, "file_name": file.filename,
        "source_language": source_language,
        "analysis": _stage("running"), "targets": _stage(), "target_suggestions": None, "selected_targets": [],
        "recipe_search": _stage(), "profile": None, "recipe_result": None,
        "recipes_cache": {}, "recipe_groups": None, "apply": _stage(), "apply_result": None,
    }
    job["run_log"] = RunLog(job_id)
    record_job(job, "RUN_CREATED", {"file_name": file.filename, "bytes": size, "source_language": source_language})
    record_job(job, "KEY_JOB_FOLDER", {"path": str(job_dir)})
    job["analysis"]["started_at"] = time.time()
    with _LOCK:
        _JOBS[job_id] = job
    console.block("JOB CREATED", [
        ("Job ID", job_id),
        ("Project", _project(job)),
        ("Status", "Processing"),
        ("Status API", f"{console_api_base()}/api/code-analysis/jobs/{job_id}"),
        ("Log file", str(job["run_log"].path)),
    ])
    threading.Thread(target=_run_analysis, args=(job,), daemon=True, name=f"meaf-analysis-{job_id}").start()
    return {"job_id": job_id, "log_file": str(job["run_log"].path), "log_error": job["run_log"].error}


def console_api_base() -> str:
    from ..main import api_base_url  # late import: main imports this module

    return api_base_url()


@router.get("/jobs/{job_id}")
def get_job(job_id: str):
    return _public(_get(job_id))


@router.post("/jobs/{job_id}/targets/refresh")
def refresh_targets(job_id: str):
    """Re-run target discovery (e.g. after it failed, or to get a fresh AI ranking)."""
    job = _get(job_id)
    if job["analysis"]["status"] != "done":
        raise HTTPException(409, "Version analysis has not completed yet.")
    with _LOCK:
        if job["targets"]["status"] == "running":
            return {"job_id": job_id, "status": "running"}
        job["targets"] = _stage("running")
        job["targets"]["started_at"] = time.time()
    threading.Thread(target=_run_target_discovery, args=(job,), daemon=True).start()
    return {"job_id": job_id, "status": "running"}


class CustomTarget(BaseModel):
    technology: str = Field(..., min_length=1, max_length=80)
    to_version: str | None = Field(None, max_length=40)
    from_version: str | None = Field(None, max_length=40)
    description: str | None = Field(None, max_length=300)


class SelectionRequest(BaseModel):
    """The user's choice: any number of suggested targets (at most one per technology) plus custom ones."""
    target_ids: list[str] = Field(default_factory=list)
    custom_targets: list[CustomTarget] = Field(default_factory=list)


def _resolve_selection(job: dict, req: SelectionRequest) -> list[MigrationTarget]:
    suggestions = (job.get("target_suggestions") or {}).get("targets", [])
    order = {t["id"]: i for i, t in enumerate(suggestions)}
    chosen: list[MigrationTarget] = []
    for tid in dict.fromkeys(req.target_ids):             # de-duplicate, keep order
        match = next((t for t in suggestions if t["id"] == tid), None)
        if not match:
            raise HTTPException(404, f"Unknown target_id '{tid}'.")
        chosen.append(MigrationTarget(**match))
    chosen.sort(key=lambda t: order[t.id])                 # suggestion order = Java first, then frameworks, ...
    chosen += [MigrationTarget.custom(**c.model_dump()) for c in req.custom_targets]
    if len(chosen) > MAX_TARGETS:
        raise HTTPException(422, f"Select at most {MAX_TARGETS} targets at once.")
    return chosen


def _universe(job: dict) -> list[MigrationTarget]:
    return [MigrationTarget(**t) for t in (job.get("target_suggestions") or {}).get("targets", [])]


@router.post("/jobs/{job_id}/targets/validate")
def validate_targets(job_id: str, req: SelectionRequest):
    """Is this combination sensible? Used live by the UI while the user ticks options."""
    job = _get(job_id)
    chosen = _resolve_selection(job, req)
    issues = validate_selection(chosen, _universe(job)) if chosen else []
    record_job(job, "TARGET_SELECTION_CHECK", {"request": req.model_dump(), "issues": [i.model_dump() for i in issues]})
    return {"ok": bool(chosen) and not has_errors(issues), "issues": [i.model_dump() for i in issues]}


@router.post("/jobs/{job_id}/recipe-search")
def start_recipe_search(job_id: str, req: SelectionRequest):
    job = _get(job_id)
    if job["analysis"]["status"] != "done":
        raise HTTPException(409, "Version analysis has not completed yet.")
    chosen = _resolve_selection(job, req)
    issues = validate_selection(chosen, _universe(job))
    record_job(job, "TARGET_SELECTION", {"request": req.model_dump(), "targets": [t.model_dump() for t in chosen], "issues": [i.model_dump() for i in issues]})
    if has_errors(issues):
        raise HTTPException(422, " ".join(i.message for i in issues if i.level == "error"))
    with _LOCK:
        if job["recipe_search"]["status"] == "running":
            return {"job_id": job_id, "status": "running"}
        if job["apply"]["status"] == "running":
            raise HTTPException(409, "Apply & Build is running for this job; wait for it to finish.")
        job["selected_targets"] = [t.model_dump(mode="json") for t in chosen]
        job["recipe_search"] = _stage("running")
        job["recipe_search"]["started_at"] = time.time()
        job["recipe_search"]["items"] = [{"target_id": t.id, "label": t.label, "status": "pending", "error": None, "elapsed_seconds": None} for t in chosen]
        job["recipe_result"] = None
        job["recipes_cache"], job["recipe_groups"] = {}, None
        job["apply"], job["apply_result"] = _stage(), None
    threading.Thread(target=_run_recipe_search, args=(job, chosen), daemon=True).start()
    return {"job_id": job_id, "status": "running", "issues": [i.model_dump() for i in issues]}


@job_stage("recipes")
def _build_groups(job: dict) -> list[dict]:
    """The recipe YAML of the primary artifact of each target. Targets that resolved to the same
    artifact + recipe (e.g. Jakarta EE 9 and a validation upgrade) become ONE group, applied once."""
    artifacts = (job.get("recipe_result") or {}).get("artifacts") or []
    groups: dict[tuple, dict] = {}
    for a in artifacts:
        if not a.get("primary"):
            continue
        key = (a.get("artifact_link"), a.get("recipe_id"))
        if key not in groups:
            if key not in job["recipes_cache"]:
                try:
                    job["recipes_cache"][key] = load_recipes(a.get("artifact_link"), a.get("recipe_id"))
                except Exception as exc:  # noqa: BLE001
                    raise HTTPException(502, f"Could not read the recipe YAML for {a.get('target_label')}: {exc}") from exc
            groups[key] = {**job["recipes_cache"][key], "artifact": a, "target_ids": [], "target_labels": []}
        groups[key]["target_ids"].append(a["target_id"])
        groups[key]["target_labels"].append(a["target_label"])
    return list(groups.values())


@router.get("/jobs/{job_id}/recipes")
def get_recipes(job_id: str):
    job = _get(job_id)
    artifacts = (job.get("recipe_result") or {}).get("artifacts") or []
    if job["recipe_search"]["status"] != "done" or not artifacts:
        raise HTTPException(409, "No recipe artifact is available yet.")
    job["recipe_groups"] = _build_groups(job)
    return {"groups": job["recipe_groups"]}


@job_stage("apply")
def _run_apply(job: dict) -> None:
    apply_service.run_apply(job)


@router.post("/jobs/{job_id}/apply")
def start_apply(job_id: str):
    """Applies the recipes of ALL selected targets inside a Docker container: JDK set-up, baseline build,
    one `rewrite:run` per recipe (in target order, de-duplicated, stopping at the first failure), final build."""
    job = _get(job_id)
    if job["recipe_search"]["status"] != "done":
        raise HTTPException(409, "Recipe search has not completed yet.")
    groups = job.get("recipe_groups")
    if not groups:
        raise HTTPException(409, "No recipes are available yet - view the recipes first.")
    entries = apply_service.recipe_entries(groups)
    if not entries:
        raise HTTPException(409, "The selected recipes contain nothing to apply.")

    with _LOCK:
        if job["apply"]["status"] == "running":
            return {"job_id": job_id, "status": "running"}
        job["apply"] = _stage("running")
        job["apply"]["started_at"] = time.time()
        job["apply_result"] = apply_service.new_apply_state(entries)
    threading.Thread(target=_run_apply, args=(job,), daemon=True, name=f"meaf-apply-{job_id}").start()
    return {"job_id": job_id, "status": "running"}


@router.get("/jobs/{job_id}/apply/log", response_class=PlainTextResponse)
def apply_log(job_id: str):
    """The full Maven / runner output of the last Apply (execution.log), for the UI's 'full log' link."""
    job = _get(job_id)
    path = job["job_dir"] / "execution.log"
    if not path.is_file():
        raise HTTPException(404, "No execution log is available for this job yet.")
    size = path.stat().st_size
    with path.open("rb") as fh:
        if size > EXECUTION_LOG_LIMIT:
            fh.seek(size - EXECUTION_LOG_LIMIT)
        text = fh.read().decode("utf-8", errors="replace")
    prefix = f"[showing the last {EXECUTION_LOG_LIMIT // (1024 * 1024)} MB of {size // (1024 * 1024)} MB]\n" if size > EXECUTION_LOG_LIMIT else ""
    return PlainTextResponse(prefix + text)


@router.get("/jobs/{job_id}/download")
def download_project(job_id: str):
    """Zips the project on disk after Apply & Build and returns it for download. A failed run can still be
    downloaded when at least one recipe was applied; the file name then says it is partial."""
    job = _get(job_id)
    result = job.get("apply_result") or {}
    if job["apply"]["status"] == "running":
        raise HTTPException(409, "Apply & Build is still running.")
    if job["apply"]["status"] not in ("done", "failed") or not result.get("download_available"):
        raise HTTPException(409, "No migrated project is available for this job.")
    project_root = job.get("project_root")
    if not project_root or not Path(project_root).is_dir():
        raise HTTPException(404, "The project folder for this job was removed (job folders are cleaned up after "
                                 "MEAF_JOB_RETENTION_HOURS). Run Apply again.")

    suffix = "_migrated" if job["apply"]["status"] == "done" else "_partially_migrated"
    zip_base = job["job_dir"] / f"download{suffix}"
    shutil.make_archive(str(zip_base), "zip", str(project_root))
    base_name = _project(job) + f"{suffix}.zip"
    record_job(job, "DOWNLOAD_PREPARED", {"filename": base_name, "path": f"{zip_base}.zip"})
    console.tag("DOWNLOAD", f"Job {job_id}: {base_name} prepared")
    return FileResponse(path=f"{zip_base}.zip", filename=base_name, media_type="application/zip")
