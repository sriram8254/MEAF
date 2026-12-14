"""MEAF Apply & Build runner. Runs INSIDE the meaf-runner Docker container.

    python3 /opt/meaf/meaf_runner.py /job/job.json

Steps (all driven by job.json, written by the backend):
  4. install every required JDK into the persistent cache volume (download + SHA-256 check only if missing)
  5. baseline Maven build with the source JDK                      -> stop on failure
  6. each OpenRewrite recipe, one at a time, with the rewrite JDK  -> stop at the first failure
  7. final Maven build with the target JDK
  8. write /job/result.json (status, JDKs, every step, failure, durations) and /job/execution.log

Progress for the backend is printed on stdout as single lines: "@@MEAF@@ {json}".
Only the Python standard library is used, so the image needs nothing but Python, Maven and CA certificates.
Exit code: 0 = success, 1 = a step failed, 2 = the runner itself could not run (bad job.json, ...).
"""
from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.parse
import urllib.request
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

MARK = "@@MEAF@@ "
RESULT_FILE = "result.json"
LOG_FILE = "execution.log"
OPTIONS_FILE = "meaf-recipe-options.yml"

_NOISE = (
    "-> [Help 1]", "To see the full stack trace", "Re-run Maven using", "For more information about the errors",
    "[Help 1]", "After correcting the problems", "mvn <args> -rf", "Ran into a problem", "",
)


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def emit(event: str, **data) -> None:
    print(MARK + json.dumps({"event": event, "time": now(), **data}, default=str), flush=True)


# --------------------------------------------------------------------------- result file
class Result:
    def __init__(self, job_dir: Path, spec: dict):
        self.path = job_dir / RESULT_FILE
        self.started = time.monotonic()
        self.data = {
            "schema_version": 1,
            "job_id": spec.get("job_id"),
            "status": "running",
            "stage": "jdk",
            "started_at": now(),
            "finished_at": None,
            "duration_seconds": None,
            "jdks": {"source": spec["jdks"]["source"], "rewrite": spec["jdks"]["rewrite"], "target": spec["jdks"]["target"], "installs": []},
            "baseline": {"status": "pending"},
            "recipes": [
                {"index": r["index"], "name": r["name"], "artifact": r["artifact"], "status": "pending"}
                for r in spec["recipes"]
            ],
            "final_build": {"status": "pending"},
            "failure": None,
            "execution_log": LOG_FILE,
        }
        self.save()

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=2, default=str), encoding="utf-8")
        os.replace(tmp, self.path)

    def finish(self, status: str) -> None:
        self.data.update(status=status, stage="finished", finished_at=now(),
                         duration_seconds=round(time.monotonic() - self.started, 1))
        self.save()


# --------------------------------------------------------------------------- execution log
class ExecutionLog:
    def __init__(self, path: Path):
        self.stream = path.open("a", encoding="utf-8", errors="replace")

    def section(self, title: str) -> None:
        self.stream.write(f"\n{'=' * 78}\n[{now()}] {title}\n{'=' * 78}\n")
        self.stream.flush()

    def line(self, text: str) -> None:
        self.stream.write(text if text.endswith("\n") else text + "\n")

    def flush(self) -> None:
        self.stream.flush()


# --------------------------------------------------------------------------- failure explanations
def error_lines(lines: list[str], limit: int = 3) -> list[str]:
    """The first few meaningful '[ERROR]' lines, without Maven's help boilerplate or stack frames."""
    out: list[str] = []
    for raw in lines:
        s = raw.strip()
        if not s.startswith("[ERROR]"):
            continue
        s = s[len("[ERROR]"):].strip()
        if any(s.startswith(n) for n in _NOISE if n) or not s or s.startswith("at ") or s.startswith("-> "):
            continue
        s = s[:300]
        if s not in out:
            out.append(s)
        if len(out) >= limit:
            break
    return out


