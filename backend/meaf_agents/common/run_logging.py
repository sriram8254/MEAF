'''One redacted, append-only session.txt per uploaded job. No result cache.'''
from __future__ import annotations

import io
import json
import logging
import os
import re
import subprocess
import threading
import time
import traceback
import urllib.error
import urllib.request
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from functools import wraps
from typing import Any

from meaf_agents.common.config import log_dir

VERSION = 1

_CURRENT: ContextVar[RunLog | None] = ContextVar(
    "meaf_run_log", default=None
)
_STAGE: ContextVar[str] = ContextVar(
    "meaf_log_stage", default="run"
)
_LOCK = threading.RLock()

_SECRET = re.compile(
    r"authorization|cookie|password|passwd|secret|"
    r"api[_-]?key|access[_-]?token|refresh[_-]?token|"
    r"personal[_-]?access[_-]?token|(?:^|[_-])token$",
    re.I,
)

_ASSIGNMENT = re.compile(
    r'''(?i)(?<![\w-])((?:authorization|password|passwd|[\w-]{0,128}secret|[\w-]{0,128}api[_-]?key|[\w-]{0,128}access[_-]?token|token)["']?\s*[=:]\s*["']?)([^\s"',;&}]+)'''
)

_BEARER = re.compile(
    r'''(?i)\bBearer\s+[^\s"',;}]+'''
)


def redact_text(value: str) -> str:
    for key, secret in os.environ.items():
        if _SECRET.search(key) and len(secret) >= 8:
            value = value.replace(secret, "[REDACTED]")

    value = _BEARER.sub("Bearer [REDACTED]", value)

    return _ASSIGNMENT.sub(
        lambda match: match.group(1) + "[REDACTED]",
        value,
    )


def safe(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float)):
        return value

    if isinstance(value, bytes):
        return redact_text(
            value.decode("utf-8", errors="replace")
        )

    if isinstance(value, str):
        return redact_text(value)

    if isinstance(value, dict):
        return {
            str(key): (
                "[REDACTED]"
                if _SECRET.search(str(key))
                else safe(item)
            )
            for key, item in value.items()
        }

    if isinstance(value, (list, tuple, set)):
        return [safe(item) for item in value]

    if hasattr(value, "model_dump"):
        try:
            return safe(value.model_dump(mode="python"))
        except Exception:
            return redact_text(str(value))

    return redact_text(str(value))


class RunLog:
    def __init__(self, job_id: str):
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", job_id):
            raise ValueError(
                "Invalid job id for a log directory."
            )

        self.job_id = job_id
        self.path = (
            log_dir().resolve() / job_id / "session.txt"
        )
        self.error: str | None = None

    def emit(
        self,
        name: str,
        data: Any = None,
        *,
        stage: str | None = None,
        call_id: str | None = None,
    ) -> None:
        try:
            from meaf_agents.common.key_steps import project
            shown = project(self, name, data, stage or current_stage(), call_id)
            if shown is None:
                return
            name, data = shown
            payload = json.dumps(
                safe(data),
                ensure_ascii=False,
                indent=2,
                default=str,
            )

            stamp = datetime.now(timezone.utc).isoformat(
                timespec="milliseconds"
            )

            title = (
                f"[{stamp}] job={self.job_id} "
                f"stage={stage or _STAGE.get()} "
                f"event={name}"
            )

            if call_id:
                title += f" call={call_id}"

            with _LOCK:
                self.path.parent.mkdir(
                    parents=True,
                    exist_ok=True,
                )

                with self.path.open(
                    "a", encoding="utf-8"
                ) as stream:
                    stream.write(
                        "\n" + title + "\n" + payload + "\n"
                    )

        except Exception as exc:
            if self.error is None:
                self.error = (
                    "Run logging failed: "
                    + type(exc).__name__
                )
                logging.getLogger(__name__).warning(
                    self.error
                )


    def text_block(self, name: str, text: str, *, stage: str | None = None) -> None:
        """Append a plain-text block (e.g. the tail of a failing Maven step) - easier to read than JSON."""
        try:
            stamp = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
            title = f"[{stamp}] job={self.job_id} stage={stage or _STAGE.get()} event={name}"
            body = redact_text(text or "").rstrip()
            with _LOCK:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as stream:
                    stream.write("\n" + title + "\n" + body + "\n" + "-" * 78 + "\n")
        except Exception as exc:
            if self.error is None:
                self.error = "Run logging failed: " + type(exc).__name__
                logging.getLogger(__name__).warning(self.error)


def current_run() -> RunLog | None:
    return _CURRENT.get()


def current_stage() -> str:
    return _STAGE.get()


def event(
    name: str,
    data: Any = None,
    *,
    call_id: str | None = None,
) -> None:
    run = current_run()

    if run:
        run.emit(name, data, call_id=call_id)


