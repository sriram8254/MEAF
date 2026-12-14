"""Apply & Build for one job: prepare the job folder, run the Docker runner, translate its progress into
the job's `apply_result` (read by the UI), the terminal and session.txt.

Kept free of FastAPI so it can be unit-tested and reused. routes.py only validates the request and starts
`run_apply(job)` on a background thread.
"""
from __future__ import annotations

import threading
import time
from pathlib import Path

from meaf_agents.common.config import env_int
from meaf_agents.common.run_logging import event

from .. import console
from . import docker_runner, maven_apply

_SLOTS = threading.BoundedSemaphore(max(1, env_int("MEAF_DOCKER_MAX_PARALLEL", 1)))

STAGE_LABELS = {
    "queued": "Waiting for another Apply job to finish",
    "preparing": "Preparing the job folder",
    "docker": "Starting the Docker container",
    "jdk": "Installing the required JDKs",
    "baseline": "Baseline build (original code)",
    "recipes": "Applying OpenRewrite recipes",
    "final_build": "Final build (migrated code)",
    "finished": "Finished",
}


# --------------------------------------------------------------------------- state
def recipe_entries(groups: list[dict]) -> list[dict]:
    """One entry per distinct (recipe, artifact) across the recipe groups, in target order."""
    entries, seen = [], set()
    for g in groups:
        coordinate = maven_apply.artifact_coordinate_from_link(g["artifact"].get("artifact_link"))
        for rcp in g["recipes"]:
            key = (rcp["name"], coordinate, repr(rcp.get("options")))
            if key in seen:
                continue
            seen.add(key)
            entries.append({
                "index": len(entries) + 1, "name": rcp["name"], "artifact": coordinate, "options": rcp.get("options"),
                "target_label": " + ".join(g["target_labels"]), "status": "pending", "duration_seconds": None,
                "log_tail": None, "summary": None, "explanation": None, "changed_files": None,
            })
    return entries


def new_apply_state(entries: list[dict]) -> dict:
    return {
        "status": "running",
        "stage": "queued",
        "stage_label": STAGE_LABELS["queued"],
        "jdks": {"source": None, "rewrite": None, "target": None, "reasons": {}, "installs": []},
        "install": {"status": "pending", "success": None},     # baseline build (field name kept for the API)
        "recipes": entries,
        "recipes_failed": False,
        "build": None,                                         # final build (field name kept for the API)
        "failure": None,
        "container": None,
        "duration_seconds": None,
        "log_file": None,
        "execution_log": None,
        "download_available": False,
    }


def _set_stage(state: dict, stage: str) -> None:
    state["stage"], state["stage_label"] = stage, STAGE_LABELS.get(stage, stage)


def _step_fields(step: dict) -> dict:
    return {
        "duration_seconds": step.get("seconds"),
        "log_tail": step.get("log_tail"),
        "summary": step.get("summary"),
        "explanation": step.get("explanation"),
        "errors": step.get("errors") or [],
        "jdk": step.get("jdk"),
    }


def _final_build(step: dict) -> dict:
    status = step.get("status")
    if status in (None, "pending", "skipped", "running"):
        return {"status": status or "pending", "build_success": None, "jdk": step.get("jdk"),
                "total_errors": 0, "total_warnings": 0, "total_deprecations": 0, "errors": [], "warnings": [],
                "deprecations": [], "build_time_seconds": None, "raw_output_tail": ""}
    parsed = maven_apply.parse_build_output(step.get("log_tail") or "", "", step.get("seconds") or 0.0,
                                            0 if status == "success" else (step.get("return_code") or 1))
    return {**parsed, "status": "done", **{k: v for k, v in _step_fields(step).items() if k != "log_tail"}}


