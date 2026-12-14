#!/usr/bin/env python3
"""
apply_meaf_recipe_version_fix.py

Applies, to an existing MEAF checkout, the fix for the recipe-version-skew bug
(recipe module pinned to "LATEST" + rewrite-maven-plugin stuck on an old version,
which produced opaque internal errors instead of clean Maven failures).

What it does:
  1. Patches backend/app/code_analysis/maven_apply.py:
       - pins each OpenRewrite recipe module to a known-compatible version instead
         of "LATEST" (overridable per-module via MEAF_RECIPE_VERSION_<REPO>),
       - bumps the stale rewrite-maven-plugin default (6.39.0 -> 6.46.1).
  2. Updates backend/.env.example to document the new env vars.
  3. Creates backend/tools/test_single_recipe.py - re-test one recipe against an
     already-extracted job's project, reusing the existing Docker image + cache
     volume, without re-running version detection / target advisor / recipe search.
  4. Creates backend/tools/inspect_recipe_store.py - inspect the local recipe-store
     SQLite cache directly (which YAML file a recipe came from, its sync history).

Safe to run more than once: every change is checked against a specific "already
applied" marker first, and skipped if present. Nothing is ever deleted. Every file
this script is about to modify is copied into a timestamped backup folder first.

Usage:
    Place this script in your MEAF project root (the folder that directly contains
    "backend" and "frontend"), then run:

        python apply_meaf_recipe_version_fix.py

No arguments needed. It only reads/writes files under ./backend relative to its own
location - it does not touch anything outside the project folder.
"""
from __future__ import annotations

import datetime
import shutil
import sys
from pathlib import Path

# --------------------------------------------------------------------------- paths
PROJECT_ROOT = Path(__file__).resolve().parent
BACKEND = PROJECT_ROOT / "backend"
MAVEN_APPLY = BACKEND / "app" / "code_analysis" / "maven_apply.py"
ENV_EXAMPLE = BACKEND / ".env.example"
TOOLS_DIR = BACKEND / "tools"
TEST_SINGLE_RECIPE = TOOLS_DIR / "test_single_recipe.py"
INSPECT_RECIPE_STORE = TOOLS_DIR / "inspect_recipe_store.py"
BACKUP_ROOT = PROJECT_ROOT / "_meaf_fix_backups"

report = {
    "modified": [],
    "created": [],
    "skipped_already_applied": [],
    "skipped_missing_anchor": [],
    "errors": [],
}


def _rel(path: Path) -> str:
    try:
        return str(path.relative_to(PROJECT_ROOT))
    except ValueError:
        return str(path)


def _backup(path: Path, backup_dir: Path) -> None:
    if not path.exists():
        return
    dest = backup_dir / _rel(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, dest)


def patch_text(path: Path, old: str, new: str, already_applied_marker: str, label: str, backup_dir: Path) -> None:
    if not path.exists():
        print(f"  [ERROR] {label}: file not found at {path}")
        report["errors"].append(f"{_rel(path)}: file not found")
        return
    text = path.read_text(encoding="utf-8")

    if already_applied_marker in text and old not in text:
        print(f"  [SKIP] {label}: already applied.")
        report["skipped_already_applied"].append(_rel(path))
        return

    if old not in text:
        print(f"  [WARN] {label}: expected original text not found - the file may already "
              f"differ from what this script expects. Leaving it untouched.")
        report["skipped_missing_anchor"].append(_rel(path))
        return

    if text.count(old) > 1:
        print(f"  [WARN] {label}: the text to replace appears more than once in this file - "
              f"skipping for safety rather than guessing which one to change.")
        report["skipped_missing_anchor"].append(_rel(path))
        return

    _backup(path, backup_dir)
    path.write_text(text.replace(old, new, 1), encoding="utf-8")
    print(f"  [OK] {label}: patched.")
    report["modified"].append(_rel(path))