def explain(lines: list[str], step: str, jdk: int | None) -> str | None:
    text = "\n".join(lines[-400:])
    checks = (
        (r"Recipes? not found|Recipe\(s\) not found|recipe .* not found", "The recipe name was not found in the recipe artifact. The artifact version may not contain it."),
        (r"release version (\d+) not supported|invalid target release: (\S+)|Source option \d+ is no longer supported",
         f"The project's Java level does not match the JDK used for this step (Java {jdk})."),
        (r"Could not resolve dependencies|Could not transfer artifact|Could not find artifact|Unknown host|Connection refused|PKIX path",
         "Maven could not download a dependency or plugin. Check network/proxy access to the Maven repositories."),
        (r"COMPILATION ERROR|cannot find symbol|package .* does not exist", "The Java code does not compile at this point."),
        (r"There are test failures|Tests in error|Tests run:.*Failures: [1-9]", "Unit tests failed."),
        (r"Non-resolvable parent POM|Non-parseable POM|Malformed POM", "The Maven POM could not be read."),
        (r"OutOfMemoryError|Java heap space", "The build ran out of memory."),
    )
    for pattern, message in checks:
        if re.search(pattern, text, re.I):
            return message
    return None


# --------------------------------------------------------------------------- JDK cache
def _arch() -> str:
    machine = platform.machine().lower()
    return {"x86_64": "x64", "amd64": "x64", "aarch64": "aarch64", "arm64": "aarch64"}.get(machine, machine)


