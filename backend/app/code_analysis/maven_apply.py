"""Planning for the Docker-based Apply & Build step.

Nothing here runs Maven. This module prepares everything the Docker runner needs:

  * a safe copy of the uploaded project inside the job folder (zip-slip protected),
  * the Maven coordinate of each recipe artifact (derived from the GitHub link the recipe agent found),
  * the three JDK versions (source / OpenRewrite execution / target),
  * the job.json specification that the container executes,
  * parsing of the final Maven build output for the UI.

The actual execution happens inside the container (backend/docker/runner/meaf_runner.py),
orchestrated by docker_runner.py.
"""
from __future__ import annotations

import os
import re
import shutil
import zipfile
from pathlib import Path, PurePosixPath

from meaf_agents.common.config import env_bool, env_int, env_str
from meaf_agents.common.versions import language_version, parse_version
from meaf_agents.target_advisor.catalog import language_versions_for
from meaf_agents.version_detection.models import CurrentWorkspaceProfile

JOB_SPEC_VERSION = 1
CONTAINER_JOB_DIR = "/job"
CONTAINER_CACHE_DIR = "/cache"
CONTAINER_SETTINGS = "/config/settings.xml"

# Eclipse Temurin publishes these long-term-support feature releases. A project that asks for a
# non-LTS level (e.g. 9, 13, 23) is built with the next LTS, which can still compile it with --release.
LTS_JDKS = (8, 11, 17, 21, 25)
# rewrite-maven-plugin and current OpenRewrite recipe artifacts need at least Java 17 to run.
MIN_REWRITE_JDK = 17


# ---------------------------------------------------------------------------
# Project extraction / root detection
# ---------------------------------------------------------------------------
def extract_project(zip_path: Path, dest: Path) -> Path:
    """Extract the uploaded zip into `dest` (replacing any earlier copy) and return the project root.
    Entries that would escape `dest` (zip-slip) are rejected."""
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    base = dest.resolve()
    with zipfile.ZipFile(zip_path) as zf:
        for member in zf.infolist():
            target = (dest / member.filename).resolve()
            if target != base and base not in target.parents:
                raise ValueError(f"Unsafe entry in the uploaded zip: {member.filename}")
        zf.extractall(dest)
    return find_project_root(dest)


def find_project_root(workspace: Path) -> Path:
    if (workspace / "pom.xml").exists():
        return workspace
    for child in sorted(workspace.iterdir()):
        if child.is_dir() and (child / "pom.xml").exists():
            return child
    if (workspace / "build.gradle").exists() or (workspace / "build.gradle.kts").exists():
        return workspace
    for child in sorted(workspace.iterdir()):
        if child.is_dir() and ((child / "build.gradle").exists() or (child / "build.gradle.kts").exists()):
            return child
    return workspace


# ---------------------------------------------------------------------------
# Recipe artifact coordinate (repo "rewrite-migrate-java" -> org.openrewrite.recipe:rewrite-migrate-java)
# ---------------------------------------------------------------------------
_BLOB = re.compile(r"^https://github\.com/[^/]+/([^/]+)/blob/")

# "LATEST" resolves to whatever OpenRewrite has published *today*, while REWRITE_PLUGIN_VERSION
# below stays pinned until someone bumps it by hand. When the two drift apart - an old plugin
# paired with a brand-new recipe module - the recipe module can be built against a newer
# rewrite-core than the plugin ships, and a recipe run fails with an internal error that has
# nothing to do with the project being migrated (OpenRewrite's own docs call this out: align
# module versions with the rewrite-recipe-bom rather than mixing a pinned plugin with LATEST).
#
# So each recipe module MEAF talks to gets its own pinned, known-compatible version here instead
# of "LATEST". Override any one of them with MEAF_RECIPE_VERSION_<REPO IN SCREAMING_SNAKE_CASE>
# (e.g. MEAF_RECIPE_VERSION_REWRITE_MIGRATE_JAVA=3.41.0), or override the fallback used for a repo
# this table doesn't know about with MEAF_RECIPE_ARTIFACT_VERSION.
#
# These pins were verified against Maven Central as compatible with REWRITE_PLUGIN_VERSION below
# on 2026-12-11. OpenRewrite ships new recipe-module releases frequently; re-check
# https://central.sonatype.com/artifact/org.openrewrite.recipe/<repo> every so often and bump
# both the plugin and these pins together rather than independently.
_RECIPE_MODULE_VERSION_PINS: dict[str, str] = {
    "rewrite-migrate-java": "3.41.0",
    "rewrite-spring": "6.35.0",
}


