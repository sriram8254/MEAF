"""Browser tests for the MEAF frontend (Playwright for Python).

The frontend must be running (npm run dev -> http://localhost:5173, or set MEAF_UI_URL). The backend is
NOT needed: API calls to MEAF_API_URL (default http://localhost:8000) are answered by mock_api.MockBackend,
so the UI states (progress, failures, downloads) are deterministic. Tests are skipped when Playwright or the
frontend is not available.
"""
import os
import sys
import urllib.request
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
playwright = pytest.importorskip("playwright.sync_api")

UI_URL = os.getenv("MEAF_UI_URL", "http://localhost:5173").rstrip("/")
API_URL = os.getenv("MEAF_API_URL", "http://localhost:8000").rstrip("/")


@pytest.fixture(scope="session")
def browser():
    try:
        urllib.request.urlopen(UI_URL, timeout=5)
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"frontend not reachable at {UI_URL} ({exc}); start it with `npm run dev`")
    with playwright.sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


@pytest.fixture()
def ui(browser, tmp_path):
    from mock_api import MockBackend

    def open_page(path="/code-analysis", **scenario):
        backend = MockBackend(**scenario)
        context = browser.new_context(accept_downloads=True)
        page = context.new_page()
        context.route(f"{API_URL}/api/**", backend.handle)   # context-wide: also covers tabs opened by links
        page.goto(UI_URL + path)
        page.backend = backend
        return page

    yield open_page


@pytest.fixture()
def project_zip(tmp_path):
    import zipfile

    path = tmp_path / "spring-petclinic.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("spring-petclinic/pom.xml", "<project/>")
    return path
