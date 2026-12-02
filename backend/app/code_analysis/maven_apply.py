"""Apply the recipe with OpenRewrite, then run a Maven build.

The Maven commands here are copied as-is from the teammate's Application
Migration backend (services/rewrite_runner.py, services/build_runner.py,
services/build_parser.py) so this step behaves exactly the way that already-
working pipeline does. Only the plumbing around it (how we get a project_root
and a recipe artifact/class name from OUR job) is new.
"""
from __future__ import annotations

import os
import platform
import re
import subprocess
from meaf_agents.common.run_logging import logged_subprocess_run
import time
import zipfile
from pathlib import Path

# ---------------------------------------------------------------------------
# Config (same defaults as the teammate's backend/config.py; override via env)
# ---------------------------------------------------------------------------
_default_mvn = "mvn.cmd" if platform.system() == "Windows" else "mvn"
MAVEN_CMD = os.environ.get("MAVEN_CMD", _default_mvn)
JAVA_HOME = os.environ.get("JAVA_HOME", "")
REWRITE_MAVEN_PLUGIN = os.environ.get("REWRITE_MAVEN_PLUGIN", "org.openrewrite.maven:rewrite-maven-plugin")
REWRITE_PLUGIN_VERSION = os.environ.get("REWRITE_PLUGIN_VERSION", "6.39.0")
REWRITE_TIMEOUT_SECONDS = int(os.environ.get("REWRITE_TIMEOUT_SECONDS", "900"))
BUILD_TIMEOUT_SECONDS = int(os.environ.get("BUILD_TIMEOUT_SECONDS", "600"))
INSTALL_TIMEOUT_SECONDS = int(os.environ.get("INSTALL_TIMEOUT_SECONDS", "900"))


def _env() -> dict:
    env = os.environ.copy()
    if JAVA_HOME:
        env["JAVA_HOME"] = JAVA_HOME
    return env


# ---------------------------------------------------------------------------
# Project extraction / root detection
# (same detection order as the teammate's core/pipeline.py _find_project_root)
# ---------------------------------------------------------------------------
def extract_project(zip_path: Path, dest: Path) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as zf:
        zf.extractall(dest)
    return find_project_root(dest)


def find_project_root(workspace: Path) -> Path:
    if (workspace / "pom.xml").exists():
        return workspace
    for child in workspace.iterdir():
        if child.is_dir() and (child / "pom.xml").exists():
            return child
    if (workspace / "build.gradle").exists() or (workspace / "build.gradle.kts").exists():
        return workspace
    for child in workspace.iterdir():
        if child.is_dir() and ((child / "build.gradle").exists() or (child / "build.gradle.kts").exists()):
            return child
    return workspace


# ---------------------------------------------------------------------------
# Recipe artifact coordinate — derived from the GitHub link our recipe agent
# already found (owner/repo/...), same mapping shape as the teammate's
# config.RECIPE_ARTIFACTS (repo "rewrite-migrate-java" -> maven coordinate).
# ---------------------------------------------------------------------------
_BLOB = re.compile(r"^https://github\.com/[^/]+/([^/]+)/blob/")


def artifact_coordinate_from_link(artifact_link: str) -> str:
    m = _BLOB.match(artifact_link or "")
    repo = m.group(1) if m else "rewrite-migrate-java"
    return f"org.openrewrite.recipe:{repo}:LATEST"


# ---------------------------------------------------------------------------
# Step 0: `mvn install` the whole reactor first.
#
# Multi-module projects (an EAR/WAR that depends on sibling jar modules, like
# DayTrader7) can't have their recipes applied one module at a time: `mvn
# rewrite:run` only compiles (it stops at process-test-classes), it never
# packages or installs a jar/war, so a module that depends on a sibling's
# built artifact fails with "Could not find artifact ...:jar:...-SNAPSHOT"
# the moment the reactor reaches it — for every recipe, identically. Installing
# once up front puts every module's jar/war into the local repo so later
# `rewrite:run` calls (and the final build) can resolve them.
# ---------------------------------------------------------------------------
def run_maven_install(project_path: Path, timeout: int = INSTALL_TIMEOUT_SECONDS) -> dict:
    """`mvn clean install -DskipTests` — builds every module's jar/war and installs it
    into the local repo, so a module that depends on a sibling (like an EAR on its EJB/WEB
    jars) can find it. Run once, before any recipes."""
    cmd = [MAVEN_CMD, "clean", "install", "-DskipTests", "--batch-mode"]
    start = time.time()
    try:
        proc = logged_subprocess_run(
            cmd, cwd=str(project_path), capture_output=True, text=True,
            timeout=timeout, env=_env(), shell=True,
        )
        return {"success": proc.returncode == 0, "return_code": proc.returncode,
                "stdout": proc.stdout, "stderr": proc.stderr,
                "duration_seconds": round(time.time() - start, 2)}
    except subprocess.TimeoutExpired:
        return {"success": False, "return_code": -1, "stdout": f"[TIMEOUT] Install exceeded {timeout}s limit",
                "stderr": "", "duration_seconds": round(time.time() - start, 2)}
    except FileNotFoundError:
        return {"success": False, "return_code": -1, "stdout": "",
                "stderr": f"[ERROR] Maven command not found: {MAVEN_CMD}. Make sure Maven is installed and on PATH.",
                "duration_seconds": round(time.time() - start, 2)}
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "return_code": -1, "stdout": "", "stderr": f"[ERROR] Install failed: {exc!r}",
                "duration_seconds": round(time.time() - start, 2)}