def java_feature(java_home: Path, timeout: int = 60) -> tuple[int | None, str]:
    """Run `java -version` and return (feature release, full version string)."""
    try:
        proc = subprocess.run([str(java_home / "bin" / "java"), "-version"], capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, f"java -version failed: {exc}"
    m = re.search(r'version "([^"]+)"', proc.stderr + proc.stdout)
    if not m:
        return None, (proc.stderr or proc.stdout).strip()[:200]
    full = m.group(1)
    parts = re.findall(r"\d+", full)
    if not parts:
        return None, full
    feature = int(parts[1]) if parts[0] == "1" and len(parts) > 1 else int(parts[0])
    return feature, full


def _http_json(url: str, timeout: int) -> object:
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "meaf-runner"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.load(resp)


def _download(url: str, dest: Path, timeout: int) -> str:
    sha = hashlib.sha256()
    req = urllib.request.Request(url, headers={"User-Agent": "meaf-runner"})
    with urllib.request.urlopen(req, timeout=timeout) as resp, dest.open("wb") as out:
        while chunk := resp.read(1024 * 1024):
            sha.update(chunk)
            out.write(chunk)
    return sha.hexdigest()


def _safe_extract(archive: Path, dest: Path) -> None:
    base = dest.resolve()
    with tarfile.open(archive, "r:gz") as tar:
        for member in tar.getmembers():
            target = (dest / member.name).resolve()
            if target != base and base not in target.parents:
                raise RuntimeError(f"Unsafe path in JDK archive: {member.name}")
            if member.issym() or member.islnk():
                link = (target.parent / member.linkname).resolve() if member.issym() else (dest / member.linkname).resolve()
                if link != base and base not in link.parents:
                    raise RuntimeError(f"Unsafe link in JDK archive: {member.name}")
        if hasattr(tarfile, "tar_filter"):      # Python 3.12+: keep exec bits, block absolute/escaping paths
            tar.extractall(dest, filter="tar")
        else:
            tar.extractall(dest)


@contextlib.contextmanager
def _locked(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def install_jdk(feature: int, spec: dict, log: ExecutionLog) -> dict:
    """Return {feature, status: cache_hit|downloaded|failed, version, java_home, seconds, error}."""
    started = time.monotonic()
    root = Path(spec["cache_dir"]) / "jdks"
    slot = root / str(feature)
    home, marker = slot / "home", slot / "meaf-jdk.json"
    info = {"feature": feature, "status": "failed", "version": None, "java_home": str(home), "error": None}
    timeout = int(spec["timeouts"]["jdk_install"])
    with _locked(root / f".{feature}.lock"):
        if marker.is_file() and (home / "bin" / "java").exists():
            got, full = java_feature(home)
            if got == feature:
                meta = json.loads(marker.read_text(encoding="utf-8"))
                info.update(status="cache_hit", version=full, checksum=meta.get("checksum"))
                log.line(f"[JDK] Java {feature}: cache hit ({full}) at {home}")
                info["seconds"] = round(time.monotonic() - started, 1)
                return info
            log.line(f"[JDK] Java {feature}: cached copy failed verification ({full}); downloading again")

        src = spec["jdk_source"]
        query = urllib.parse.urlencode({
            "architecture": _arch(), "image_type": src.get("image_type", "jdk"), "os": "linux",
            "vendor": src.get("vendor", "eclipse"),
        })
        url = f"{src['api_base']}/v3/assets/latest/{feature}/{src.get('jvm_impl', 'hotspot')}?{query}"
        try:
            assets = _http_json(url, timeout=min(timeout, 120))
            pkg = next(a["binary"]["package"] for a in assets if a.get("binary", {}).get("package", {}).get("link", "").endswith(".tar.gz"))
            link, expected = pkg["link"], (pkg.get("checksum") or "").lower()
            if not expected:
                raise RuntimeError("the distribution did not publish a SHA-256 checksum")
            log.line(f"[JDK] Java {feature}: downloading {link}")
            slot.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=root) as tmp:
                tmp_path = Path(tmp)
                archive = tmp_path / "jdk.tar.gz"
                actual = _download(link, archive, timeout)
                if actual != expected:
                    raise RuntimeError(f"checksum mismatch (expected {expected}, got {actual})")
                unpacked = tmp_path / "unpacked"
                unpacked.mkdir()
                _safe_extract(archive, unpacked)
                tops = [p for p in unpacked.iterdir() if (p / "bin" / "java").exists()]
                if len(tops) != 1:
                    raise RuntimeError("the archive does not contain exactly one JDK directory")
                got, full = java_feature(tops[0])
                if got != feature:
                    raise RuntimeError(f"downloaded JDK reports version {full!r}, expected Java {feature}")
                if home.exists():
                    shutil.rmtree(home)
                os.replace(tops[0], home)
            marker.write_text(json.dumps({"feature": feature, "version": full, "checksum": expected, "source": link, "installed_at": now()}, indent=2), encoding="utf-8")
            info.update(status="downloaded", version=full, checksum=expected)
            log.line(f"[JDK] Java {feature}: installed {full} (sha256 {expected})")
        except Exception as exc:  # noqa: BLE001 - reported as a failed JDK install
            info["error"] = f"{type(exc).__name__}: {exc}"
            log.line(f"[JDK] Java {feature}: FAILED - {info['error']}")
    info["seconds"] = round(time.monotonic() - started, 1)
    return info


# --------------------------------------------------------------------------- Maven
def run_maven(args: list[str], *, cwd: str, java_home: str, timeout: int, title: str, log: ExecutionLog, tail_lines: int) -> dict:
    env = dict(os.environ, JAVA_HOME=java_home, PATH=f"{java_home}/bin:{os.environ.get('PATH', '')}")
    cmd = ["mvn", *args]
    log.section(f"{title}\n$ JAVA_HOME={java_home} {' '.join(cmd)}")
    tail: deque[str] = deque(maxlen=max(tail_lines, 400))
    changed: list[str] = []
    started = time.monotonic()
    timed_out = False
    try:
        proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, errors="replace", start_new_session=True)
    except OSError as exc:
        log.line(f"[RUNNER] could not start Maven: {exc}")
        return {"status": "failed", "return_code": -1, "seconds": 0.0, "lines": [str(exc)], "changed_files": 0, "timed_out": False}

    deadline = started + timeout

    def on_timeout(*_):
        raise TimeoutError

    old = signal.signal(signal.SIGALRM, on_timeout)
    signal.setitimer(signal.ITIMER_REAL, max(0.1, deadline - time.monotonic()))
    try:
        for line in proc.stdout:
            log.line(line.rstrip("\n"))
            tail.append(line.rstrip("\n"))
            m = re.search(r"Changes have been made to (\S+)", line)
            if m:
                changed.append(m.group(1))
        proc.wait()
    except TimeoutError:
        timed_out = True
        with contextlib.suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()
        log.line(f"[RUNNER] {title} exceeded the {timeout}s limit and was stopped.")
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, old)
    log.flush()
    seconds = round(time.monotonic() - started, 1)
    rc = proc.returncode if not timed_out else -1
    status = "success" if rc == 0 else ("timeout" if timed_out else "failed")
    return {"status": status, "return_code": rc, "seconds": seconds, "lines": list(tail), "changed_files": len(set(changed)), "timed_out": timed_out}


def maven_common(spec: dict) -> list[str]:
    m = spec["maven"]
    args = list(m.get("batch_flags") or []) + [f"-Dmaven.repo.local={m['repo_local']}"]
    if m.get("settings"):
        args += ["-s", m["settings"]]
    return args


