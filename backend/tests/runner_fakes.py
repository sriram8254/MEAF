"""Stand-ins for the tools the Docker runner uses, so its logic can be tested without network access:

* a fake JDK distribution server speaking the Adoptium v3 'assets' API (serves tiny tarballs whose
  bin/java prints a real-looking `java -version`),
* a fake `mvn` that records every call and succeeds or fails on demand,
* a fake `docker` CLI for the host-side orchestration tests.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import stat
import sys
import tarfile
import textwrap
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


def _java_script(feature: int) -> str:
    version = "1.8.0_432" if feature == 8 else f"{feature}.0.5"
    return f'#!/bin/sh\necho \'openjdk version "{version}" 2024-10-15\' >&2\nexit 0\n'


def jdk_tarball(feature: int, *, wrong_version: int | None = None) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        data = _java_script(wrong_version or feature).encode()
        info = tarfile.TarInfo(f"jdk-{feature}/bin/java")
        info.size, info.mode = len(data), 0o755
        tar.addfile(info, io.BytesIO(data))
        release = f'JAVA_VERSION="{feature}"\n'.encode()
        info = tarfile.TarInfo(f"jdk-{feature}/release")
        info.size = len(release)
        tar.addfile(info, io.BytesIO(release))
    return buf.getvalue()


class FakeJdkServer:
    """Adoptium-compatible: GET /v3/assets/latest/<feature>/hotspot?... and GET /binary/jdk-<feature>.tar.gz"""

    def __init__(self, *, bad_checksum: set[int] | None = None, wrong_version: dict[int, int] | None = None, host: str = "127.0.0.1"):
        self.downloads: list[int] = []
        self.bad_checksum = bad_checksum or set()
        self.wrong_version = wrong_version or {}
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):  # keep test output quiet
                pass

            def do_GET(self):
                parts = self.path.split("?")[0].strip("/").split("/")
                if parts[:3] == ["v3", "assets", "latest"]:
                    feature = int(parts[3])
                    body = jdk_tarball(feature, wrong_version=server.wrong_version.get(feature))
                    checksum = hashlib.sha256(body).hexdigest()
                    if feature in server.bad_checksum:
                        checksum = "0" * 64
                    link = f"{server.public_base}/binary/jdk-{feature}.tar.gz"
                    payload = json.dumps([{"binary": {"package": {"link": link, "checksum": checksum, "name": f"jdk-{feature}.tar.gz"}},
                                           "version": {"semver": f"{feature}.0.5"}}]).encode()
                    self._send(200, payload, "application/json")
                elif parts[:1] == ["binary"]:
                    feature = int(parts[1].split("-")[1].split(".")[0])
                    server.downloads.append(feature)
                    self._send(200, jdk_tarball(feature, wrong_version=server.wrong_version.get(feature)), "application/gzip")
                else:
                    self._send(404, b"not found", "text/plain")

            def _send(self, code, body, ctype):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.httpd = ThreadingHTTPServer((host, 0), Handler)
        self.port = self.httpd.server_address[1]
        self.public_base = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.httpd.shutdown()
        self.httpd.server_close()


FAKE_MVN = r'''#!/usr/bin/env python3
"""Fake Maven. Records each call in $FAKE_MVN_LOG. $FAKE_MVN_FAIL = substring of the arguments that makes the
call fail; $FAKE_MVN_SLEEP = seconds to sleep (timeouts)."""
import json, os, sys, time
args = sys.argv[1:]
joined = " ".join(args)
with open(os.environ["FAKE_MVN_LOG"], "a") as fh:
    fh.write(json.dumps({"args": args, "java_home": os.environ.get("JAVA_HOME"), "cwd": os.getcwd()}) + "\n")
if os.environ.get("FAKE_MVN_SLEEP") and os.environ.get("FAKE_MVN_SLEEP_ON", "") in joined:
    time.sleep(float(os.environ["FAKE_MVN_SLEEP"]))
print("[INFO] Scanning for projects...")
fail = os.environ.get("FAKE_MVN_FAIL")
if fail and fail in joined:
    print("[ERROR] Failed to execute goal org.openrewrite.maven:rewrite-maven-plugin:6.39.0:run (default-cli) on project demo: Recipe(s) not found: " + joined[-40:])
    print("[ERROR] -> [Help 1]")
    print("[ERROR] To see the full stack trace of the errors, re-run Maven with the -e switch.")
    print("[INFO] BUILD FAILURE")
    sys.exit(1)
if "rewrite-maven-plugin" in joined:
    print("[WARNING] Changes have been made to src/main/java/demo/App.java by:")
    print("[WARNING] Changes have been made to pom.xml by:")
print("[INFO] BUILD SUCCESS")
sys.exit(0)
'''


def install_fake_mvn(bin_dir: Path) -> Path:
    bin_dir.mkdir(parents=True, exist_ok=True)
    path = bin_dir / "mvn"
    path.write_text(FAKE_MVN, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)
    return path


FAKE_DOCKER = r'''
"""Fake docker CLI. State in $FAKE_DOCKER_STATE (json). `run` executes the scenario in $FAKE_DOCKER_SCENARIO."""
import json, os, re, sys, time
state_file = os.environ["FAKE_DOCKER_STATE"]
state = json.load(open(state_file)) if os.path.exists(state_file) else {"images": [], "volumes": [], "containers": [], "calls": []}
args = sys.argv[1:]
state["calls"].append(args)
def save():
    json.dump(state, open(state_file, "w"))
rc = 0
if args[:1] == ["version"]:
    if os.environ.get("FAKE_DOCKER_DOWN"):
        print("Cannot connect to the Docker daemon at unix:///var/run/docker.sock.", file=sys.stderr); rc = 1
    else:
        print("29.0.0")
elif args[:2] == ["image", "inspect"]:
    rc = 0 if args[2] in state["images"] else 1
elif args[:1] == ["build"]:
    print("Step 1/5 : FROM python:3.12-slim-bookworm")
    state["images"].append(args[args.index("-t") + 1])
elif args[:2] == ["volume", "inspect"]:
    rc = 0 if args[2] in state["volumes"] else 1
elif args[:2] == ["volume", "create"]:
    state["volumes"].append(args[-1])
elif args[:1] == ["run"]:
    name = args[args.index("--name") + 1]
    state["containers"].append(name)
    state.setdefault("pids", {})[name] = os.getpid()
    save()
    job_dir = next(a.split("source=")[1].split(",target=/job")[0] for a in args if a.startswith("type=bind") and "target=/job" in a)
    scenario = os.environ.get("FAKE_DOCKER_SCENARIO", "success")
    mark = "@@MEAF@@ "
    print(mark + json.dumps({"event": "runner_started"}), flush=True)
    print(mark + json.dumps({"event": "jdk_finished", "feature": 17, "status": "cache_hit", "version": "17.0.5", "seconds": 0.1}), flush=True)
    print(mark + json.dumps({"event": "step_started", "step": "baseline", "jdk": 17}), flush=True)
    if scenario == "hang":
        time.sleep(30)
    status = "success" if scenario == "success" else "failed"
    result = {"status": status, "jdks": {"installs": [{"feature": 17, "status": "cache_hit"}]},
              "baseline": {"status": "success", "seconds": 1.0, "log_tail": "[INFO] BUILD SUCCESS"},
              "recipes": [{"index": 1, "status": "done" if status == "success" else "failed", "seconds": 2.0, "log_tail": "x", "summary": None if status == "success" else "Recipe(s) not found"}],
              "final_build": {"status": "success" if status == "success" else "skipped", "seconds": 1.0, "log_tail": "[INFO] BUILD SUCCESS"},
              "failure": None if status == "success" else {"stage": "recipe", "title": "Recipe 1 failed during OpenRewrite execution.", "recipe_index": 1}}
    if scenario != "no_result":
        open(os.path.join(job_dir, "result.json"), "w").write(json.dumps(result))
    print("some stray line", flush=True)
    rc = 0 if status == "success" else 1
elif args[:1] == ["kill"]:
    pid = state.get("pids", {}).get(args[1])
    if pid:
        import signal
        try:
            os.kill(pid, signal.SIGTERM if os.name != "nt" else signal.SIGTERM)
        except OSError:
            pass
elif args[:2] == ["rm", "-f"]:
    state["containers"] = [c for c in state["containers"] if c != args[2]]
elif args[:1] == ["ps"]:
    flt = [a for a in args if a.startswith("name=") or a.startswith("label=")]
    if flt and flt[0].startswith("name="):
        wanted = flt[0][len("name=^"):-1]
        print("\n".join(c for c in state["containers"] if c == wanted))
    else:
        print("\n".join(state["containers"]))
save()
sys.exit(rc)
'''


def install_fake_docker(bin_dir: Path) -> str:
    """Return a command usable as MEAF_DOCKER_CMD on this OS."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    script = bin_dir / "fake_docker.py"
    script.write_text(textwrap.dedent(FAKE_DOCKER), encoding="utf-8")
    if os.name == "nt":
        wrapper = bin_dir / "fake_docker.cmd"
        wrapper.write_text(f'@"{sys.executable}" "{script}" %*\n', encoding="utf-8")
    else:
        wrapper = bin_dir / "fake_docker"
        wrapper.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n', encoding="utf-8")
        wrapper.chmod(0o755)
    return str(wrapper)


