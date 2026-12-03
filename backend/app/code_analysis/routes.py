"""Code-analysis flow:
  (1) detect what the codebase is      (version-detection agent)
  (2) discover possible targets        (target advisor: catalog + LLM)  -> user picks ONE option per technology (several technologies at once)
  (3) check the combination            (compat rules: Spring Boot 3 needs Java 17, ...)
  (4) pick an OpenRewrite recipe PER target (recipe-picker agent)
  (5) list the recipes in the YAMLs, apply them in order with Maven, download.

New, self-contained router. Mounted from main.py with one include_router line.
Jobs are held in memory (single-process dev/demo use, same as the rest of this app).
"""
from __future__ import annotations

import shutil
import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from meaf_agents.common.config import env_int
from meaf_agents.common.run_logging import RunLog, job_stage, record_job
from meaf_agents.target_advisor.compat import has_errors, validate_selection
from meaf_agents.target_advisor.models import MigrationTarget

from . import agent_runner, maven_apply
from .profile_view import detected_source_version, flatten_profile
from .yaml_recipes import load_recipes

router = APIRouter(prefix="/api/code-analysis", tags=["code-analysis"])

SOURCE_LANGUAGES = ["Java"]
MAX_UPLOAD_MB = 100
MAX_TARGETS = 8

_JOBS: dict[str, dict] = {}
_LOCK = threading.Lock()


def _stage(status: str = "idle") -> dict:
    return {"status": status, "error": None, "started_at": None, "finished_at": None}


def _get(job_id: str) -> dict:
    job = _JOBS.get(job_id)
    if not job:
        raise HTTPException(404, "Unknown job id.")
    return job


def _elapsed(stage: dict) -> float | None:
    if not stage["started_at"]:
        return None
    return round((stage["finished_at"] or time.time()) - stage["started_at"], 1)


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


@router.get("/options")
def options():
    # Targets are no longer listed here: they are discovered per project (see /jobs/{id}).
    return {"source_languages": SOURCE_LANGUAGES, "max_upload_mb": MAX_UPLOAD_MB}


@job_stage("targets")
def _run_target_discovery(job: dict) -> None:
    """Never fails the job: if discovery breaks the user can still type a custom target."""
    t = job["targets"]
    try:
        job["target_suggestions"] = agent_runner.run_target_discovery(job["profile"])
        t["status"] = "done"
    except Exception as exc:  # noqa: BLE001
        t["status"], t["error"] = "failed", str(exc)
    finally:
        t["finished_at"] = time.time()


@job_stage("analysis")
def _run_analysis(job: dict) -> None:
    a = job["analysis"]
    try:
        profile, report = agent_runner.run_detection(job["zip_path"], job["workdir"])
        job["profile"], job["report"] = profile, report
        # Start the target stage *before* flipping analysis to done so the UI never sees "idle".
        job["targets"] = _stage("running")
        job["targets"]["started_at"] = time.time()
        a["status"] = "done"
    except Exception as exc:  # noqa: BLE001
        a["status"], a["error"] = "failed", str(exc)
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

    def one(i: int, t: MigrationTarget) -> dict:
        items[i].update(status="running", started_at=time.time())
        try:
            res = agent_runner.run_recipe_picker(job["profile"], t.model_dump(mode="json"), job["workdir"])
            items[i].update(status="done", elapsed_seconds=res.get("elapsed_seconds"))
            return {"target": t, "result": res, "error": None}
        except Exception as exc:  # noqa: BLE001
            items[i].update(status="failed", error=str(exc))
            return {"target": t, "result": None, "error": str(exc)}

    try:
        with ThreadPoolExecutor(max_workers=max(1, env_int("MEAF_RECIPE_CONCURRENCY", 1))) as pool:
            context = copy_context()
            outcomes = list(pool.map(lambda a: context.copy().run(one, *a), enumerate(targets)))

        artifacts, per_target, notes, tokens = [], [], [], {}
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
                except Exception:  # noqa: BLE001 - best-effort store/cache; _build_groups surfaces errors on view
                    pass
        if artifacts or not any(o["error"] for o in outcomes):
            r["status"] = "done"
        else:
            r["status"], r["error"] = "failed", "; ".join(f"{o['target'].label}: {o['error']}" for o in outcomes if o["error"])
    except Exception as exc:  # noqa: BLE001
        r["status"], r["error"] = "failed", str(exc)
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

    job_id = uuid.uuid4().hex[:12]
    workdir = Path(tempfile.mkdtemp(prefix=f"meaf-ca-{job_id}-"))
    zip_path = workdir / "source.zip"
    size = 0
    with zip_path.open("wb") as out:
        while chunk := await file.read(1024 * 1024):
            size += len(chunk)
            if size > MAX_UPLOAD_MB * 1024 * 1024:
                out.close()
                shutil.rmtree(workdir, ignore_errors=True)
                raise HTTPException(413, f"File is larger than {MAX_UPLOAD_MB} MB.")
            out.write(chunk)

    job = {
        "id": job_id, "workdir": workdir, "zip_path": zip_path, "file_name": file.filename,
        "source_language": source_language,
        "analysis": _stage("running"), "targets": _stage(), "target_suggestions": None, "selected_targets": [],
        "recipe_search": _stage(), "profile": None, "recipe_result": None,
        "recipes_cache": {}, "recipe_groups": None, "apply": _stage(), "apply_result": None,
    }
    job["run_log"] = RunLog(job_id)
    record_job(job, "RUN_CREATED", {"file_name": file.filename, "bytes": size, "source_language": source_language})
    job["analysis"]["started_at"] = time.time()
    with _LOCK:
        _JOBS[job_id] = job
    threading.Thread(target=_run_analysis, args=(job,), daemon=True).start()
    return {"job_id": job_id, "log_file": str(job["run_log"].path), "log_error": job["run_log"].error}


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
    """Applies every recipe of every group one at a time, in target order (so the UI can show a live
    per-recipe pending/applying/done/failed list), then runs one Maven build at the end."""
    stage = job["apply"]
    state = job["apply_result"]
    try:
        project_root = job.get("project_root")
        if not project_root:
            extract_dir = job["workdir"] / "project"
            project_root = maven_apply.extract_project(job["zip_path"], extract_dir)
            job["project_root"] = project_root

        # Multi-module projects need their sibling jars/wars actually built and installed once, or every
        # recipe fails identically with "Could not find artifact ...:jar:...-SNAPSHOT".
        state["install"] = {"status": "running", "success": None}
        install_run = maven_apply.run_maven_install(project_root)
        state["install"] = {
            "status": "done",
            "success": install_run["success"],
            "duration_seconds": install_run["duration_seconds"],
            "log_tail": "\n".join((install_run["stdout"] + "\n" + install_run["stderr"]).strip().splitlines()[-200:]),
        }

        any_failed = False
        for entry in state["recipes"]:
            entry["status"] = "applying"
            run = maven_apply.run_recipe(project_root, entry["name"], entry["artifact"])
            entry["status"] = "done" if run["success"] else "failed"
            entry["duration_seconds"] = run["duration_seconds"]
            entry["log_tail"] = "\n".join((run["stdout"] + "\n" + run["stderr"]).strip().splitlines()[-200:])
            any_failed = any_failed or not run["success"]
        state["recipes_failed"] = any_failed

        # Final build, per spec: `mvn clean install` (not just compile) after every recipe is applied.
        build_run = maven_apply.run_maven_build(project_root, goals="clean install")
        state["build"] = maven_apply.parse_build_output(
            build_run["stdout"], build_run["stderr"], build_run["duration_seconds"], build_run["return_code"]
        )
        stage["status"] = "done"
    except Exception as exc:  # noqa: BLE001
        stage["status"], stage["error"] = "failed", str(exc)
    finally:
        stage["finished_at"] = time.time()