def artifact_coordinate_from_link(artifact_link: str) -> str:
    m = _BLOB.match(artifact_link or "")
    repo = m.group(1) if m else "rewrite-migrate-java"
    env_key = "MEAF_RECIPE_VERSION_" + re.sub(r"[^A-Z0-9]+", "_", repo.upper()).strip("_")
    fallback = _RECIPE_MODULE_VERSION_PINS.get(repo, env_str("MEAF_RECIPE_ARTIFACT_VERSION", "LATEST"))
    version = env_str(env_key, fallback)
    return f"org.openrewrite.recipe:{repo}:{version}"


# ---------------------------------------------------------------------------
# JDK selection
# ---------------------------------------------------------------------------
def _lts_at_least(feature: int) -> int:
    return next((v for v in LTS_JDKS if v >= feature), LTS_JDKS[-1])


def _java_feature(raw: str | None) -> int | None:
    version = parse_version(language_version("Java", raw))
    return version[0] if version else None


_POM_JAVA = re.compile(
    r"<(?:maven\.compiler\.release|maven\.compiler\.source|maven\.compiler\.target|java\.version|release|source|target)>"
    r"\s*([0-9.]+)\s*<"
)


def _pom_java_version(project_root: Path | None) -> int | None:
    pom = project_root / "pom.xml" if project_root else None
    if not pom or not pom.is_file():
        return None
    found = [_java_feature(m.group(1)) for m in _POM_JAVA.finditer(pom.read_text(encoding="utf-8", errors="replace"))]
    found = [f for f in found if f]
    return min(found) if found else None


def _profile_java_version(profile: dict | None) -> int | None:
    if not profile:
        return None
    try:
        versions = language_versions_for(CurrentWorkspaceProfile(**profile), "java")
    except Exception:  # noqa: BLE001 - a malformed profile must not block the apply step
        return None
    return min(v[0] for v in versions) if versions else None


def _env_jdk(name: str) -> int | None:
    raw = env_str(name)
    return int(raw) if raw.isdigit() else None


def select_jdks(profile: dict | None, targets: list[dict], project_root: Path | None = None) -> dict:
    """Decide which JDK runs each phase.

    source  : builds the untouched project (baseline). Detected Java level, rounded up to an LTS.
    target  : builds the migrated project. The Java target the user selected, or the highest Java
              version another selected target requires (e.g. Spring Boot 3 needs Java 17).
    rewrite : runs OpenRewrite. `rewrite:run` compiles the project while earlier recipes may already
              have raised its Java level, so it needs max(source, target) and at least Java 17.
    Every value can be forced with MEAF_SOURCE_JDK / MEAF_REWRITE_JDK / MEAF_TARGET_JDK.
    """
    reasons: dict[str, str] = {}

    detected = _profile_java_version(profile)
    if detected:
        reasons["source"] = f"Java {detected} detected by the analysis"
    else:
        detected = _pom_java_version(project_root)
        if detected:
            reasons["source"] = f"Java {detected} declared in pom.xml"
    if not detected:
        detected = env_int("MEAF_DEFAULT_SOURCE_JDK", 17)
        reasons["source"] = f"Java version not detected; using the default (MEAF_DEFAULT_SOURCE_JDK={detected})"
    source = _env_jdk("MEAF_SOURCE_JDK") or _lts_at_least(detected)
    if _env_jdk("MEAF_SOURCE_JDK"):
        reasons["source"] = "forced by MEAF_SOURCE_JDK"
    elif source != detected:
        reasons["source"] += f"; built with the next LTS, Java {source}"

    wanted: list[tuple[int, str]] = []
    for t in targets:
        if str(t.get("technology", "")).strip().lower() == "java":
            feature = _java_feature(t.get("to_version"))
            if feature:
                wanted.append((feature, f"selected target {t.get('label') or 'Java ' + str(feature)}"))
        for req in t.get("requires") or []:
            if str(req.get("technology", "")).strip().lower() == "java":
                feature = _java_feature(req.get("min_version"))
                if feature:
                    wanted.append((feature, f"{t.get('label')} requires Java {feature}+"))
    if wanted:
        feature, why = max(wanted, key=lambda w: w[0])
        target = _lts_at_least(max(feature, source))
        reasons["target"] = why if target == feature else f"{why}; using Java {target}"
    else:
        target = source
        reasons["target"] = "no Java target selected; the project keeps its Java level"
    if _env_jdk("MEAF_TARGET_JDK"):
        target = _env_jdk("MEAF_TARGET_JDK")
        reasons["target"] = "forced by MEAF_TARGET_JDK"

    rewrite = _env_jdk("MEAF_REWRITE_JDK") or _lts_at_least(max(MIN_REWRITE_JDK, source, target))
    reasons["rewrite"] = (
        "forced by MEAF_REWRITE_JDK" if _env_jdk("MEAF_REWRITE_JDK")
        else f"OpenRewrite needs Java {MIN_REWRITE_JDK}+ and must compile both the original and the migrated code"
    )
    return {"source": source, "rewrite": rewrite, "target": target, "reasons": reasons}