def patch_docker_success(monkeypatch, *, fail_recipe: int | None = None, calls: list | None = None):
    """Replace the Docker layer used by apply_service with an in-process stand-in that 'runs' every recipe
    in job.json (optionally failing one) and returns a runner-shaped result. For API-level tests."""
    from app.code_analysis import docker_runner

    monkeypatch.setattr(docker_runner, "docker_status", lambda settings=None: {
        "available": True, "server_version": "fake", "image": "meaf-runner:test", "image_present": True,
        "cache_volume": "meaf-runner-cache", "cache_volume_present": True, "error": None})

    def run_job(job_dir, spec, *, timeout, on_event, settings=None):
        if calls is not None:
            calls.append(spec)
        on_event("container_started", {"container": "meaf-apply-test", "image": "meaf-runner:test", "cache_volume": "meaf-runner-cache", "cache_reused": True})
        recipes, failed = [], False
        for r in spec["recipes"]:
            if failed:
                recipes.append({"index": r["index"], "status": "skipped"})
                continue
            ok = r["index"] != fail_recipe
            on_event("step_started", {"step": "recipe", "index": r["index"], "total": len(spec["recipes"]), "name": r["name"], "jdk": spec["jdks"]["rewrite"]})
            step = {"index": r["index"], "status": "done" if ok else "failed", "seconds": 0.1, "log_tail": "[INFO] BUILD SUCCESS" if ok else "[ERROR] boom",
                    "summary": None if ok else "boom", "explanation": None, "changed_files": 1 if ok else 0}
            on_event("step_finished", {"step": "recipe", "total": len(spec["recipes"]), "name": r["name"], **step, "status": "success" if ok else "failed"})
            recipes.append(step)
            failed = not ok
        on_event("container_removed", {"container": "meaf-apply-test"})
        result = {"status": "failed" if failed else "success",
                  "jdks": {"installs": [{"feature": f, "status": "cache_hit"} for f in sorted(set(spec["jdks"].values()))]},
                  "baseline": {"status": "success", "seconds": 0.1, "log_tail": "[INFO] BUILD SUCCESS"},
                  "recipes": recipes,
                  "final_build": {"status": "skipped"} if failed else {"status": "success", "seconds": 0.2, "log_tail": "[INFO] BUILD SUCCESS", "return_code": 0},
                  "failure": {"stage": "recipe", "title": f"Recipe {fail_recipe} failed during OpenRewrite execution.", "summary": "boom", "recipe_index": fail_recipe} if failed else None}
        (job_dir / "result.json").write_text(json.dumps(result))
        (job_dir / "execution.log").write_text("full maven output\n")
        return {"exit_code": 1 if failed else 0, "timed_out": False, "container": "meaf-apply-test", "image": "meaf-runner:test",
                "removed": True, "cache_volume": "meaf-runner-cache", "cache_reused": True, "result": result, "output": [], "error": None}

    monkeypatch.setattr(docker_runner, "run_job", run_job)