@router.post("/jobs/{job_id}/apply")
def start_apply(job_id: str):
    """Applies the recipes of ALL selected targets with OpenRewrite (one `mvn rewrite:run` per recipe,
    in target order, de-duplicated), then runs `mvn clean install`."""
    job = _get(job_id)
    if job["recipe_search"]["status"] != "done":
        raise HTTPException(409, "Recipe search has not completed yet.")
    groups = job.get("recipe_groups")
    if not groups:
        raise HTTPException(409, "No recipes are available yet - view the recipes first.")

    entries, seen = [], set()
    for g in groups:
        coordinate = maven_apply.artifact_coordinate_from_link(g["artifact"].get("artifact_link"))
        for rcp in g["recipes"]:
            if (rcp["name"], coordinate) in seen:
                continue
            seen.add((rcp["name"], coordinate))
            entries.append({"name": rcp["name"], "artifact": coordinate, "target_label": " + ".join(g["target_labels"]),
                            "status": "pending", "duration_seconds": None, "log_tail": None})
    if not entries:
        raise HTTPException(409, "The selected recipes contain nothing to apply.")

    with _LOCK:
        if job["apply"]["status"] == "running":
            return {"job_id": job_id, "status": "running"}
        job["apply"] = _stage("running")
        job["apply"]["started_at"] = time.time()
        job["apply_result"] = {"install": {"status": "pending", "success": None}, "recipes": entries, "recipes_failed": False, "build": None}
    threading.Thread(target=_run_apply, args=(job,), daemon=True).start()
    return {"job_id": job_id, "status": "running"}


@router.get("/jobs/{job_id}/download")
def download_project(job_id: str):
    """Zips the migrated project on disk (after `apply`) and returns it for download."""
    from fastapi.responses import FileResponse

    job = _get(job_id)
    if job["apply"]["status"] != "done":
        raise HTTPException(409, "Apply + build has not completed yet.")
    project_root = job.get("project_root")
    if not project_root or not Path(project_root).is_dir():
        raise HTTPException(404, "No migrated project is available for this job.")

    zip_base = job["workdir"] / "migrated_project"
    shutil.make_archive(str(zip_base), "zip", str(project_root))
    base_name = (Path(job["file_name"]).stem if job.get("file_name") else job_id) + "_migrated.zip"
    record_job(job, "DOWNLOAD_PREPARED", {"filename": base_name, "path": f"{zip_base}.zip"})
    return FileResponse(path=f"{zip_base}.zip", filename=base_name, media_type="application/zip")
