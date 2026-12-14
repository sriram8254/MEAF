"""Terminal output: polling requests are hidden, everything else is kept."""
import logging

from app import console


def record(method, path, status):
    return logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d',
                             ("127.0.0.1:5000", method, path, "1.1", status), None)


def test_polling_and_preflight_requests_are_hidden_but_errors_and_actions_are_not():
    f = console._PollingFilter()
    assert not f.filter(record("GET", "/api/code-analysis/jobs/abc123def456", 200))
    assert not f.filter(record("OPTIONS", "/api/code-analysis/jobs", 200))
    assert f.filter(record("GET", "/api/code-analysis/jobs/abc123def456", 404))
    assert f.filter(record("POST", "/api/code-analysis/jobs/abc123def456/apply", 200))
    assert f.filter(record("GET", "/api/code-analysis/jobs/abc123def456/download", 200))


def test_banner_and_tags(capsys):
    console.banner([("Service", "MEAF"), ("Status", "Ready"), ("API", "http://localhost:8000")])
    console.tag("RECIPE 1/3", "Applying a.B")
    out = capsys.readouterr().out
    assert "MEAF BACKEND STARTED" in out and "Service : MEAF" in out and "API     : http://localhost:8000" in out
    assert "[RECIPE 1/3] Applying a.B" in out
    assert console.duration(5.04) == "5.0 s" and console.duration(252) == "4m 12s"