# --------------------------------------------------------------------------- live events from the container
class _Tracker:
    def __init__(self, job: dict):
        self.job, self.state = job, job["apply_result"]
        self.total = len(self.state["recipes"])
        self.building_image = False

    def __call__(self, kind: str, data: dict) -> None:
        try:
            getattr(self, f"on_{kind}", self.on_other)(data)
        except Exception as exc:  # noqa: BLE001 - progress display must never break the run
            event("KEY_APPLY_PROGRESS_ERROR", {"event": kind, "error": str(exc)})

    def on_other(self, data: dict) -> None:
        pass

    def on_image_build_output(self, data: dict) -> None:
        if not self.building_image:
            self.building_image = True
            console.tag("DOCKER APPLY", "Building the runner image (first run only, this can take a few minutes)")
            event("KEY_DOCKER_IMAGE_BUILD", {"note": "runner image missing; building it"})

    def on_container_started(self, data: dict) -> None:
        self.state["container"] = {"name": data["container"], "image": data["image"],
                                   "cache_volume": data["cache_volume"], "removed": False}
        console.tag("DOCKER APPLY", f"Container created ({data['container']}, image {data['image']})")
        console.tag("DOCKER APPLY", f"Cache volume {data['cache_volume']} ({'reused' if data.get('cache_reused') else 'created'})")
        event("KEY_DOCKER_CONTAINER_CREATED", data)

    def on_jdk_started(self, data: dict) -> None:
        _set_stage(self.state, "jdk")

    def on_jdk_finished(self, data: dict) -> None:
        installs = self.state["jdks"]["installs"]
        installs[:] = [i for i in installs if i.get("feature") != data.get("feature")] + [data]
        label = {"cache_hit": "Cache hit", "downloaded": "Downloaded"}.get(data.get("status"), "Failed")
        detail = f" ({data.get('version')})" if data.get("version") else ""
        tail = f" - {data.get('error')}" if data.get("status") == "failed" else f" in {console.duration(data.get('seconds'))}"
        console.tag("JDK", f"Java {data.get('feature')} - {label}{detail}{tail}")
        event("KEY_JDK_RESULT", {k: data.get(k) for k in ("feature", "status", "version", "seconds", "error")})

    def on_step_started(self, data: dict) -> None:
        step = data.get("step")
        if step == "baseline":
            _set_stage(self.state, "baseline")
            self.state["install"] = {"status": "running", "success": None, "jdk": data.get("jdk")}
            console.tag("BASELINE BUILD", f"Started (Java {data.get('jdk')})")
        elif step == "recipe":
            _set_stage(self.state, "recipes")
            entry = self._entry(data.get("index"))
            if entry:
                entry["status"] = "applying"
            console.tag(f"RECIPE {data.get('index')}/{self.total}", f"Applying {data.get('name')}")
        elif step == "final_build":
            _set_stage(self.state, "final_build")
            self.state["build"] = {**_final_build({"status": "running", "jdk": data.get("jdk")})}
            console.tag("FINAL BUILD", f"Started (Java {data.get('jdk')})")
        event("KEY_STEP_STARTED", data)

    def on_step_finished(self, data: dict) -> None:
        step, ok = data.get("step"), data.get("status") in ("success", "done")
        took = console.duration(data.get("seconds"))
        why = f" - {data.get('summary')}" if not ok and data.get("summary") else ""
        if step == "baseline":
            self.state["install"] = {"status": "done", "success": ok, **_step_fields(data)}
            console.tag("BASELINE BUILD", f"Completed in {took}" if ok else f"Failed after {took}{why}")
        elif step == "recipe":
            entry = self._entry(data.get("index"))
            if entry:
                entry.update(status="done" if ok else "failed", changed_files=data.get("changed_files"), **{
                    k: v for k, v in _step_fields(data).items() if k != "log_tail"})
            changed = data.get("changed_files")
            extra = f" ({changed} file{'s' if changed != 1 else ''} changed)" if ok and changed else ""
            console.tag(f"RECIPE {data.get('index')}/{self.total}", f"Completed in {took}{extra}" if ok else f"Failed after {took}{why}")
        elif step == "final_build":
            self.state["build"] = _final_build({**data, "status": "success" if ok else "failed"})
            console.tag("FINAL BUILD", f"Completed in {took} - BUILD SUCCESS" if ok else f"Failed after {took}{why}")
        event("KEY_STEP_FINISHED", data)

    def on_container_timeout(self, data: dict) -> None:
        console.tag("DOCKER APPLY", f"Time limit of {console.duration(data.get('timeout_seconds'))} reached - stopping the container")
        event("KEY_DOCKER_TIMEOUT", data)

    def on_container_removed(self, data: dict) -> None:
        if self.state.get("container"):
            self.state["container"]["removed"] = True
        console.tag("DOCKER CLEANUP", "Container removed (cache volume kept)")
        event("KEY_DOCKER_CONTAINER_REMOVED", data)

    def on_container_remove_failed(self, data: dict) -> None:
        console.tag("DOCKER CLEANUP", f"Could not remove container {data.get('container')} - remove it with: docker rm -f {data.get('container')}")
        event("KEY_DOCKER_CONTAINER_REMOVE_FAILED", data)

    def on_runner_error(self, data: dict) -> None:
        console.tag("DOCKER APPLY", f"Runner error: {data.get('error')}")
        event("KEY_RUNNER_ERROR", data)

    def _entry(self, index) -> dict | None:
        return next((e for e in self.state["recipes"] if e["index"] == index), None)


