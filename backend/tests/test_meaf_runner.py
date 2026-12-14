"""The in-container runner (backend/docker/runner/meaf_runner.py), executed as a real process with a fake
`mvn` and a fake JDK distribution server. Covers JDK download/verification/caching, baseline build,
sequential recipes, stop-at-first-failure, recipe options, final build, result.json and execution.log.
The runner targets Linux containers, so these tests are skipped on Windows."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("fcntl")

from tests.runner_fakes import FakeJdkServer, install_fake_mvn  # noqa: E402

RUNNER = Path(__file__).resolve().parents[1] / "docker" / "runner" / "meaf_runner.py"


def make_job(tmp_path: Path, api_base: str, recipes=None, jdks=(8, 17, 21), timeouts=None) -> Path:
    job_dir = tmp_path / "job"
    (job_dir / "project").mkdir(parents=True, exist_ok=True)
    (job_dir / "project" / "pom.xml").write_text("<project/>")
    spec = {
        "schema_version": 1, "job_id": "abc123", "project_name": "demo",
        "project_dir": str(job_dir / "project"),
        "jdks": {"source": jdks[0], "rewrite": jdks[1], "target": jdks[2]},
        "jdk_source": {"api_base": api_base, "vendor": "eclipse", "image_type": "jdk", "jvm_impl": "hotspot"},
        "cache_dir": str(tmp_path / "cache"),
        "maven": {"repo_local": str(tmp_path / "cache" / "m2"), "settings": None, "batch_flags": ["--batch-mode"]},
        "baseline": {"jdk": "source", "goals": ["clean", "install"], "flags": ["-DskipTests"]},
        "rewrite": {"plugin": "org.openrewrite.maven:rewrite-maven-plugin", "version": "6.39.0", "goal": "run", "jdk": "rewrite"},
        "recipes": recipes if recipes is not None else [
            {"index": 1, "name": "org.openrewrite.java.migrate.UpgradeJavaVersion", "artifact": "org.openrewrite.recipe:rewrite-migrate-java:LATEST", "options": {"version": 21}},
            {"index": 2, "name": "org.openrewrite.java.migrate.lang.StringRulesRecipes", "artifact": "org.openrewrite.recipe:rewrite-migrate-java:LATEST", "options": None},
            {"index": 3, "name": "org.openrewrite.java.migrate.util.SequencedCollection", "artifact": "org.openrewrite.recipe:rewrite-migrate-java:LATEST", "options": None},
        ],
        "final_build": {"jdk": "target", "goals": ["clean", "install"], "flags": ["-DskipTests"]},
        "timeouts": timeouts or {"jdk_install": 60, "baseline": 60, "recipe": 60, "final_build": 60},
        "log_tail_lines": 50,
    }
    (job_dir / "job.json").write_text(json.dumps(spec))
    return job_dir


def run_runner(tmp_path: Path, job_dir: Path, **env) -> tuple[int, list[dict], dict, list[dict]]:
    bin_dir = tmp_path / "bin"
    install_fake_mvn(bin_dir)
    calls = tmp_path / "mvn_calls.jsonl"
    calls.unlink(missing_ok=True)
    full_env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "FAKE_MVN_LOG": str(calls), **env}
    proc = subprocess.run([sys.executable, str(RUNNER), str(job_dir / "job.json")], capture_output=True, text=True, env=full_env, timeout=120)
    events = [json.loads(line[len("@@MEAF@@ "):]) for line in proc.stdout.splitlines() if line.startswith("@@MEAF@@ ")]
    result = json.loads((job_dir / "result.json").read_text())
    mvn = [json.loads(line) for line in calls.read_text().splitlines()] if calls.exists() else []
    return proc.returncode, events, result, mvn


def test_success_path_installs_jdks_runs_every_step_in_order_and_writes_results(tmp_path):
    with FakeJdkServer() as jdk_server:
        job_dir = make_job(tmp_path, jdk_server.public_base)
        code, events, result, mvn = run_runner(tmp_path, job_dir)
    assert code == 0, result
    assert result["status"] == "success" and result["failure"] is None and result["duration_seconds"] is not None
    assert sorted(jdk_server.downloads) == [8, 17, 21]
    assert {i["feature"]: i["status"] for i in result["jdks"]["installs"]} == {8: "downloaded", 17: "downloaded", 21: "downloaded"}
    # baseline with JDK 8, three recipes with JDK 17, final build with JDK 21
    homes = [Path(c["java_home"]).parent.name for c in mvn]
    assert homes == ["8", "17", "17", "17", "21"]
    assert mvn[0]["args"][-3:] == ["clean", "install", "-DskipTests"]
    assert [a for a in mvn[1]["args"] if a.startswith("-Drewrite.activeRecipes=")] == ["-Drewrite.activeRecipes=meaf.job.Recipe1"]
    assert any(a.startswith("-Drewrite.configLocation=") for a in mvn[1]["args"])
    assert "-Drewrite.activeRecipes=org.openrewrite.java.migrate.lang.StringRulesRecipes" in mvn[2]["args"]
    options = (job_dir / "meaf-recipe-options.yml").read_text()
    assert '"org.openrewrite.java.migrate.UpgradeJavaVersion": {' in options and '"version": 21' in options
    assert [r["status"] for r in result["recipes"]] == ["done", "done", "done"]
    assert result["recipes"][0]["changed_files"] == 2
    assert result["baseline"]["status"] == "success" and result["final_build"]["status"] == "success"
    names = [e["event"] for e in events]
    assert names[0] == "runner_started" and names[-1] == "runner_finished"
    assert [e["index"] for e in events if e["event"] == "step_started" and e["step"] == "recipe"] == [1, 2, 3]
    log = (job_dir / "execution.log").read_text()
    assert "BASELINE BUILD (Java 8)" in log and "RECIPE 3/3" in log and "FINAL BUILD (Java 21)" in log


def test_second_run_reuses_the_cached_jdks(tmp_path):
    with FakeJdkServer() as jdk_server:
        job_dir = make_job(tmp_path, jdk_server.public_base)
        run_runner(tmp_path, job_dir)
        first = list(jdk_server.downloads)
        code, _, result, _ = run_runner(tmp_path, job_dir)
    assert code == 0
    assert jdk_server.downloads == first                       # nothing downloaded the second time
    assert {i["status"] for i in result["jdks"]["installs"]} == {"cache_hit"}


def test_failed_recipe_stops_the_run_and_is_never_reported_as_success(tmp_path):
    with FakeJdkServer() as jdk_server:
        job_dir = make_job(tmp_path, jdk_server.public_base)
        code, events, result, mvn = run_runner(tmp_path, job_dir, FAKE_MVN_FAIL="StringRulesRecipes")
    assert code == 1
    assert result["status"] == "failed"
    assert [r["status"] for r in result["recipes"]] == ["done", "failed", "skipped"]
    assert result["final_build"]["status"] == "skipped"
    assert len(mvn) == 3                                       # baseline + recipe 1 + recipe 2, nothing after
    failure = result["failure"]
    assert failure["stage"] == "recipe" and failure["recipe_index"] == 2
    assert failure["title"] == "Recipe 2 failed during OpenRewrite execution."
    assert failure["summary"].startswith("Failed to execute goal") and "Help 1" not in failure["summary"]
    assert "recipe name was not found" in failure["explanation"]
    assert events[-1] == {**events[-1], "event": "runner_finished", "status": "failed"}


def test_baseline_failure_stops_before_any_recipe(tmp_path):
    with FakeJdkServer() as jdk_server:
        job_dir = make_job(tmp_path, jdk_server.public_base)
        code, _, result, mvn = run_runner(tmp_path, job_dir, FAKE_MVN_FAIL="clean install -DskipTests")
    assert code == 1 and result["failure"]["stage"] == "baseline"
    assert len(mvn) == 1 and {r["status"] for r in result["recipes"]} == {"skipped"}


def test_jdk_checksum_mismatch_is_rejected(tmp_path):
    with FakeJdkServer(bad_checksum={21}) as jdk_server:
        job_dir = make_job(tmp_path, jdk_server.public_base)
        code, _, result, mvn = run_runner(tmp_path, job_dir)
    assert code == 1 and result["failure"]["stage"] == "jdk" and mvn == []
    bad = next(i for i in result["jdks"]["installs"] if i["feature"] == 21)
    assert bad["status"] == "failed" and "checksum mismatch" in bad["error"]
    assert not (tmp_path / "cache" / "jdks" / "21" / "meaf-jdk.json").exists()


def test_jdk_reporting_the_wrong_version_is_rejected(tmp_path):
    with FakeJdkServer(wrong_version={17: 11}) as jdk_server:
        job_dir = make_job(tmp_path, jdk_server.public_base)
        code, _, result, _ = run_runner(tmp_path, job_dir)
    assert code == 1
    assert "expected Java 17" in next(i for i in result["jdks"]["installs"] if i["feature"] == 17)["error"]


def test_step_timeout_is_enforced(tmp_path):
    with FakeJdkServer() as jdk_server:
        job_dir = make_job(tmp_path, jdk_server.public_base, timeouts={"jdk_install": 60, "baseline": 60, "recipe": 1, "final_build": 60})
        code, _, result, _ = run_runner(tmp_path, job_dir, FAKE_MVN_SLEEP="5", FAKE_MVN_SLEEP_ON="StringRulesRecipes")
    assert code == 1
    assert result["recipes"][1]["status"] == "timeout"
    assert "time limit" in result["failure"]["explanation"]


def test_broken_job_file_exits_with_code_2(tmp_path):
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    (job_dir / "job.json").write_text("{not json")
    proc = subprocess.run([sys.executable, str(RUNNER), str(job_dir / "job.json")], capture_output=True, text=True, timeout=30)
    assert proc.returncode == 2 and "runner_error" in proc.stdout
