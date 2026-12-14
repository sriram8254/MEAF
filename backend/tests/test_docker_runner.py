"""Host-side Docker orchestration (docker_runner.py) and the full Apply service (apply_service.py),
driven through a fake `docker` CLI. The real-Docker variant is test_docker_e2e.py (opt-in)."""
import io
import json
import os
import time
import zipfile
from pathlib import Path

import pytest

from app.code_analysis import apply_service, docker_runner
from meaf_agents.common.run_logging import RunLog, bind_run
from tests.runner_fakes import install_fake_docker


@pytest.fixture()
def fake_docker(tmp_path, monkeypatch):
    cmd = install_fake_docker(tmp_path / "fakebin")
    state = tmp_path / "docker_state.json"
    monkeypatch.setenv("MEAF_DOCKER_CMD", cmd)
    monkeypatch.setenv("FAKE_DOCKER_STATE", str(state))
    monkeypatch.setenv("MEAF_DOCKER_CACHE_VOLUME", "meaf-test-cache")
    monkeypatch.delenv("FAKE_DOCKER_DOWN", raising=False)
    monkeypatch.delenv("FAKE_DOCKER_SCENARIO", raising=False)

    def read_state():
        return json.loads(state.read_text()) if state.exists() else {"images": [], "volumes": [], "containers": [], "calls": []}
    return read_state


def spec_for(job_id="job1"):
    return {"job_id": job_id, "jdks": {"source": 17, "rewrite": 17, "target": 17}, "recipes": [{"index": 1}],
            "timeouts": {"jdk_install": 1, "baseline": 1, "recipe": 1, "final_build": 1}}


def test_status_reports_a_stopped_daemon(fake_docker, monkeypatch):
    monkeypatch.setenv("FAKE_DOCKER_DOWN", "1")
    status = docker_runner.docker_status()
    assert status["available"] is False and "Cannot connect" in status["error"]


def test_missing_docker_binary_is_a_clear_error(monkeypatch):
    monkeypatch.setenv("MEAF_DOCKER_CMD", "definitely-not-docker-xyz")
    status = docker_runner.docker_status()
    assert status["available"] is False and "was not found" in status["error"]


def test_image_is_built_once_and_auto_build_can_be_disabled(fake_docker, monkeypatch):
    settings = docker_runner.DockerSettings.from_env()
    tag = docker_runner.ensure_image(settings)
    assert tag.startswith("meaf-runner:") and tag in fake_docker()["images"]
    assert docker_runner.ensure_image(settings) == tag
    assert sum(1 for c in fake_docker()["calls"] if c[:1] == ["build"]) == 1
    monkeypatch.setenv("MEAF_DOCKER_AUTO_BUILD", "false")
    monkeypatch.setenv("MEAF_DOCKER_IMAGE", "meaf-runner:missing")
    with pytest.raises(docker_runner.DockerError, match="docker build -t meaf-runner:missing"):
        docker_runner.ensure_image(docker_runner.DockerSettings.from_env())


def test_run_job_mounts_job_and_cache_streams_events_and_removes_the_container(fake_docker, tmp_path):
    job_dir = tmp_path / "jobs" / "job1"
    job_dir.mkdir(parents=True)
    events = []
    out = docker_runner.run_job(job_dir, spec_for(), timeout=60, on_event=lambda k, d: events.append(k))
    assert out["exit_code"] == 0 and out["result"]["status"] == "success" and out["removed"] is True
    assert out["cache_reused"] is False and out["output"] == ["some stray line"]
    kinds = [e for e in events if e != "image_build_output"]
    assert kinds[:3] == ["container_started", "runner_started", "jdk_finished"] and kinds[-1] == "container_removed"
    run = next(c for c in fake_docker()["calls"] if c[:1] == ["run"])
    assert f"type=bind,source={job_dir.resolve()},target=/job" in run
    assert "type=volume,source=meaf-test-cache,target=/cache" in run
    assert "--init" in run and "meaf.runner=1" in run
    if hasattr(os, "getuid"):
        assert run[run.index("--user") + 1] == f"{os.getuid()}:{os.getgid()}"
    assert fake_docker()["containers"] == []                  # container gone
    assert "meaf-test-cache" in fake_docker()["volumes"]       # cache volume kept
    again = docker_runner.run_job(job_dir, spec_for(), timeout=60, on_event=lambda k, d: None)
    assert again["cache_reused"] is True
    assert not any(c[:2] == ["volume", "rm"] for c in fake_docker()["calls"])