# --------------------------------------------------------------------------- merge the final result.json
def _merge_result(state: dict, result: dict) -> None:
    state["jdks"]["installs"] = result.get("jdks", {}).get("installs", state["jdks"]["installs"])
    base = result.get("baseline") or {}
    if base.get("status") in ("success", "failed", "timeout"):
        state["install"] = {"status": "done", "success": base["status"] == "success", **_step_fields(base)}
    elif base.get("status") == "skipped":
        state["install"] = {"status": "skipped", "success": None}
    by_index = {r.get("index"): r for r in result.get("recipes") or []}
    for entry in state["recipes"]:
        got = by_index.get(entry["index"])
        if not got:
            continue
        status = got.get("status")
        entry["status"] = {"success": "done", "timeout": "failed"}.get(status, status)
        if status not in ("pending", "skipped"):
            entry.update(changed_files=got.get("changed_files"), **_step_fields(got))
    state["build"] = _final_build(result.get("final_build") or {})


def _close_running(state: dict, reason: str) -> None:
    """After a timeout or crash, nothing may stay 'running'/'applying'/'pending' in the UI."""
    for entry in state["recipes"]:
        if entry["status"] == "applying":
            entry.update(status="failed", summary=reason)
        elif entry["status"] == "pending":
            entry["status"] = "skipped"
    if state["install"].get("status") in ("pending", "running"):
        state["install"] = {"status": "skipped" if state["install"]["status"] == "pending" else "done",
                            "success": None if state["install"]["status"] == "pending" else False, "summary": reason}
    if not state.get("build") or state["build"].get("status") in ("pending", "running"):
        state["build"] = _final_build({"status": "skipped"})


def _failure_from_stage(state: dict, title: str, summary: str | None, explanation: str | None = None) -> dict:
    failing = next((e for e in state["recipes"] if e["status"] == "failed"), None)
    return {"stage": state.get("stage"), "title": title, "summary": summary, "explanation": explanation,
            "errors": [], "recipe_index": failing and failing["index"], "recipe_name": failing and failing["name"]}


# --------------------------------------------------------------------------- the whole Apply
def run_apply(job: dict, *, settings: docker_runner.DockerSettings | None = None) -> None:
    """Blocking. Mutates job['apply'] and job['apply_result']; never raises."""
    state = job["apply_result"]
    run_log = job.get("run_log")
    job_dir: Path = job["job_dir"]
    started = time.monotonic()
    project = Path(job.get("file_name") or job["id"]).stem
    state["log_file"] = str(run_log.path) if run_log else None
    tracker = _Tracker(job)
    console.say()
    console.tag("DOCKER APPLY", f"Started - job {job['id']} ({project}), {len(state['recipes'])} recipe(s)")
    event("KEY_APPLY_STARTED", {"recipes": [{k: e.get(k) for k in ("index", "name", "artifact", "options")} for e in state["recipes"]]})
    outcome: dict | None = None
    try:
        if not _SLOTS.acquire(blocking=False):
            console.tag("DOCKER APPLY", "Waiting for another Apply job to finish")
            _SLOTS.acquire()
        try:
            settings = settings or docker_runner.DockerSettings.from_env()
            _set_stage(state, "preparing")
            status = docker_runner.docker_status(settings)
            if not status["available"]:
                raise docker_runner.DockerError(f"Docker is not available: {status['error'] or 'the daemon did not answer'}. "
                                                "Start Docker Desktop / the Docker service and try again.")
            project_root = maven_apply.extract_project(job["zip_path"], job_dir / "project")
            jdks = maven_apply.select_jdks(job.get("profile"), job.get("selected_targets") or [], project_root)
            state["jdks"].update(source=jdks["source"], rewrite=jdks["rewrite"], target=jdks["target"], reasons=jdks["reasons"])
            console.tag("JDK", f"Required: source Java {jdks['source']}, OpenRewrite Java {jdks['rewrite']}, target Java {jdks['target']}")
            event("KEY_JDK_SELECTION", jdks)
            spec = maven_apply.build_job_spec(
                job_id=job["id"], project_name=project, job_dir=job_dir, project_root=project_root, jdks=jdks,
                recipes=state["recipes"], settings_mounted=bool(settings.maven_settings))
            for stale in ("result.json", "execution.log", "meaf-recipe-options.yml"):
                (job_dir / stale).unlink(missing_ok=True)
            maven_apply.write_job_spec(job_dir, spec)
            state["execution_log"] = str(job_dir / "execution.log")
            event("KEY_JOB_SPEC_WRITTEN", {"path": str(job_dir / "job.json"), "jdks": spec["jdks"], "timeouts": spec["timeouts"]})
            _set_stage(state, "docker")
            outcome = docker_runner.run_job(job_dir, spec, timeout=maven_apply.overall_timeout(spec), on_event=tracker,
                                            settings=settings)
        finally:
            _SLOTS.release()
        job["project_root"] = job_dir / "project"
        _finish(job, outcome)
    except docker_runner.DockerError as exc:
        _close_running(state, "Not run - Docker was not available.")
        state["failure"] = {"stage": "docker", "title": "The Docker runner could not be started.", "summary": str(exc),
                            "explanation": None, "errors": [], "recipe_index": None, "recipe_name": None}
    except Exception as exc:  # noqa: BLE001
        _close_running(state, "Not run - Apply stopped because of an internal error.")
        state["failure"] = {"stage": state.get("stage"), "title": "Apply & Build stopped because of an internal error.",
                            "summary": f"{type(exc).__name__}: {exc}", "explanation": None, "errors": [],
                            "recipe_index": None, "recipe_name": None}
    finally:
        _conclude(job, started)


