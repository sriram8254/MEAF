"""Quickly re-test ONE OpenRewrite recipe against an already-extracted project, without going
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