@contextmanager
def bind_run(run: RunLog | None, stage: str):
    run_token = _CURRENT.set(run)
    stage_token = _STAGE.set(stage)

    try:
        yield
    finally:
        _STAGE.reset(stage_token)
        _CURRENT.reset(run_token)


def record_job(
    job: dict,
    name: str,
    data: Any = None,
) -> None:
    run = job.get("run_log")

    if run:
        run.emit(name, data, stage="ui")


def _snapshot(job: dict) -> dict:
    keys = (
        "analysis",
        "targets",
        "recipe_search",
        "apply",
        "profile",
        "report",
        "target_suggestions",
        "selected_targets",
        "recipe_result",
        "recipe_groups",
        "apply_result",
    )

    return {
        key: job.get(key)
        for key in keys
        if key in job
    }


def job_stage(name: str):
    def decorate(fn):
        @wraps(fn)
        def wrapped(job, *args, **kwargs):
            with bind_run(job.get("run_log"), name):
                started = time.perf_counter()

                event("STAGE_START", {"name": name})

                try:
                    result = fn(job, *args, **kwargs)

                except BaseException as exc:
                    event(
                        "STAGE_EXCEPTION",
                        {
                            "type": type(exc).__name__,
                            "error": str(exc),
                            "traceback": traceback.format_exc(),
                        },
                    )
                    raise

                else:
                    event(
                        "STAGE_RESULT",
                        {
                            "result": result,
                            "job": _snapshot(job),
                        },
                    )
                    return result

                finally:
                    event(
                        "STAGE_END",
                        {
                            "name": name,
                            "duration_seconds": (
                                time.perf_counter() - started
                            ),
                        },
                    )

        return wrapped

    return decorate


@contextmanager
def operation(name: str, request: Any):
    call_id = uuid.uuid4().hex[:12]
    started = time.perf_counter()

    event(
        name + "_REQUEST",
        request,
        call_id=call_id,
    )

    output: list[Any] = []

    try:
        yield output.append

    except BaseException as exc:
        body = None

        if (
            current_run() is not None
            and isinstance(exc, urllib.error.HTTPError)
        ):
            try:
                body = exc.read()

                # Keep the error body readable by the caller.
                replay = io.BytesIO(body)
                exc.fp = exc.file = replay
                exc.read = replay.read
                exc.readline = replay.readline
                exc.readlines = replay.readlines
            except Exception:
                pass

        event(
            name + "_ERROR",
            {
                "type": type(exc).__name__,
                "error": str(exc),
                "status": getattr(exc, "code", None),
                "body": body,
                "stdout": getattr(exc, "stdout", None),
                "stderr": getattr(exc, "stderr", None),
                "traceback": traceback.format_exc(),
                "duration_seconds": (
                    time.perf_counter() - started
                ),
            },
            call_id=call_id,
        )
        raise

    else:
        event(
            name + "_RESPONSE",
            {
                "result": output[-1] if output else None,
                "duration_seconds": (
                    time.perf_counter() - started
                ),
            },
            call_id=call_id,
        )


@contextmanager
def logged_urlopen(request, **kwargs):
    '''Observe urllib requests without changing caller-visible bytes.'''
    if current_run() is None:
        with urllib.request.urlopen(
            request, **kwargs
        ) as response:
            yield response
        return

    is_request = isinstance(
        request, urllib.request.Request
    )

    url = (
        request.full_url
        if is_request
        else str(request)
    )

    headers = (
        dict(request.header_items())
        if is_request
        else {}
    )

    method = (
        request.get_method()
        if is_request
        else "GET"
    )

    with operation(
        "HTTP",
        {
            "url": url,
            "method": method,
            "headers": headers,
            "timeout": kwargs.get("timeout"),
        },
    ) as finish:

        with urllib.request.urlopen(
            request, **kwargs
        ) as response:

            class ObservedResponse:
                def __init__(self):
                    self.parts = []

                def read(self, *args, **kw):
                    chunk = response.read(*args, **kw)
                    self.parts.append(chunk)
                    return chunk

                def __getattr__(self, name):
                    return getattr(response, name)

            observed = ObservedResponse()

            yield observed

            finish(
                {
                    "url": response.geturl(),
                    "status": getattr(
                        response, "status", None
                    ),
                    "headers": dict(response.headers),
                    "body": b"".join(observed.parts),
                }
            )


def logged_subprocess_run(*args, **kwargs):
    with operation(
        "PROCESS",
        {
            "command": (
                args[0]
                if args
                else kwargs.get("args")
            ),
            "cwd": kwargs.get("cwd"),
            "timeout": kwargs.get("timeout"),
        },
    ) as finish:

        result = subprocess.run(*args, **kwargs)

        finish(
            {
                "return_code": result.returncode,
                "stdout": result.stdout,
                "stderr": result.stderr,
            }
        )

        return result
