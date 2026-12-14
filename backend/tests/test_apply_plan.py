"""job.json planning: JDK selection, recipe coordinates, safe extraction, build-output parsing."""
import io
import json
import zipfile
from pathlib import Path

import pytest

from app.code_analysis import maven_apply


def target(id_, technology, to_version, requires=()):
    return {"id": id_, "technology": technology, "label": f"{technology} {to_version}", "to_version": to_version,
            "requires": [{"technology": t, "min_version": v} for t, v in requires]}


JAVA8 = {"language": ["Java"], "language_versions": ["Java 8"]}


def test_java_8_to_21_uses_three_different_jdks():
    jdks = maven_apply.select_jdks(JAVA8, [target("java-21", "Java", "21")])
    assert (jdks["source"], jdks["rewrite"], jdks["target"]) == (8, 21, 21)
    assert "detected" in jdks["reasons"]["source"]


def test_rewrite_jdk_is_at_least_17_and_target_follows_framework_requirements():
    jdks = maven_apply.select_jdks(JAVA8, [target("spring-boot-3.2", "Spring Boot", "3.2", requires=[("Java", "17")])])
    assert (jdks["source"], jdks["rewrite"], jdks["target"]) == (8, 17, 17)
    assert "requires Java 17" in jdks["reasons"]["target"]


def test_without_a_java_target_the_project_keeps_its_level():
    jdks = maven_apply.select_jdks({"language": ["Java"], "language_versions": ["Java 11"]}, [target("junit", "JUnit", "5")])
    assert (jdks["source"], jdks["rewrite"], jdks["target"]) == (11, 17, 11)


def test_non_lts_levels_round_up_and_pom_is_the_fallback(tmp_path):
    (tmp_path / "pom.xml").write_text("<project><properties><maven.compiler.release>13</maven.compiler.release></properties></project>")
    jdks = maven_apply.select_jdks({"language": ["Java"]}, [], tmp_path)
    assert jdks["source"] == 17 and "pom.xml" in jdks["reasons"]["source"]


def test_unknown_version_uses_the_configurable_default(monkeypatch):
    monkeypatch.setenv("MEAF_DEFAULT_SOURCE_JDK", "11")
    assert maven_apply.select_jdks(None, [])["source"] == 11


def test_env_overrides_win(monkeypatch):
    monkeypatch.setenv("MEAF_REWRITE_JDK", "25")
    monkeypatch.setenv("MEAF_TARGET_JDK", "25")
    jdks = maven_apply.select_jdks(JAVA8, [target("java-17", "Java", "17")])
    assert (jdks["rewrite"], jdks["target"]) == (25, 25)


def test_job_spec_uses_container_paths_and_keeps_recipe_options(tmp_path):
    job_dir = tmp_path / "job"
    root = job_dir / "project" / "demo"
    root.mkdir(parents=True)
    recipes = [{"name": "a.B", "artifact": "org.openrewrite.recipe:rewrite-migrate-java:LATEST", "options": {"version": 21}, "target_label": "Java 21"}]
    spec = maven_apply.build_job_spec(job_id="j1", project_name="demo", job_dir=job_dir, project_root=root,
                                      jdks={"source": 8, "rewrite": 21, "target": 21}, recipes=recipes, settings_mounted=False)
    assert spec["project_dir"] == "/job/project/demo"
    assert spec["maven"]["repo_local"] == "/cache/m2/repository" and spec["maven"]["settings"] is None
    assert spec["recipes"][0] == {"index": 1, "name": "a.B", "artifact": recipes[0]["artifact"], "options": {"version": 21}, "target_label": "Java 21"}
    assert "-Dmaven.compiler.failOnError=false" not in spec["final_build"]["flags"]    # compile errors must fail the build
    assert maven_apply.overall_timeout(spec) == 900 * 2 + 900 + 900 + 900 + 120
    path = maven_apply.write_job_spec(job_dir, spec)
    assert json.loads(path.read_text())["job_id"] == "j1"


def test_artifact_coordinate_from_link():
    link = "https://github.com/openrewrite/rewrite-spring/blob/main/src/main/resources/META-INF/rewrite/spring-boot-30.yml"
    assert maven_apply.artifact_coordinate_from_link(link) == "org.openrewrite.recipe:rewrite-spring:LATEST"
    assert maven_apply.artifact_coordinate_from_link(None) == "org.openrewrite.recipe:rewrite-migrate-java:LATEST"


def _zip(tmp_path: Path, entries: dict[str, str]) -> Path:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, text in entries.items():
            z.writestr(name, text)
    path = tmp_path / "src.zip"
    path.write_bytes(buf.getvalue())
    return path


def test_extract_finds_the_nested_root_and_replaces_an_older_copy(tmp_path):
    dest = tmp_path / "project"
    dest.mkdir()
    (dest / "stale.txt").write_text("old")
    root = maven_apply.extract_project(_zip(tmp_path, {"demo/pom.xml": "<project/>", "demo/src/A.java": "class A {}"}), dest)
    assert root == dest / "demo" and not (dest / "stale.txt").exists()


def test_extract_rejects_zip_slip(tmp_path):
    with pytest.raises(ValueError, match="Unsafe entry"):
        maven_apply.extract_project(_zip(tmp_path, {"../evil.txt": "x"}), tmp_path / "project")


def test_build_success_text_cannot_hide_a_failing_exit_code():
    parsed = maven_apply.parse_build_output("[INFO] BUILD SUCCESS", "", 1.0, 1)
    assert parsed["build_success"] is False
    parsed = maven_apply.parse_build_output("[ERROR] /p/src/A.java:[3,5] cannot find symbol\n[INFO] BUILD FAILURE", "", 2.0, 1)
    assert parsed["total_errors"] == 1 and parsed["errors"][0]["line"] == 3