# ---------------------------------------------------------------------------
# Step 1: apply the recipe — identical command construction to
# services/rewrite_runner.py's _run_single_recipe.
# ---------------------------------------------------------------------------
def run_recipe(project_path: Path, class_name: str, artifact: str, timeout: int = REWRITE_TIMEOUT_SECONDS) -> dict:
    plugin_goal = f"{REWRITE_MAVEN_PLUGIN}:{REWRITE_PLUGIN_VERSION}:run"
    cmd = (
        f'{MAVEN_CMD} -U {plugin_goal}'
        f' "-Drewrite.recipeArtifactCoordinates={artifact}"'
        f' "-Drewrite.activeRecipes={class_name}"'
        f' --batch-mode'
    )
    header = (
        f"\n{'='*60}\n"
        f"[REWRITE] Class:    {class_name}\n"
        f"[REWRITE] Artifact: {artifact}\n"
        f"[REWRITE] Command:  {cmd}\n"
        f"{'='*60}\n"
    )
    start = time.time()
    try:
        proc = logged_subprocess_run(
            cmd, cwd=str(project_path), capture_output=True, text=True,
            timeout=timeout, env=_env(), shell=True,
        )
        stdout = header + proc.stdout
        if proc.returncode == 0:
            stdout += f"\n[REWRITE] \u2705 {class_name} completed successfully\n"
        else:
            stdout += f"\n[REWRITE] \u26a0\ufe0f {class_name} returned code {proc.returncode}\n"
        return {
            "success": proc.returncode == 0, "return_code": proc.returncode,
            "stdout": stdout, "stderr": proc.stderr,
            "duration_seconds": round(time.time() - start, 2),
        }
    except subprocess.TimeoutExpired:
        return {"success": False, "return_code": -1, "stdout": header + f"[TIMEOUT] Exceeded {timeout}s\n",
                "stderr": "", "duration_seconds": round(time.time() - start, 2)}
    except FileNotFoundError:
        return {"success": False, "return_code": -1, "stdout": header,
                "stderr": f"[ERROR] Maven command not found: {MAVEN_CMD}. Make sure Maven is installed and on PATH.",
                "duration_seconds": round(time.time() - start, 2)}
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "return_code": -1, "stdout": header, "stderr": f"[ERROR] {exc!r}",
                "duration_seconds": round(time.time() - start, 2)}


# ---------------------------------------------------------------------------
# Step 2: build — identical command construction to services/build_runner.py.
# ---------------------------------------------------------------------------
# Skips tests on the final build by default (same reasoning as the pre-build install:
# this is a migration build, not a release build, and hanging on unrelated test failures
# would block every recipe run). Set BUILD_SKIP_TESTS=false to run tests too.
BUILD_SKIP_TESTS = os.environ.get("BUILD_SKIP_TESTS", "true").lower() != "false"


def run_maven_build(project_path: Path, goals: str = "clean install", timeout: int = BUILD_TIMEOUT_SECONDS) -> dict:
    """Final build after all recipes have been applied — `mvn clean install` by default."""
    cmd = [MAVEN_CMD] + goals.split() + (["-DskipTests"] if BUILD_SKIP_TESTS else []) + [
        "-Dmaven.compiler.showWarnings=true",
        "-Dmaven.compiler.showDeprecation=true",
        "-Dmaven.compiler.failOnError=false",
        "--batch-mode",
    ]
    start = time.time()
    try:
        proc = logged_subprocess_run(
            cmd, cwd=str(project_path), capture_output=True, text=True,
            timeout=timeout, env=_env(), shell=True,
        )
        return {"return_code": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr,
                "duration_seconds": round(time.time() - start, 2)}
    except subprocess.TimeoutExpired:
        return {"return_code": -1, "stdout": f"[TIMEOUT] Build exceeded {timeout}s limit", "stderr": "",
                "duration_seconds": round(time.time() - start, 2)}
    except FileNotFoundError:
        return {"return_code": -1, "stdout": "",
                "stderr": f"[ERROR] Maven command not found: {MAVEN_CMD}. Make sure Maven is installed and on PATH.",
                "duration_seconds": round(time.time() - start, 2)}
    except Exception as exc:  # noqa: BLE001
        return {"return_code": -1, "stdout": "", "stderr": f"[ERROR] Build execution failed: {exc!r}",
                "duration_seconds": round(time.time() - start, 2)}


# ---------------------------------------------------------------------------
# Build-output parsing — same regexes/logic as services/build_parser.py,
# just returning a plain dict instead of a core.models.BuildDiagnostics.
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
            build_success = True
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
