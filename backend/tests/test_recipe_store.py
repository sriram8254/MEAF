"""Offline tests for recipe_store persistence during recipe search and YAML loading."""
import base64
import io
import json
import time
import zipfile

from fastapi.testclient import TestClient

from app.code_analysis import agent_runner
from app.code_analysis.yaml_recipes import load_recipes
from app.main import app
from app.recipe_store import database, github_fetch, repository
from meaf_agents import discover_targets


SAMPLE_YAML = """---
type: specs.openrewrite.org/v1beta/recipe
name: org.openrewrite.java.migrate.UpgradeToJava21
displayName: Migrate to Java 21
description: Upgrade Java source and build files to Java 21.
recipeList:
  - org.openrewrite.java.migrate.UpgradeJavaVersion:
      version: 21
  - org.openrewrite.java.migrate.jakarta.JavaxMigrationToJakarta
"""


def _zip_bytes() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("pom.xml", "<project/>")
    return buf.getvalue()


def _wait(client: TestClient, job_id: str, stage: str) -> dict:
    for _ in range(200):
        data = client.get(f"/api/code-analysis/jobs/{job_id}").json()
        if data[stage]["status"] in ("done", "failed"):
            return data
        time.sleep(0.02)
    raise AssertionError(f"Timed out waiting for {stage}")


def _fake_github_get(calls: list[str]):
    encoded = base64.b64encode(SAMPLE_YAML.encode("utf-8")).decode("ascii")

    def fake_get(url: str) -> bytes:
        calls.append(url)
        if url == "https://api.github.com/repositories/350107865":
            return json.dumps({
                "id": 350107865,
                "name": "rewrite-migrate-java",
                "owner": {"login": "openrewrite"},
                "default_branch": "main",
            }).encode("utf-8")
        if url == "https://api.github.com/repos/openrewrite/rewrite-migrate-java":
            return json.dumps({
                "id": 350107865,
                "name": "rewrite-migrate-java",
                "owner": {"login": "openrewrite"},
                "default_branch": "main",
            }).encode("utf-8")
        if "/contents/src/main/resources/META-INF/rewrite/java-version-21.yml" in url:
            return json.dumps({
                "encoding": "base64",
                "content": encoded,
                "sha": "abc123blobsha",
            }).encode("utf-8")
        if "/commits?" in url:
            return json.dumps([
                {"commit": {"committer": {"date": "2026-11-01T12:00:00Z"}}}
            ]).encode("utf-8")
        raise AssertionError(f"Unexpected URL: {url}")

    return fake_get


def test_load_recipes_stores_api_contents_url_and_hits_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("MEAF_RECIPE_STORE_DIR", str(tmp_path / "store"))
    github_fetch._REPO_META_CACHE.clear()
    calls: list[str] = []
    monkeypatch.setattr(github_fetch, "_get", _fake_github_get(calls))

    api_link = (
        "https://api.github.com/repositories/350107865/contents/"
        "src/main/resources/META-INF/rewrite/java-version-21.yml"
        "?ref=4dde6cf24156d17ae2a20ff6ea1c5ee6860752ff"
    )
    parsed = load_recipes(api_link, "org.openrewrite.java.migrate.UpgradeToJava21")
    assert parsed["name"] == "org.openrewrite.java.migrate.UpgradeToJava21"
    assert len(parsed["recipes"]) == 2

    status = repository.store_status()
    assert status["counts"]["repositories"] == 1
    assert status["counts"]["yaml_files"] == 1
    assert status["counts"]["recipes"] == 1
    assert status["counts"]["sync_history"] == 1
    assert status["recent_history"][0]["event"] == "FETCHED"

    with database.connect() as conn:
        repo_row = conn.execute("SELECT github_owner, name, github_branch FROM repositories").fetchone()
        assert (repo_row["github_owner"], repo_row["name"], repo_row["github_branch"]) == (
            "openrewrite",
            "rewrite-migrate-java",
            "main",
        )
        recipe_row = conn.execute("SELECT name, display_name FROM recipes").fetchone()
        assert recipe_row["name"] == "org.openrewrite.java.migrate.UpgradeToJava21"

    # Second call with a blob URL for the same repo/path should hit SQLite cache
    calls.clear()
    blob_link = (
        "https://github.com/openrewrite/rewrite-migrate-java/blob/main/"
        "src/main/resources/META-INF/rewrite/java-version-21.yml"
    )
    parsed_again = load_recipes(blob_link, "org.openrewrite.java.migrate.UpgradeToJava21")
    assert parsed_again["name"] == "org.openrewrite.java.migrate.UpgradeToJava21"
    assert calls == []

    status_after = repository.store_status()
    assert status_after["counts"]["yaml_files"] == 1
    assert status_after["counts"]["sync_history"] == 2
    assert status_after["recent_history"][0]["event"] == "CACHE_HIT"


def test_recipe_search_stores_fetched_yaml_in_tables(tmp_path, monkeypatch):
    monkeypatch.setenv("MEAF_RECIPE_STORE_DIR", str(tmp_path / "store"))
    monkeypatch.setenv("MEAF_ADVISOR_LLM", "false")
    github_fetch._REPO_META_CACHE.clear()
    monkeypatch.setattr(github_fetch, "_get", _fake_github_get([]))

    profile = {
        "language": ["Java"],
        "language_versions": ["1.8"],
        "build_system": "Maven",
        "technologies": [],
        "dependencies": [],
        "modules": [],
    }
    monkeypatch.setattr(agent_runner, "run_detection", lambda zp, wd: (profile, "report"))
    monkeypatch.setattr(
        agent_runner,
        "run_target_discovery",
        lambda p: discover_targets(p, use_llm=False).model_dump(mode="json"),
    )
    monkeypatch.setattr(
        agent_runner,
        "run_recipe_picker",
        lambda p, t, wd: {
            "elapsed_seconds": 0.5,
            "token_usage": {"total_tokens": 10},
            "notes": "",
            "artifacts": [
                {
                    "recipe_id": "org.openrewrite.java.migrate.UpgradeToJava21",
                    "artifact_path": "src/main/resources/META-INF/rewrite/java-version-21.yml",
                    "artifact_link": (
                        "https://api.github.com/repositories/350107865/contents/"
                        "src/main/resources/META-INF/rewrite/java-version-21.yml"
                        "?ref=4dde6cf24156d17ae2a20ff6ea1c5ee6860752ff"
                    ),
                    "reason": "Exact match",
                    "match": "exact",
                    "confidence": "high",
                }
            ],
        },
    )

    client = TestClient(app)
    job_id = client.post("/api/code-analysis/jobs", files={"file": ("demo.zip", _zip_bytes())}).json()["job_id"]
    _wait(client, job_id, "analysis")
    _wait(client, job_id, "targets")

    resp = client.post(
        f"/api/code-analysis/jobs/{job_id}/recipe-search",
        json={"target_ids": ["java-21"], "custom_targets": []},
    )
    assert resp.status_code == 200
    search_job = _wait(client, job_id, "recipe_search")
    assert search_job["recipe_search"]["status"] == "done"

    store = client.get("/api/recipe-store/status").json()
    assert store["counts"] == {
        "repositories": 1,
        "yaml_files": 1,
        "recipes": 1,
        "sync_history": 1,
    }
    assert store["recent_history"][0]["event"] == "FETCHED"
    assert store["recent_history"][0]["repository"] == "openrewrite/rewrite-migrate-java"
