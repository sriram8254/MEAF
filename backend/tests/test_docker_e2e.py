"""REAL end-to-end Apply & Build in Docker (opt-in, needs Docker + internet access):

    $env:MEAF_RUN_DOCKER_E2E = "1"; uv run pytest tests/test_docker_e2e.py -s      (PowerShell)
    MEAF_RUN_DOCKER_E2E=1 uv run pytest tests/test_docker_e2e.py -s                 (bash)

Builds the runner image, downloads Temurin JDK 8 and 17 into a throw-away cache volume, builds a tiny
Java 8 Maven project, applies org.openrewrite.java.migrate.UpgradeToJava17 and builds the result with
JDK 17. A second run must report JDK cache hits. The cache volume is removed at the end of the test.
"""
import io
import json
import os
import subprocess
import time
import uuid
import zipfile

import pytest

from app.code_analysis import apply_service, docker_runner
from meaf_agents.common.run_logging import RunLog, bind_run

pytestmark = [
    pytest.mark.docker,
    pytest.mark.skipif(os.getenv("MEAF_RUN_DOCKER_E2E") != "1", reason="set MEAF_RUN_DOCKER_E2E=1 to run the real Docker test"),
]

POM = """<project xmlns="http://maven.apache.org/POM/4.0.0">
  <modelVersion>4.0.0</modelVersion>
  <groupId>demo</groupId><artifactId>demo</artifactId><version>1.0</version>
  <properties>
    <maven.compiler.source>1.8</maven.compiler.source>
    <maven.compiler.target>1.8</maven.compiler.target>
    <project.build.sourceEncoding>UTF-8</project.build.sourceEncoding>
  </properties>
</project>"""
APP = "package demo;\npublic class App {\n  public static void main(String[] a) { System.out.println(new Integer(42)); }\n}\n"


def make_job(tmp_path, recipe):
    job_dir = docker_runner.jobs_root() / f"e2e{uuid.uuid4().hex[:8]}"
    job_dir.mkdir(parents=True)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("demo/pom.xml", POM)
        z.writestr("demo/src/main/java/demo/App.java", APP)
    (job_dir / "source.zip").write_bytes(buf.getvalue())
    groups = [{"artifact": {"artifact_link": "https://github.com/openrewrite/rewrite-migrate-java/blob/main/x.yml"},
               "target_labels": ["Java 17"], "recipes": [{"name": recipe, "options": None}]}]
    return {"id": job_dir.name, "job_dir": job_dir, "zip_path": job_dir / "source.zip", "file_name": "demo.zip",
            "profile": {"language": ["Java"], "language_versions": ["Java 8"]},
            "selected_targets": [{"id": "java-17", "technology": "Java", "label": "Java 17 (LTS)", "to_version": "17"}],
            "run_log": RunLog(job_dir.name), "apply": {"status": "running", "error": None, "started_at": time.time(), "finished_at": None},
            "apply_result": apply_service.new_apply_state(apply_service.recipe_entries(groups))}


def test_real_docker_apply(tmp_path, monkeypatch):
    volume = f"meaf-e2e-{uuid.uuid4().hex[:6]}"
    monkeypatch.setenv("MEAF_DOCKER_CACHE_VOLUME", volume)
    try:
        job = make_job(tmp_path, "org.openrewrite.java.migrate.UpgradeToJava17")
        with bind_run(job["run_log"], "apply"):
            apply_service.run_apply(job)
        state = job["apply_result"]
        assert job["apply"]["status"] == "done", json.dumps(state["failure"], indent=2)
        assert {i["status"] for i in state["jdks"]["installs"]} == {"downloaded"}
        assert state["recipes"][0]["status"] == "done" and state["build"]["build_success"] is True
        pom = (job["job_dir"] / "project" / "demo" / "pom.xml").read_text()
        assert "17" in pom
        assert state["container"]["removed"] is True

        second = make_job(tmp_path, "org.openrewrite.java.migrate.UpgradeToJava17")
        with bind_run(second["run_log"], "apply"):
            apply_service.run_apply(second)
        assert {i["status"] for i in second["apply_result"]["jdks"]["installs"]} == {"cache_hit"}

        broken = make_job(tmp_path, "org.openrewrite.java.migrate.ThisRecipeDoesNotExist")
        with bind_run(broken["run_log"], "apply"):
            apply_service.run_apply(broken)
        assert broken["apply"]["status"] == "failed"
        assert broken["apply_result"]["recipes"][0]["status"] == "failed"
        assert broken["apply_result"]["failure"]["title"] == "Recipe 1 failed during OpenRewrite execution."
        assert subprocess.run(["docker", "volume", "inspect", volume], capture_output=True).returncode == 0
    finally:
        subprocess.run(["docker", "volume", "rm", "-f", volume], capture_output=True)