def write_options_file(job_dir: Path, recipes: list[dict]) -> Path | None:
    """Recipes that carry options in their YAML (e.g. UpgradeJavaVersion: {version: 21}) are wrapped in a
    one-line declarative recipe, because -Drewrite.activeRecipes cannot pass options."""
    with_options = [r for r in recipes if r.get("options")]
    if not with_options:
        return None
    docs = []
    for r in with_options:
        docs.append({
            "type": "specs.openrewrite.org/v1beta/recipe",
            "name": f"meaf.job.Recipe{r['index']}",
            "displayName": f"MEAF step {r['index']}: {r['name']}",
            "recipeList": [{r["name"]: r["options"]}],
        })
    # JSON is valid YAML, so no YAML library is needed inside the container.
    text = "\n---\n".join(json.dumps(d, indent=2) for d in docs) + "\n"
    path = job_dir / OPTIONS_FILE
    path.write_text(text, encoding="utf-8")
    return path


def summarize(step: dict, lines: list[str], jdk: int | None, tail_lines: int, what: str) -> dict:
    out = {
        "status": step["status"],
        "return_code": step["return_code"],
        "seconds": step["seconds"],
        "jdk": jdk,
        "log_tail": "\n".join(lines[-tail_lines:]),
    }
    if step["status"] != "success":
        errs = error_lines(lines)
        out["errors"] = errs
        out["explanation"] = ("The step took longer than its time limit and was stopped." if step["timed_out"]
                              else explain(lines, what, jdk))
        out["summary"] = errs[0] if errs else f"Maven exited with code {step['return_code']}."
    return out