def write_file_if_changed(path: Path, content: str, label: str, backup_dir: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.read_text(encoding="utf-8") == content:
            print(f"  [SKIP] {label}: already up to date.")
            report["skipped_already_applied"].append(_rel(path))
            return
        _backup(path, backup_dir)
        path.write_text(content, encoding="utf-8")
        print(f"  [OK] {label}: updated (previous version backed up).")
        report["modified"].append(_rel(path))
    else:
        path.write_text(content, encoding="utf-8")
        print(f"  [OK] {label}: created.")
        report["created"].append(_rel(path))


def validate_structure() -> list[str]:
    problems = []
    if not BACKEND.is_dir():
        problems.append(f"Expected a 'backend' folder next to this script at: {BACKEND}")
        return problems  # nothing else can be checked without it
    if not MAVEN_APPLY.is_file():
        problems.append(f"Expected file not found: {_rel(MAVEN_APPLY)}")
    else:
        text = MAVEN_APPLY.read_text(encoding="utf-8")
        for needle in ("def artifact_coordinate_from_link", "def build_job_spec", "def select_jdks"):
            if needle not in text:
                problems.append(
                    f"{_rel(MAVEN_APPLY)}: expected to find `{needle}` in this file - "
                    f"its structure looks different than this script expects."
                )
    if not ENV_EXAMPLE.is_file():
        problems.append(f"Expected file not found: {_rel(ENV_EXAMPLE)}")
    return problems


# =============================================================================
# Patch 1: backend/app/code_analysis/maven_apply.py - recipe coordinate pinning
# =============================================================================
OLD_COORD_BLOCK = r"""# ---------------------------------------------------------------------------
# Recipe artifact coordinate (repo "rewrite-migrate-java" -> org.openrewrite.recipe:rewrite-migrate-java)
# ---------------------------------------------------------------------------
_BLOB = re.compile(r"^https://github\.com/[^/]+/([^/]+)/blob/")


def artifact_coordinate_from_link(artifact_link: str) -> str:
    m = _BLOB.match(artifact_link or "")
    repo = m.group(1) if m else "rewrite-migrate-java"
    version = env_str("MEAF_RECIPE_ARTIFACT_VERSION", "LATEST")
    return f"org.openrewrite.recipe:{repo}:{version}"
"""

NEW_COORD_BLOCK = r"""# ---------------------------------------------------------------------------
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
"""

# =============================================================================
# Patch 2: backend/app/code_analysis/maven_apply.py - plugin version default
# =============================================================================
OLD_PLUGIN_BLOCK = (
    '            "plugin": env_str("REWRITE_MAVEN_PLUGIN", "org.openrewrite.maven:rewrite-maven-plugin"),\n'
    '            "version": env_str("REWRITE_PLUGIN_VERSION", "6.39.0"),'
)

NEW_PLUGIN_BLOCK = (
    '            "plugin": env_str("REWRITE_MAVEN_PLUGIN", "org.openrewrite.maven:rewrite-maven-plugin"),\n'
    '            # Keep this in step with _RECIPE_MODULE_VERSION_PINS above - both were verified\n'
    '            # together against Maven Central on 2026-12-11. Bumping one without the other\n'
    '            # reintroduces the version-skew failures this pinning exists to avoid.\n'
    '            "version": env_str("REWRITE_PLUGIN_VERSION", "6.46.1"),'
)

# =============================================================================
# Patch 3: backend/.env.example - document the new env vars
# =============================================================================
OLD_ENV_BLOCK = (
    "# REWRITE_PLUGIN_VERSION=6.39.0\n"
    "# MEAF_RECIPE_ARTIFACT_VERSION=LATEST"
)

NEW_ENV_BLOCK = (
    '# REWRITE_PLUGIN_VERSION=6.46.1               # keep this pinned and in step with the recipe module\n'
    '                                               # versions below - an old plugin + a "LATEST" recipe\n'
    '                                               # module can disagree on internal APIs and fail with\n'
    '                                               # errors that have nothing to do with your project.\n'
    '# MEAF_RECIPE_VERSION_REWRITE_MIGRATE_JAVA=3.41.0\n'
    '# MEAF_RECIPE_VERSION_REWRITE_SPRING=6.35.0\n'
    '# MEAF_RECIPE_ARTIFACT_VERSION=LATEST          # fallback only for a recipe module not pinned above'
)

# =============================================================================
# New file: backend/tools/test_single_recipe.py
# =============================================================================
TEST_SINGLE_RECIPE_CONTENT = r'''"""Quickly re-test ONE OpenRewrite recipe against an already-extracted project, without going
through version detection / target advisor / recipe search again.

Why this exists: those earlier stages (in the terminal log, ~2m + ~1m + ~13m) don't change
whether a single `mvn ... rewrite:run` call succeeds or fails. This script skips straight to
that one Maven invocation, reusing:
  - the Docker image MEAF already built (meaf-runner:...),
  - the persistent cache volume (already has the JDKs downloaded),
  - the project folder from the job that failed (already has recipes 1 and 2 applied to it,
    which is the exact state recipe 3 was running against when it failed).

Nothing here talks to the MEAF backend or its API. It just runs Docker directly, the same way
docker_runner.py does, but for a single recipe.

Examples (run from the backend folder):

    # Re-test the exact failure from job b1997df86779, using the files already on disk:
    python tools\\test_single_recipe.py --job-id b1997df86779 ^
        --recipe org.openrewrite.java.migrate.RemoveExtraSemicolonsFromHandwrittenJava

    # Same thing, pointing at the project folder directly instead of a job id:
    python tools\\test_single_recipe.py ^
        --project "C:\\Users\\you\\Downloads\\MEAF\\backend\\data\\jobs\\b1997df86779\\project\\spring-petclinic-migration-2.1.x" ^
        --recipe org.openrewrite.java.migrate.RemoveExtraSemicolonsFromHandwrittenJava

    # Try a newer/older recipe module version without editing any MEAF files:
    python tools\\test_single_recipe.py --job-id b1997df86779 --recipe-version 3.44.0 ^
        --recipe org.openrewrite.java.migrate.RemoveExtraSemicolonsFromHandwrittenJava

By default this copies the project into a throwaway temp folder first, so your actual job folder
(and anything you might still want to download from it) is left untouched. Pass --in-place if
you explicitly want to modify the job folder itself.
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

DEFAULT_CACHE_VOLUME = "meaf-runner-cache"
DEFAULT_PLUGIN_VERSION = "6.46.1"
DEFAULT_RECIPE_MODULE = "rewrite-migrate-java"
DEFAULT_RECIPE_VERSION = "3.41.0"
DEFAULT_JDK = 21


def _run(cmd: list[str], **kwargs) -> subprocess.CompletedProcess:
    print("$", " ".join(cmd))
    return subprocess.run(cmd, **kwargs)


def find_project_root(workspace: Path) -> Path:
    if (workspace / "pom.xml").exists():
        return workspace
    for child in sorted(workspace.iterdir()):
        if child.is_dir() and (child / "pom.xml").exists():
            return child
    return workspace


def locate_job_project(jobs_dir: Path, job_id: str) -> Path:
    project_dir = jobs_dir / job_id / "project"
    if not project_dir.is_dir():
        raise SystemExit(f"No project folder at {project_dir} - has the job been cleaned up already "
                          f"(MEAF_JOB_RETENTION_HOURS)? Use --project to point at a folder directly instead.")
    return find_project_root(project_dir)


def detect_image(explicit: str | None) -> str:
    if explicit:
        return explicit
    result = _run(
        ["docker", "images", "--filter", "reference=meaf-runner:*", "--format", "{{.Repository}}:{{.Tag}}"],
        capture_output=True, text=True, check=True,
    )
    candidates = [line.strip() for line in result.stdout.splitlines() if line.strip()]
    if not candidates:
        raise SystemExit("No meaf-runner:* image found locally. Pass --image explicitly, "
                          "or build one first (it's built automatically on the first real Apply run).")
    if len(candidates) > 1:
        print(f"Multiple meaf-runner images found, using the first: {candidates}")
    return candidates[0]


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--job-id", help="Job id from a previous run, e.g. b1997df86779")
    src.add_argument("--project", help="Path to an already-extracted project folder (contains pom.xml)")
    p.add_argument("--jobs-dir", default="data/jobs", help="Only used with --job-id (default: data/jobs)")
    p.add_argument("--recipe", required=True, help="Fully-qualified recipe id, "
                                                     "e.g. org.openrewrite.java.migrate.RemoveExtraSemicolonsFromHandwrittenJava")
    p.add_argument("--recipe-module", default=DEFAULT_RECIPE_MODULE,
                   help=f"Recipe artifact repo name (default: {DEFAULT_RECIPE_MODULE})")
    p.add_argument("--recipe-version", default=DEFAULT_RECIPE_VERSION,
                   help=f"Recipe module version (default: {DEFAULT_RECIPE_VERSION})")
    p.add_argument("--plugin-version", default=DEFAULT_PLUGIN_VERSION,
                   help=f"rewrite-maven-plugin version (default: {DEFAULT_PLUGIN_VERSION})")
    p.add_argument("--jdk", type=int, default=DEFAULT_JDK,
                   help=f"JDK feature version to run Maven with; must already be in the cache "
                        f"from a previous real run (default: {DEFAULT_JDK})")
    p.add_argument("--cache-volume", default=DEFAULT_CACHE_VOLUME,
                   help=f"Docker volume with the cached JDKs + .m2 repo (default: {DEFAULT_CACHE_VOLUME})")
    p.add_argument("--image", help="meaf-runner image:tag to use (default: auto-detect)")
    p.add_argument("--in-place", action="store_true",
                   help="Run directly in the given/located project folder instead of a disposable copy")
    args = p.parse_args()

    if args.job_id:
        project_root = locate_job_project(Path(args.jobs_dir), args.job_id)
    else:
        project_root = find_project_root(Path(args.project))
    if not (project_root / "pom.xml").exists():
        raise SystemExit(f"No pom.xml found under {project_root}")

    image = detect_image(args.image)

    work_dir = project_root
    cleanup: Path | None = None
    if not args.in_place:
        tmp = Path(tempfile.mkdtemp(prefix="meaf_recipe_test_"))
        work_dir = tmp / project_root.name
        print(f"Copying {project_root} -> {work_dir} (use --in-place to skip this)")
        shutil.copytree(project_root, work_dir)
        cleanup = tmp

    coordinate = f"org.openrewrite.recipe:{args.recipe_module}:{args.recipe_version}"
    java_home = f"/cache/jdks/{args.jdk}/home"
    mvn_cmd = (
        f'JAVA_HOME={java_home} PATH={java_home}/bin:$PATH '
        f'mvn --batch-mode --no-transfer-progress -Dmaven.repo.local=/cache/m2/repository -U '
        f'org.openrewrite.maven:rewrite-maven-plugin:{args.plugin_version}:run '
        f'-Drewrite.recipeArtifactCoordinates={coordinate} '
        f'-Drewrite.activeRecipes={args.recipe} '
        f'-Drewrite.exportDatatables=false'
    )

    print()
    print("=" * 78)
    print(f"Testing recipe: {args.recipe}")
    print(f"Module         : {coordinate}")
    print(f"Plugin version : {args.plugin_version}")
    print(f"Project        : {work_dir}")
    print(f"Image          : {image}")
    print("=" * 78)
    print()

    try:
        result = _run([
            "docker", "run", "--rm", "--init",
            "-v", f"{work_dir}:/job/project",
            "-v", f"{args.cache_volume}:/cache",
            "-w", "/job/project",
            "--entrypoint", "/bin/sh",
            image,
            "-c", mvn_cmd,
        ])
    finally:
        if cleanup is not None:
            shutil.rmtree(cleanup, ignore_errors=True)

    print()
    if result.returncode == 0:
        print(f"RESULT: recipe applied successfully (exit code 0).")
    else:
        print(f"RESULT: recipe FAILED (exit code {result.returncode}). See the Maven output above.")
    return result.returncode


if __name__ == "__main__":
    sys.exit(main())
'''

# =============================================================================
# New file: backend/tools/inspect_recipe_store.py
# =============================================================================
INSPECT_RECIPE_STORE_CONTENT = r'''"""Diagnose why a given recipe name is still (or isn't) in the local recipe-store cache.

Looks directly at the recipe store's SQLite database (backend/data/recipes/recipes.db by
default, or MEAF_RECIPE_STORE_DIR if you've set it) and prints:
  - every row in `recipes` whose name matches (exact or partial, case-insensitive),
  - which yaml_file / github path each one came from, and its last sync metadata,
  - that file's recent sync_history entries (SYNC_UPDATED / SYNC_UNCHANGED / SYNC_FAILED, and
    any error - this is the part the API doesn't expose anywhere).

Usage (from the backend folder):
    python tools\\inspect_recipe_store.py RemoveExtraSemicolonsFromHandwrittenJava
    python tools\\inspect_recipe_store.py RemoveIllegalSemicolons
"""
from __future__ import annotations

import os
import sqlite3
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent


def db_path() -> Path:
    raw = os.getenv("MEAF_RECIPE_STORE_DIR")
    store_dir = Path(raw).expanduser().resolve() if raw else (BACKEND_DIR / "data" / "recipes").resolve()
    return store_dir / "recipes.db"


def main() -> int:
    if len(sys.argv) < 2:
        print("Usage: python tools\\inspect_recipe_store.py <recipe name or partial name>")
        return 2
    needle = sys.argv[1]

    path = db_path()
    if not path.exists():
        print(f"No database at {path} - has the recipe store ever synced?")
        return 1

    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row

    print(f"Database: {path}\n")

    rows = conn.execute(
        "SELECT r.id AS recipe_id, r.name, r.yaml_file_id, y.path_in_repo, y.github_sha, "
        "y.github_updated_at, y.fetched_at, y.updated_at AS row_updated_at, "
        "rep.id AS repository_id, rep.github_owner, rep.name AS repo_name, rep.github_branch "
        "FROM recipes r "
        "JOIN yaml_files y ON y.id = r.yaml_file_id "
        "JOIN repositories rep ON rep.id = y.repository_id "
        "WHERE r.name LIKE ? COLLATE NOCASE ORDER BY r.name",
        (f"%{needle}%",),
    ).fetchall()

    if not rows:
        print(f"No recipe matching '{needle}' found anywhere in the local cache.")
        print("That means the recipe-picker is NOT getting this name from the recipe store - "
              "it's coming from somewhere else (the LLM's own suggestion, a catalog file, etc.).")
    else:
        print(f"{len(rows)} match(es) for '{needle}':\n")
        for row in rows:
            print(f"  recipe id      : {row['recipe_id']}")
            print(f"  name           : {row['name']}")
            print(f"  repo           : {row['github_owner']}/{row['repo_name']}@{row['github_branch']}")
            print(f"  yaml path      : {row['path_in_repo']}")
            print(f"  github_sha     : {row['github_sha']}")
            print(f"  github_updated : {row['github_updated_at']}")
            print(f"  fetched_at     : {row['fetched_at']}")
            print(f"  row updated_at : {row['row_updated_at']}")

            history = conn.execute(
                "SELECT event, started_at, finished_at, github_sha, recipes_stored, error_message "
                "FROM sync_history WHERE repository_id=? AND yaml_path=? "
                "ORDER BY started_at DESC LIMIT 5",
                (row["repository_id"], row["path_in_repo"]),
            ).fetchall()
            print(f"  recent sync_history for {row['path_in_repo']}:")
            if not history:
                print("    (no sync_history rows at all for this file - it may have been seeded "
                      "once and never actually synced since)")
            for h in history:
                err = f"  error={h['error_message']!r}" if h["error_message"] else ""
                print(f"    {h['started_at']}  {h['event']}  sha={h['github_sha']}  stored={h['recipes_stored']}{err}")
            print()

    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''


def main() -> int:
    print("MEAF recipe-version-pinning fix installer")
    print("=" * 60)
    print(f"Project root: {PROJECT_ROOT}\n")

    problems = validate_structure()
    if problems:
        print("Could not safely proceed - structure validation failed:")
        for p in problems:
            print(f"  - {p}")
        print("\nNo files were changed. Make sure this script sits directly in your MEAF\n"
              "project root (the folder that contains 'backend' and 'frontend').")
        return 1

    backup_dir = BACKUP_ROOT / datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    print(f"If anything is changed, the original file(s) will be backed up to:\n  {backup_dir}\n")

    print("1. Patching maven_apply.py (pin recipe module versions)...")
    patch_text(MAVEN_APPLY, OLD_COORD_BLOCK, NEW_COORD_BLOCK,
               "_RECIPE_MODULE_VERSION_PINS", "recipe coordinate pinning", backup_dir)

    print("2. Patching maven_apply.py (bump rewrite-maven-plugin default)...")
    patch_text(MAVEN_APPLY, OLD_PLUGIN_BLOCK, NEW_PLUGIN_BLOCK,
               '"version": env_str("REWRITE_PLUGIN_VERSION", "6.46.1")', "plugin version default", backup_dir)

    print("3. Updating .env.example (document the new env vars)...")
    patch_text(ENV_EXAMPLE, OLD_ENV_BLOCK, NEW_ENV_BLOCK,
               "MEAF_RECIPE_VERSION_REWRITE_MIGRATE_JAVA", ".env.example documentation", backup_dir)

    print("4. Writing tools/test_single_recipe.py ...")
    write_file_if_changed(TEST_SINGLE_RECIPE, TEST_SINGLE_RECIPE_CONTENT, "tools/test_single_recipe.py", backup_dir)

    print("5. Writing tools/inspect_recipe_store.py ...")
    write_file_if_changed(INSPECT_RECIPE_STORE, INSPECT_RECIPE_STORE_CONTENT, "tools/inspect_recipe_store.py", backup_dir)

    if backup_dir.exists() and not any(backup_dir.rglob("*")):
        backup_dir.rmdir()  # nothing was actually backed up (e.g. only new files were created)

    print("\n" + "=" * 60)
    print("SUMMARY")
    print("=" * 60)

    def _list(title: str, items: list[str]) -> None:
        print(f"{title} ({len(items)}):")
        for i in items:
            print(f"  - {i}")
        if not items:
            print("  (none)")

    _list("Modified", report["modified"])
    _list("Created", report["created"])
    _list("Skipped - already applied", report["skipped_already_applied"])
    _list("Skipped - could not confirm file structure", report["skipped_missing_anchor"])
    _list("Errors", report["errors"])
    print("Deleted (0):")
    print("  (none - this script never deletes files, only patches/creates with a backup)")

    if report["modified"] or report["created"]:
        print(f"\nBackup of anything overwritten: {backup_dir if backup_dir.exists() else '(nothing needed backing up)'}")

    print("\n" + "=" * 60)
    print("NEXT STEPS - test and verify")
    print("=" * 60)
    print("1. Restart the backend (or let --reload pick up the change automatically):")
    print("     cd backend")
    print("     uv run uvicorn app.main:app --reload --port 8000")
    print()
    print("2. Re-test a specific recipe directly, without re-running the full pipeline")
    print("   (reuses the existing Docker image + cache volume + an already-extracted job):")
    print("     cd backend")
    print("     python tools\\test_single_recipe.py --job-id <JOB_ID> --recipe <RECIPE_ID>")
    print()
    print("3. Check what the local recipe cache actually has for a given recipe name,")
    print("   and whether its last sync was SYNC_UPDATED / SYNC_UNCHANGED / SYNC_FAILED:")
    print("     python tools\\inspect_recipe_store.py <recipe name or partial name>")
    print()
    print("4. Force a fresh recipe-store sync against GitHub (backend must be running):")
    print("     curl.exe -X POST http://localhost:8000/api/recipe-store/sync")
    print("     curl.exe http://localhost:8000/api/recipe-store/sync-status")

    return 1 if report["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())