# ---------------------------------------------------------------------------
# job.json
# ---------------------------------------------------------------------------
def timeouts() -> dict:
    return {
        "jdk_install": env_int("MEAF_JDK_INSTALL_TIMEOUT", 900),
        "baseline": env_int("MEAF_BASELINE_TIMEOUT", 900),
        "recipe": env_int("MEAF_RECIPE_APPLY_TIMEOUT", 900),
        "final_build": env_int("MEAF_FINAL_BUILD_TIMEOUT", 900),
    }


def overall_timeout(spec: dict) -> int:
    """Backstop for the whole container: every step at its limit, plus slack. MEAF_APPLY_TIMEOUT overrides."""
    forced = env_int("MEAF_APPLY_TIMEOUT", 0)
    if forced > 0:
        return forced
    t = spec["timeouts"]
    jdks = len({spec["jdks"]["source"], spec["jdks"]["rewrite"], spec["jdks"]["target"]})
    return t["jdk_install"] * jdks + t["baseline"] + t["recipe"] * len(spec["recipes"]) + t["final_build"] + 120


def build_job_spec(*, job_id: str, project_name: str, job_dir: Path, project_root: Path, jdks: dict,
                   recipes: list[dict], settings_mounted: bool) -> dict:
    """Everything the container needs, using container paths (/job, /cache)."""
    rel = PurePosixPath(*project_root.resolve().relative_to(job_dir.resolve()).parts)
    skip_tests = env_bool("BUILD_SKIP_TESTS", True)
    build_flags = ["-DskipTests"] if skip_tests else []
    return {
        "schema_version": JOB_SPEC_VERSION,
        "job_id": job_id,
        "project_name": project_name,
        "project_dir": str(PurePosixPath(CONTAINER_JOB_DIR) / rel),
        "jdks": {"source": jdks["source"], "rewrite": jdks["rewrite"], "target": jdks["target"]},
        "jdk_reasons": jdks.get("reasons", {}),
        "jdk_source": {
            "api_base": env_str("MEAF_JDK_API_BASE", "https://api.adoptium.net").rstrip("/"),
            "vendor": "eclipse",
            "image_type": "jdk",
            "jvm_impl": "hotspot",
        },
        "cache_dir": CONTAINER_CACHE_DIR,
        "maven": {
            "repo_local": f"{CONTAINER_CACHE_DIR}/m2/repository",
            "settings": CONTAINER_SETTINGS if settings_mounted else None,
            "batch_flags": ["--batch-mode", "--no-transfer-progress"],
        },
        "baseline": {"jdk": "source", "goals": ["clean", "install"], "flags": build_flags},
        "rewrite": {
            "plugin": env_str("REWRITE_MAVEN_PLUGIN", "org.openrewrite.maven:rewrite-maven-plugin"),
            # Keep this in step with _RECIPE_MODULE_VERSION_PINS above - both were verified
            # together against Maven Central on 2026-12-11. Bumping one without the other
            # reintroduces the version-skew failures this pinning exists to avoid.
            "version": env_str("REWRITE_PLUGIN_VERSION", "6.46.1"),
            "goal": "run",
            "jdk": "rewrite",
        },
        "recipes": [
            {
                "index": i,
                "name": r["name"],
                "artifact": r["artifact"],
                "options": r.get("options") or None,
                "target_label": r.get("target_label"),
            }
            for i, r in enumerate(recipes, start=1)
        ],
        "final_build": {
            "jdk": "target",
            "goals": ["clean", "install"],
            "flags": build_flags + ["-Dmaven.compiler.showWarnings=true", "-Dmaven.compiler.showDeprecation=true"],
        },
        "timeouts": timeouts(),
        "log_tail_lines": 200,
    }


