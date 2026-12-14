"""Readable backend terminal output.

The terminal shows what MEAF is doing right now (job ids, stages, results, Docker activity) in short
bracketed lines. Detailed history goes to each job's session.txt; this module never writes there.
HTTP polling requests (GET /api/code-analysis/jobs/<id>) are hidden from uvicorn's access log.
"""
from __future__ import annotations

import logging
import re
import sys

_LOG = logging.getLogger("meaf.console")
_RULE = "=" * 50
_POLL = re.compile(r'^(GET /api/code-analysis/jobs/[A-Za-z0-9_-]+|OPTIONS /\S*) ')


class _StdoutHandler(logging.StreamHandler):
    """Always writes to the *current* sys.stdout (uvicorn, pytest and IDEs may replace it)."""

    def __init__(self):
        super().__init__(sys.stdout)

    @property
    def stream(self):
        return sys.stdout

    @stream.setter
    def stream(self, _value):
        pass


def setup() -> None:
    """Idempotent: attach one stdout handler and hide polling noise from uvicorn's access log."""
    if not any(isinstance(h, _StdoutHandler) for h in _LOG.handlers):
        handler = _StdoutHandler()
        handler.setFormatter(logging.Formatter("%(message)s"))
        _LOG.addHandler(handler)
        _LOG.setLevel(logging.INFO)
        _LOG.propagate = False
    access = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, _PollingFilter) for f in access.filters):
        access.addFilter(_PollingFilter())


class _PollingFilter(logging.Filter):
    """Drop successful job-status polls and CORS pre-flights; keep everything else (incl. errors)."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args if isinstance(record.args, tuple) else ()
        if len(args) >= 5:
            request_line, status = f"{args[1]} {args[2]} ", args[4]
            if _POLL.match(request_line) and str(status).startswith(("2", "3")):
                return False
        return True


def _ready() -> None:
    if not _LOG.handlers:
        setup()


def say(message: str = "") -> None:
    _ready()
    _LOG.info(message)


def tag(name: str, message: str) -> None:
    _ready()
    _LOG.info("[%s] %s", name, message)


def block(title: str, rows: list[tuple[str, str]]) -> None:
    _ready()
    width = max((len(k) for k, _ in rows), default=0)
    _LOG.info("\n[%s]", title)
    for key, value in rows:
        _LOG.info("%s : %s", key.ljust(width), value)


def banner(rows: list[tuple[str, str]]) -> None:
    _ready()
    width = max((len(k) for k, _ in rows), default=0)
    lines = [_RULE, "MEAF BACKEND STARTED", _RULE] + [f"{k.ljust(width)} : {v}" for k, v in rows] + [_RULE]
    _LOG.info("\n".join(lines))


def duration(seconds: float | None) -> str:
    if seconds is None:
        return "-"
    seconds = float(seconds)
    if seconds < 60:
        return f"{seconds:.1f} s"
    minutes, rest = divmod(int(round(seconds)), 60)
    return f"{minutes}m {rest:02d}s"