# --------------------------------------------------------------------------- main
def run(job_file: Path) -> int:
    job_dir = job_file.parent
    spec = json.loads(job_file.read_text(encoding="utf-8"))
    result = Result(job_dir, spec)
    log = ExecutionLog(job_dir / LOG_FILE)
    tail_lines = int(spec.get("log_tail_lines", 200))
    t = spec["timeouts"]
    emit("runner_started", job_id=spec.get("job_id"), recipes=len(spec["recipes"]), jdks=spec["jdks"])
    log.section(f"MEAF runner started for job {spec.get('job_id')} ({spec.get('project_name')})")

    def fail(stage: str, title: str, detail: dict | None = None, **extra) -> int:
        result.data["failure"] = {"stage": stage, "title": title, **(detail or {}), **extra}
        for r in result.data["recipes"]:
            if r["status"] == "pending":
                r["status"] = "skipped"
        if result.data["final_build"]["status"] == "pending":
            result.data["final_build"]["status"] = "skipped"
        if result.data["baseline"]["status"] == "pending":
            result.data["baseline"]["status"] = "skipped"
        result.finish("failed")
        emit("runner_finished", status="failed", failure=result.data["failure"], duration_seconds=result.data["duration_seconds"])
        return 1

    # ---- step 4: JDKs
    homes: dict[int, str] = {}
    for feature in sorted({spec["jdks"]["source"], spec["jdks"]["rewrite"], spec["jdks"]["target"]}):
        emit("jdk_started", feature=feature)
        info = install_jdk(int(feature), spec, log)
        result.data["jdks"]["installs"].append(info)
        result.save()
        emit("jdk_finished", **info)
        if info["status"] == "failed":
            return fail("jdk", f"Java {feature} could not be installed.", {"summary": info["error"],
                        "explanation": "The JDK download or its verification failed. Check network access to the JDK distribution."})
        homes[int(feature)] = info["java_home"]

    def home(role: str) -> tuple[int, str]:
        feature = int(spec["jdks"][role])
        return feature, homes[feature]

    common = maven_common(spec)
    cwd = spec["project_dir"]

    # ---- step 5: baseline build
    result.data["stage"] = "baseline"
    jdk, java_home = home(spec["baseline"]["jdk"])
    result.data["baseline"] = {"status": "running", "jdk": jdk}
    result.save()
    emit("step_started", step="baseline", jdk=jdk)
    step = run_maven(common + spec["baseline"]["goals"] + spec["baseline"].get("flags", []), cwd=cwd, java_home=java_home,
                     timeout=int(t["baseline"]), title=f"BASELINE BUILD (Java {jdk})", log=log, tail_lines=tail_lines)
    result.data["baseline"] = summarize(step, step["lines"], jdk, tail_lines, "baseline")
    result.save()
    emit("step_finished", step="baseline", **{k: v for k, v in result.data["baseline"].items() if k != "log_tail"})
    if step["status"] != "success":
        return fail("baseline", "The baseline build failed before any recipe was applied.", {
            k: result.data["baseline"].get(k) for k in ("summary", "explanation", "errors")})

    # ---- step 6: recipes, one at a time
    result.data["stage"] = "recipes"
    options_file = write_options_file(job_dir, spec["recipes"])
    rw = spec["rewrite"]
    jdk, java_home = home(rw["jdk"])
    total = len(spec["recipes"])
    for r, state in zip(spec["recipes"], result.data["recipes"]):
        state.update(status="applying", jdk=jdk)
        result.save()
        emit("step_started", step="recipe", index=r["index"], total=total, name=r["name"], jdk=jdk)
        active = f"meaf.job.Recipe{r['index']}" if r.get("options") else r["name"]
        args = common + ["-U", f"{rw['plugin']}:{rw['version']}:{rw.get('goal', 'run')}",
                         f"-Drewrite.recipeArtifactCoordinates={r['artifact']}",
                         f"-Drewrite.activeRecipes={active}",
                         "-Drewrite.exportDatatables=false"]
        if r.get("options") and options_file:
            args.append(f"-Drewrite.configLocation={options_file}")
        step = run_maven(args, cwd=cwd, java_home=java_home, timeout=int(t["recipe"]),
                         title=f"RECIPE {r['index']}/{total}: {r['name']} ({r['artifact']}, Java {jdk})", log=log, tail_lines=tail_lines)
        summary = summarize(step, step["lines"], jdk, tail_lines, "recipe")
        state.update(summary, status="done" if step["status"] == "success" else step["status"], changed_files=step["changed_files"])
        result.save()
        emit("step_finished", step="recipe", index=r["index"], total=total, name=r["name"],
             **{k: v for k, v in state.items() if k not in ("log_tail", "index", "name")})
        if step["status"] != "success":
            return fail("recipe", f"Recipe {r['index']} failed during OpenRewrite execution.", {
                k: summary.get(k) for k in ("summary", "explanation", "errors")}, recipe_index=r["index"], recipe_name=r["name"])

    # ---- step 7: final build
    result.data["stage"] = "final_build"
    jdk, java_home = home(spec["final_build"]["jdk"])
    result.data["final_build"] = {"status": "running", "jdk": jdk}
    result.save()
    emit("step_started", step="final_build", jdk=jdk)
    step = run_maven(common + spec["final_build"]["goals"] + spec["final_build"].get("flags", []), cwd=cwd, java_home=java_home,
                     timeout=int(t["final_build"]), title=f"FINAL BUILD (Java {jdk})", log=log, tail_lines=tail_lines)
    result.data["final_build"] = summarize(step, step["lines"], jdk, 400, "final_build")
    result.save()
    emit("step_finished", step="final_build", **{k: v for k, v in result.data["final_build"].items() if k != "log_tail"})
    if step["status"] != "success":
        return fail("final_build", "The migrated project does not build.", {
            k: result.data["final_build"].get(k) for k in ("summary", "explanation", "errors")})

    # ---- step 8: done
    result.finish("success")
    log.section(f"MEAF runner finished: SUCCESS in {result.data['duration_seconds']} s")
    emit("runner_finished", status="success", duration_seconds=result.data["duration_seconds"])
    return 0


def main() -> int:
    job_file = Path(sys.argv[1] if len(sys.argv) > 1 else "/job/job.json")
    try:
        return run(job_file)
    except Exception as exc:  # noqa: BLE001 - last-resort report for the backend
        emit("runner_error", error=f"{type(exc).__name__}: {exc}")
        try:
            path = job_file.parent / RESULT_FILE
            data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
            data.update(status="failed", stage="finished", finished_at=now(),
                        failure={"stage": "runner", "title": "The Docker runner stopped unexpectedly.", "summary": f"{type(exc).__name__}: {exc}"})
            path.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
        return 2


if __name__ == "__main__":
    sys.exit(main())