def test_missing_result_is_reported(fake_docker, tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_DOCKER_SCENARIO", "no_result")
    job_dir = tmp_path / "j"
    job_dir.mkdir()
    out = docker_runner.run_job(job_dir, spec_for(), timeout=60, on_event=lambda k, d: None)
    assert out["result"] is None and "without writing result.json" in out["error"]


def test_overall_timeout_kills_and_removes_the_container(fake_docker, tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_DOCKER_SCENARIO", "hang")
    job_dir = tmp_path / "j"
    job_dir.mkdir()
    events = []
    started = time.monotonic()
    out = docker_runner.run_job(job_dir, spec_for(), timeout=2, on_event=lambda k, d: events.append(k))
    assert out["timed_out"] is True and "container_timeout" in events and out["removed"] is True
    assert any(c[:1] == ["kill"] for c in fake_docker()["calls"])
    assert time.monotonic() - started < 25


def test_orphan_containers_are_removed(fake_docker, tmp_path):
    state = {"images": [], "volumes": ["meaf-test-cache"], "containers": ["meaf-apply-old-123456"], "calls": []}
    Path(os.environ["FAKE_DOCKER_STATE"]).write_text(json.dumps(state))
    assert docker_runner.cleanup_orphans() == ["meaf-apply-old-123456"]
    assert fake_docker()["volumes"] == ["meaf-test-cache"]


def test_old_job_folders_are_cleaned_but_active_ones_are_kept(tmp_path):
    root = tmp_path / "jobs"
    for name in ("old", "running", "new"):
        (root / name).mkdir(parents=True)
    past = time.time() - 10 * 3600
    os.utime(root / "old", (past, past))
    os.utime(root / "running", (past, past))
    removed = docker_runner.cleanup_old_jobs({"running"}, max_age_hours=5, root=root)
    assert removed == ["old"] and (root / "running").exists() and (root / "new").exists()


# --------------------------------------------------------------------------- apply_service end to end
def make_job(tmp_path: Path) -> dict:
    job_dir = tmp_path / "jobs" / "abc"
    job_dir.mkdir(parents=True)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("demo/pom.xml", "<project><properties><maven.compiler.source>1.8</maven.compiler.source></properties></project>")
    (job_dir / "source.zip").write_bytes(buf.getvalue())
    groups = [{"artifact": {"artifact_link": "https://github.com/openrewrite/rewrite-migrate-java/blob/main/x.yml"},
               "target_labels": ["Java 17"],
               "recipes": [{"name": "a.One", "options": {"version": 17}}, {"name": "a.Two", "options": None}, {"name": "a.One", "options": {"version": 17}}]}]
    entries = apply_service.recipe_entries(groups)
    return {"id": "abc", "job_dir": job_dir, "zip_path": job_dir / "source.zip", "file_name": "demo.zip",
            "profile": {"language": ["Java"], "language_versions": ["Java 8"]},
            "selected_targets": [{"id": "java-17", "technology": "Java", "label": "Java 17 (LTS)", "to_version": "17"}],
            "run_log": RunLog("abc"), "apply": {"status": "running", "error": None, "started_at": time.time(), "finished_at": None},
            "apply_result": apply_service.new_apply_state(entries)}


def run(job):
    with bind_run(job["run_log"], "apply"):
        apply_service.run_apply(job)


def test_recipe_entries_are_deduplicated_and_keep_options(tmp_path):
    job = make_job(tmp_path)
    assert [(e["index"], e["name"], e["options"]) for e in job["apply_result"]["recipes"]] == [(1, "a.One", {"version": 17}), (2, "a.Two", None)]


def test_apply_success(fake_docker, tmp_path, capsys):
    job = make_job(tmp_path)
    run(job)
    state = job["apply_result"]
    assert job["apply"]["status"] == "done" and job["apply"]["error"] is None and job["apply"]["finished_at"]
    assert state["status"] == "success" and state["stage"] == "finished" and state["download_available"] is True
    assert (state["jdks"]["source"], state["jdks"]["rewrite"], state["jdks"]["target"]) == (8, 17, 17)
    assert state["install"]["success"] is True and state["build"]["build_success"] is True
    assert state["recipes"][0]["status"] == "done" and state["container"]["removed"] is True
    spec = json.loads((job["job_dir"] / "job.json").read_text())
    assert spec["project_dir"] == "/job/project/demo" and spec["recipes"][0]["options"] == {"version": 17}
    out = capsys.readouterr().out
    for expected in ("[DOCKER APPLY] Started - job abc", "[DOCKER APPLY] Container created", "[JDK] Java 17 - Cache hit",
                     "[BASELINE BUILD] Started (Java 17)", "[DOCKER CLEANUP] Container removed (cache volume kept)",
                     "[DOCKER APPLY] Execution completed successfully", "Status    : SUCCESS"):
        assert expected in out, expected
    session = job["run_log"].path.read_text()
    assert "event=APPLY_STARTED" in session and "event=APPLY_FINISHED" in session and "event=JDK_SELECTION" in session


def test_apply_failure_is_reported_honestly(fake_docker, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("FAKE_DOCKER_SCENARIO", "failed")
    job = make_job(tmp_path)
    run(job)
    state = job["apply_result"]
    assert job["apply"]["status"] == "failed" and state["status"] == "failed"
    assert "Recipe 1 failed during OpenRewrite execution." in job["apply"]["error"]
    assert state["failure"]["recipe_index"] == 1 and state["recipes_failed"] is True
    assert [r["status"] for r in state["recipes"]] == ["failed", "pending"] or state["recipes"][1]["status"] in ("pending", "skipped")
    assert state["build"]["status"] == "skipped" and state["build"]["build_success"] is None
    assert "[DOCKER APPLY] Execution failed - Recipe 1 failed" in capsys.readouterr().out
    assert "event=FAILED_STEP_LOG_TAIL" in job["run_log"].path.read_text()


def test_apply_without_docker_fails_cleanly(fake_docker, tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_DOCKER_DOWN", "1")
    job = make_job(tmp_path)
    run(job)
    state = job["apply_result"]
    assert job["apply"]["status"] == "failed" and state["failure"]["stage"] == "docker"
    assert "Docker is not available" in state["failure"]["summary"]
    assert {r["status"] for r in state["recipes"]} == {"skipped"} and state["install"]["status"] == "skipped"
    assert state["download_available"] is False


def test_apply_timeout_closes_every_open_step(fake_docker, tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_DOCKER_SCENARIO", "hang")
    monkeypatch.setenv("MEAF_APPLY_TIMEOUT", "2")
    job = make_job(tmp_path)
    run(job)
    state = job["apply_result"]
    assert job["apply"]["status"] == "failed" and "time limit" in state["failure"]["title"]
    assert state["install"]["status"] == "done" and state["install"]["success"] is False
    assert {r["status"] for r in state["recipes"]} == {"skipped"}