def write_job_spec(job_dir: Path, spec: dict) -> Path:
    import json

    path = job_dir / "job.json"
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(spec, indent=2), encoding="utf-8")
    os.replace(tmp, path)
    return path


# ---------------------------------------------------------------------------
# Final build output parsing (unchanged regexes, fed with the container's build log)
# ---------------------------------------------------------------------------
_PATTERNS = {
    "maven_error": re.compile(r"\[ERROR\]\s+(.+\.java):\[(\d+),(\d+)\]\s+(.+)"),
    "maven_warning": re.compile(r"\[WARNING\]\s+(.+\.java):\[(\d+),(\d+)\]\s+(.+)"),
    "javac_error": re.compile(r"(.+\.java):(\d+):\s+error:\s+(.+)"),
    "javac_warning": re.compile(r"(.+\.java):(\d+):\s+warning:\s+(.+)"),
    "deprecation": re.compile(r"(.+\.java):(\d+):\s+warning:\s+\[deprecation\]\s+(.+)"),
    "build_success": re.compile(r"\[INFO\]\s+BUILD\s+SUCCESS"),
    "build_failure": re.compile(r"\[INFO\]\s+BUILD\s+FAILURE"),
}


def parse_build_output(stdout: str, stderr: str, duration: float, return_code: int) -> dict:
    raw = (stdout or "") + "\n" + (stderr or "")
    errors, warnings, deprecations = [], [], []
    seen_e, seen_w, seen_d = set(), set(), set()
    build_success = return_code == 0

    for line in raw.splitlines():
        s = line.strip()
        if not s:
            continue
        if _PATTERNS["build_success"].search(s):
            build_success = return_code == 0
        elif _PATTERNS["build_failure"].search(s):
            build_success = False

        m = _PATTERNS["deprecation"].search(s)
        if m:
            k = (m.group(1), m.group(2), m.group(3))
            if k not in seen_d:
                seen_d.add(k)
                deprecations.append({"file_path": m.group(1), "line": int(m.group(2)), "message": m.group(3)})
            continue
        m = _PATTERNS["maven_error"].search(s)
        if m:
            k = (m.group(1), m.group(2), m.group(4))
            if k not in seen_e:
                seen_e.add(k)
                errors.append({"file_path": m.group(1), "line": int(m.group(2)), "column": int(m.group(3)), "message": m.group(4)})
            continue
        m = _PATTERNS["javac_error"].search(s)
        if m:
            k = (m.group(1), m.group(2), m.group(3))
            if k not in seen_e:
                seen_e.add(k)
                errors.append({"file_path": m.group(1), "line": int(m.group(2)), "message": m.group(3)})
            continue
        m = _PATTERNS["maven_warning"].search(s)
        if m:
            k = (m.group(1), m.group(2), m.group(4))
            if k not in seen_w:
                seen_w.add(k)
                warnings.append({"file_path": m.group(1), "line": int(m.group(2)), "column": int(m.group(3)), "message": m.group(4)})
            continue
        m = _PATTERNS["javac_warning"].search(s)
        if m:
            k = (m.group(1), m.group(2), m.group(3))
            if k not in seen_w:
                seen_w.add(k)
                warnings.append({"file_path": m.group(1), "line": int(m.group(2)), "message": m.group(3)})

    return {
        "build_success": build_success,
        "total_errors": len(errors), "total_warnings": len(warnings), "total_deprecations": len(deprecations),
        "errors": errors[:200], "warnings": warnings[:200], "deprecations": deprecations[:200],
        "build_time_seconds": duration,
        "raw_output_tail": "\n".join(raw.strip().splitlines()[-400:]),
    }