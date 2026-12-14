import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import socket
import subprocess
import textwrap
import time
import pytest

def _free_port() -> int:
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]
MOCK_SERVER = textwrap.dedent('\n    import json, sys\n    from mcp.server.fastmcp import FastMCP\n    mcp = FastMCP("fake-github", host="127.0.0.1", port=int(sys.argv[1]))\n\n    @mcp.tool()\n    def search_repositories(query: str, perPage: int = 30) -> str:\n        """Search repositories."""\n        return json.dumps({"total_count": 2, "items": [\n            {"id": 1, "name": "rewrite-migrate-java", "full_name": "openrewrite/rewrite-migrate-java", "description": "x", "language": "Java", "html_url": "u", "stargazers_count": 999, "owner": {"huge": "payload"}},\n            {"id": 2, "name": "rewrite-spring", "full_name": "openrewrite/rewrite-spring", "description": "y", "language": "Java", "html_url": "v", "stargazers_count": 5}]})\n\n    @mcp.tool()\n    def search_code(query: str) -> str:\n        """Search code."""\n        return json.dumps({"total_count": 1, "items": [{"name": "jakarta-ee-10.yml", "path": "src/main/resources/META-INF/rewrite/jakarta-ee-10.yml",\n            "html_url": "https://github.com/openrewrite/rewrite-migrate-java/blob/main/src/main/resources/META-INF/rewrite/jakarta-ee-10.yml",\n            "text_matches": [{"fragment": "name: org.openrewrite.java.migrate.jakarta.JakartaEE10"}]}]})\n\n    mcp.run(transport="streamable-http")\n')

@pytest.fixture()
def mock_github_mcp(tmp_path):
    port = _free_port()
    script = tmp_path / 'mock_mcp.py'
    script.write_text(MOCK_SERVER)
    proc = subprocess.Popen([sys.executable, str(script), str(port)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    for _ in range(100):
        try:
            socket.create_connection(('127.0.0.1', port), timeout=0.2).close()
            break
        except OSError:
            time.sleep(0.1)
    else:
        proc.kill()
        pytest.fail('mock MCP server did not start: ' + (proc.stdout.read().decode() if proc.stdout else ''))
    yield f'http://127.0.0.1:{port}/mcp'
    proc.kill()

@pytest.fixture(autouse=True)
def _offline_and_isolated(tmp_path, monkeypatch):
    """Every test runs offline with isolated log and job directories."""
    monkeypatch.setenv('MEAF_LOG_DIR', str(tmp_path / 'logs'))
    monkeypatch.setenv('MEAF_JOBS_DIR', str(tmp_path / 'jobs'))
    monkeypatch.setenv('MEAF_RECIPE_STORE_DIR', str(tmp_path / 'recipes'))
    monkeypatch.setenv('MEAF_RELEASE_LOOKUP', 'false')
    monkeypatch.delenv('MISTRAL_API_KEY', raising=False)
    monkeypatch.delenv('MEAF_TARGET_CATALOG', raising=False)
    for name in ('MEAF_SOURCE_JDK', 'MEAF_REWRITE_JDK', 'MEAF_TARGET_JDK', 'MEAF_DOCKER_IMAGE', 'MEAF_APPLY_TIMEOUT'):
        monkeypatch.delenv(name, raising=False)
    yield
