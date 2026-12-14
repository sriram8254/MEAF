"""Host-side Docker orchestration for Apply & Build.

The backend never runs Maven itself. For every Apply it:
  1. makes sure Docker is reachable and the runner image exists (building it once if allowed),
  2. starts ONE container with the job folder bind-mounted at /job and the persistent cache volume at /cache,
  3. streams the runner's progress lines ("@@MEAF@@ {json}") to a callback while the container works,
  4. stops the container if it exceeds the overall time limit,
  5. reads /job/result.json, removes the container, and leaves the cache volume in place.

Uses the docker CLI (no extra Python dependency); works with Docker Engine and Docker Desktop.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from meaf_agents.common.config import BACKEND_DIR, env_bool, env_int, env_str

RUNNER_DIR = BACKEND_DIR / "docker" / "runner"
MARK = "@@MEAF@@ "
LABEL = "meaf.runner=1"

EventHandler = Callable[[str, dict], None]


class DockerError(RuntimeError):
    """Docker is missing, not running, or the runner image cannot be prepared."""


@dataclass(frozen=True)
class DockerSettings:
    docker_cmd: str
    image: str | None              # None = content-hashed local tag, built on demand
    cache_volume: str
    auto_build: bool
    network: str | None
    memory: str | None
    cpus: str | None
    maven_settings: Path | None
    run_as_host_user: bool
    build_timeout: int

    @classmethod
    def from_env(cls) -> "DockerSettings":
        settings = env_str("MEAF_MAVEN_SETTINGS")
        return cls(
            docker_cmd=env_str("MEAF_DOCKER_CMD", "docker"),
            image=env_str("MEAF_DOCKER_IMAGE") or None,
            cache_volume=env_str("MEAF_DOCKER_CACHE_VOLUME", "meaf-runner-cache"),
            auto_build=env_bool("MEAF_DOCKER_AUTO_BUILD", True),
            network=env_str("MEAF_DOCKER_NETWORK") or None,
            memory=env_str("MEAF_DOCKER_MEMORY") or None,
            cpus=env_str("MEAF_DOCKER_CPUS") or None,
            maven_settings=Path(settings).expanduser().resolve() if settings else None,
            run_as_host_user=env_bool("MEAF_DOCKER_RUN_AS_USER", hasattr(os, "getuid")),
            build_timeout=env_int("MEAF_DOCKER_BUILD_TIMEOUT", 1800),
        )


# --------------------------------------------------------------------------- helpers
def _docker(settings: DockerSettings, *args: str, timeout: int = 60) -> subprocess.CompletedProcess:
    try:
        return subprocess.run([settings.docker_cmd, *args], capture_output=True, text=True, timeout=timeout,
                              encoding="utf-8", errors="replace")
    except FileNotFoundError as exc:
        raise DockerError(f"The Docker command '{settings.docker_cmd}' was not found. Install Docker Desktop / Docker Engine "
                          "or set MEAF_DOCKER_CMD.") from exc
    except subprocess.TimeoutExpired as exc:
        raise DockerError(f"'docker {' '.join(args[:2])}' did not answer within {timeout}s.") from exc


def runner_fingerprint() -> str:
    """Hash of the runner's build context: a changed runner script gives a new image tag automatically."""
    digest = hashlib.sha256()
    for name in ("Dockerfile", "meaf_runner.py"):
        digest.update(name.encode())
        digest.update((RUNNER_DIR / name).read_bytes())
    return digest.hexdigest()[:12]


def image_name(settings: DockerSettings) -> str:
    return settings.image or f"meaf-runner:{runner_fingerprint()}"


def docker_status(settings: DockerSettings | None = None) -> dict:
    """{available, server_version, image, image_present, cache_volume, cache_volume_present, error}. Never raises."""
    settings = settings or DockerSettings.from_env()
    info = {"available": False, "server_version": None, "image": image_name(settings), "image_present": False,
            "cache_volume": settings.cache_volume, "cache_volume_present": False, "error": None}
    try:
        ver = _docker(settings, "version", "--format", "{{.Server.Version}}", timeout=15)
        if ver.returncode != 0:
            info["error"] = (ver.stderr or ver.stdout).strip().splitlines()[-1] if (ver.stderr or ver.stdout).strip() else "Docker daemon is not reachable."
            return info
        info.update(available=True, server_version=ver.stdout.strip())
        info["image_present"] = _docker(settings, "image", "inspect", info["image"], timeout=30).returncode == 0
        info["cache_volume_present"] = _docker(settings, "volume", "inspect", settings.cache_volume, timeout=30).returncode == 0
    except DockerError as exc:
        info["error"] = str(exc)
    return info