def _finish(job: dict, outcome: dict) -> None:
    state = job["apply_result"]
    result = outcome.get("result")
    if result:
        _merge_result(state, result)
    if outcome.get("timed_out"):
        _close_running(state, "Stopped - the overall time limit was reached.")
        state["failure"] = _failure_from_stage(state, "Execution exceeded the time limit and was stopped.",
                                               "Raise MEAF_APPLY_TIMEOUT or the per-step MEAF_*_TIMEOUT values if the project needs longer.")
    elif not result or result.get("status") not in ("success", "failed"):
        _close_running(state, "Stopped - the runner did not finish.")
        state["failure"] = _failure_from_stage(state, "The Docker runner did not finish normally.", outcome.get("error"))
    elif result.get("status") == "failed":
        failure = result.get("failure") or {}
        state["failure"] = {"stage": failure.get("stage"), "title": failure.get("title") or "Execution failed.",
                            "summary": failure.get("summary"), "explanation": failure.get("explanation"),
                            "errors": failure.get("errors") or [], "recipe_index": failure.get("recipe_index"),
                            "recipe_name": failure.get("recipe_name")}
    elif outcome.get("exit_code") not in (0, None):
        state["failure"] = _failure_from_stage(state, "The container exited with an error.", f"Exit code {outcome['exit_code']}.")


def _conclude(job: dict, started: float) -> None:
    stage, state = job["apply"], job["apply_result"]
    run_log = job.get("run_log")
    success = state["failure"] is None
    state["recipes_failed"] = any(e["status"] == "failed" for e in state["recipes"])
    state["status"] = "success" if success else "failed"
    state["duration_seconds"] = round(time.monotonic() - started, 1)
    project_dir = job["job_dir"] / "project"
    state["download_available"] = project_dir.is_dir() and (success or any(e["status"] == "done" for e in state["recipes"]))
    _set_stage(state, "finished")
    stage["finished_at"] = time.time()
    stage["status"] = "done" if success else "failed"
    stage["error"] = None if success else " ".join(x for x in (state["failure"]["title"], state["failure"].get("summary")) if x)

    if run_log and not success:
        failing = next((e for e in state["recipes"] if e["status"] == "failed"), None)
        tail = (failing or {}).get("log_tail") or state["install"].get("log_tail") or (state.get("build") or {}).get("raw_output_tail")
        if tail:
            run_log.text_block("FAILED_STEP_LOG_TAIL", tail, stage="apply")
    event("KEY_APPLY_FINISHED", {"status": state["status"], "duration_seconds": state["duration_seconds"],
                                 "failure": state["failure"], "execution_log": state["execution_log"],
                                 "download_available": state["download_available"]})
    if success:
        console.tag("DOCKER APPLY", f"Execution completed successfully in {console.duration(state['duration_seconds'])}")
    else:
        failure = state["failure"]
        console.tag("DOCKER APPLY", f"Execution failed - {failure['title']}")
        if failure.get("summary"):
            console.tag("DOCKER APPLY", f"Reason: {failure['summary']}")
    console.block("JOB FINISHED", [
        ("Job ID", job["id"]),
        ("Status", "SUCCESS" if success else "FAILED"),
        ("Duration", console.duration(state["duration_seconds"])),
        ("Log file", state["log_file"] or "-"),
        ("Build log", state["execution_log"] or "-"),
    ])