def ensure_image(settings: DockerSettings, on_line: Callable[[str], None] | None = None) -> str:
    """Return the runner image tag, building it from backend/docker/runner when missing and allowed."""
    tag = image_name(settings)
    if _docker(settings, "image", "inspect", tag, timeout=30).returncode == 0:
        return tag
    if settings.image or not settings.auto_build:
        raise DockerError(f"The Docker image '{tag}' is not available. Build it with: "
                          f"docker build -t {tag} {RUNNER_DIR}")
    proc = subprocess.Popen([settings.docker_cmd, "build", "-t", tag, str(RUNNER_DIR)], stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    timer = threading.Timer(settings.build_timeout, proc.kill)
    timer.start()
    tail: list[str] = []
    try:
        for line in proc.stdout:
            tail = (tail + [line.rstrip()])[-30:]
            if on_line:
                on_line(line.rstrip())
        proc.wait()
    finally:
        timer.cancel()
    if proc.returncode != 0:
        raise DockerError(f"Building the runner image '{tag}' failed (exit code {proc.returncode}): " + " | ".join(tail[-5:]))
    return tag


def ensure_cache_volume(settings: DockerSettings) -> bool:
    """Create the persistent cache volume if needed. Returns True if it already existed (reused)."""
    if _docker(settings, "volume", "inspect", settings.cache_volume, timeout=30).returncode == 0:
        return True
    made = _docker(settings, "volume", "create", "--label", LABEL, settings.cache_volume, timeout=30)
    if made.returncode != 0:
        raise DockerError(f"Could not create the Docker volume '{settings.cache_volume}': {made.stderr.strip()}")
    return False


def remove_container(settings: DockerSettings, name: str) -> bool:
    """Force-remove a container; True when it no longer exists afterwards. The cache volume is a named
    volume, so `docker rm -f` (without -v) never touches it."""
    try:
        _docker(settings, "rm", "-f", name, timeout=60)
        left = _docker(settings, "ps", "-a", "--filter", f"name=^{name}$", "--format", "{{.Names}}", timeout=30)
        return left.returncode == 0 and not left.stdout.strip()
    except DockerError:
        return False


def cleanup_orphans(settings: DockerSettings | None = None) -> list[str]:
    """Remove runner containers left behind by a backend that was stopped mid-run."""
    settings = settings or DockerSettings.from_env()
    try:
        out = _docker(settings, "ps", "-a", "--filter", f"label={LABEL}", "--format", "{{.Names}}", timeout=30)
    except DockerError:
        return []
    names = [n for n in out.stdout.split() if n] if out.returncode == 0 else []
    return [n for n in names if remove_container(settings, n)]


# --------------------------------------------------------------------------- job folders
def jobs_root() -> Path:
    root = Path(env_str("MEAF_JOBS_DIR") or BACKEND_DIR / "data" / "jobs").expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def cleanup_old_jobs(active: set[str] | None = None, *, max_age_hours: float | None = None, root: Path | None = None) -> list[str]:
    """Delete job folders older than MEAF_JOB_RETENTION_HOURS (default 72). Running jobs are kept.
    Session logs (logs/<job>/session.txt) live elsewhere and are not touched."""
    hours = max_age_hours if max_age_hours is not None else float(env_str("MEAF_JOB_RETENTION_HOURS", "72"))
    if hours <= 0:
        return []
    root = root or jobs_root()
    cutoff = time.time() - hours * 3600
    removed: list[str] = []
    for folder in root.iterdir() if root.is_dir() else []:
        if not folder.is_dir() or folder.name in (active or set()):
            continue
        try:
            if folder.stat().st_mtime < cutoff:
                shutil.rmtree(folder)
                removed.append(folder.name)
        except OSError:
            continue
    return removed


# --------------------------------------------------------------------------- run one job
def build_run_command(settings: DockerSettings, *, name: str, image: str, job_dir: Path, job_id: str) -> list[str]:
    cmd = [settings.docker_cmd, "run", "--name", name, "--init",
           "--label", LABEL, "--label", f"meaf.job={job_id}",
           "--mount", f"type=bind,source={job_dir.resolve()},target=/job",
           "--mount", f"type=volume,source={settings.cache_volume},target=/cache",
           "-e", f"MEAF_JOB_ID={job_id}"]
    if settings.run_as_host_user and hasattr(os, "getuid"):
        cmd += ["--user", f"{os.getuid()}:{os.getgid()}"]
    if settings.maven_settings:
        cmd += ["--mount", f"type=bind,source={settings.maven_settings},target=/config/settings.xml,readonly"]
    if settings.network:
        cmd += ["--network", settings.network]
    if settings.memory:
        cmd += ["--memory", settings.memory]
    if settings.cpus:
        cmd += ["--cpus", settings.cpus]
    return cmd + [image, "/job/job.json"]


def run_job(job_dir: Path, spec: dict, *, timeout: int, on_event: EventHandler,
            settings: DockerSettings | None = None) -> dict:
    """Run one job in a fresh container and return
    {exit_code, timed_out, container, image, removed, cache_volume, cache_reused, result, output, error}.
    Raises DockerError only when the container could not be started at all."""
    settings = settings or DockerSettings.from_env()
    if settings.maven_settings and not settings.maven_settings.is_file():
        raise DockerError(f"MEAF_MAVEN_SETTINGS points to a missing file: {settings.maven_settings}")
    image = ensure_image(settings, on_line=lambda line: on_event("image_build_output", {"line": line}))
    cache_reused = ensure_cache_volume(settings)
    name = f"meaf-apply-{spec['job_id']}-{uuid.uuid4().hex[:6]}"
    cmd = build_run_command(settings, name=name, image=image, job_dir=job_dir, job_id=spec["job_id"])
    outcome = {"exit_code": None, "timed_out": False, "container": name, "image": image, "removed": False,
               "cache_volume": settings.cache_volume, "cache_reused": cache_reused, "result": None,
               "output": [], "error": None}

    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                encoding="utf-8", errors="replace")
    except FileNotFoundError as exc:
        raise DockerError(f"The Docker command '{settings.docker_cmd}' was not found.") from exc
    on_event("container_started", {"container": name, "image": image, "cache_volume": settings.cache_volume,
                                   "cache_reused": cache_reused})

    def stop_on_timeout() -> None:
        outcome["timed_out"] = True
        on_event("container_timeout", {"container": name, "timeout_seconds": timeout})
        try:
            _docker(settings, "kill", name, timeout=60)
        except DockerError:
            pass
        # `docker run` normally returns as soon as the container is killed; never wait for it forever.
        hard_stop = threading.Timer(30, lambda: proc.poll() is None and proc.kill())
        hard_stop.daemon = True
        hard_stop.start()

    watchdog = threading.Timer(timeout, stop_on_timeout)
    watchdog.daemon = True
    watchdog.start()
    try:
        for raw in proc.stdout:
            line = raw.rstrip("\n")
            if line.startswith(MARK):
                try:
                    payload = json.loads(line[len(MARK):])
                except json.JSONDecodeError:
                    outcome["output"].append(line)
                    continue
                on_event(str(payload.pop("event", "unknown")), payload)
            elif line.strip():
                outcome["output"] = (outcome["output"] + [line])[-80:]
        outcome["exit_code"] = proc.wait()
    finally:
        watchdog.cancel()
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        outcome["removed"] = remove_container(settings, name)
        on_event("container_removed" if outcome["removed"] else "container_remove_failed", {"container": name})

    result_path = job_dir / "result.json"
    if result_path.is_file():
        try:
            outcome["result"] = json.loads(result_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            outcome["error"] = f"result.json could not be read: {exc}"
    if outcome["result"] is None and not outcome["error"]:
        tail = " | ".join(outcome["output"][-5:])
        outcome["error"] = (f"The container exited with code {outcome['exit_code']} without writing result.json."
                            + (f" Output: {tail}" if tail else ""))
    return outcome
