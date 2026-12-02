"""Verifies that all three agents run in-process on background threads without subprocesses."""
import io
import json
import os
import threading
import time
import zipfile
from fastapi.testclient import TestClient
from app.code_analysis import maven_apply, routes
from app.main import app
from meaf_agents.recipe_picker import agent as picker_agent
from meaf_agents.target_advisor import advisor
from meaf_agents.version_detection import agent as detect_agent
from tests.fakes import NotingModel, WhereAmI, call, say
from tests.test_real_mcp_wiring import POM
BASE = '/api/code-analysis/jobs'

def test_whole_pipeline_runs_in_process_on_background_threads(monkeypatch, mock_github_mcp):
    where = WhereAmI()
    monkeypatch.setenv('MISTRAL_API_KEY', 'fake')
    monkeypatch.setenv('GITHUB_PERSONAL_ACCESS_TOKEN', 'fake')
    monkeypatch.setenv('MEAF_DETECTION_LLM', 'false')
    real_run, real_discover = (detect_agent.run_investigation, advisor._discover)

    def run_inv(*a, **k):
        where.note('detection')
        return real_run(*a, **k)

    def discover(*a, **k):
        where.note('advisor')
        return real_discover(*a, **k)
    monkeypatch.setattr(detect_agent, 'run_investigation', run_inv)
    monkeypatch.setattr(advisor, '_discover', discover)
    monkeypatch.setattr(picker_agent, 'GITHUB_MCP_URL', mock_github_mcp)
    answer = {'artifacts': [{'recipe_id': 'org.openrewrite.java.migrate.UpgradeToJava17', 'artifact_path': 'p/java-version-17.yml', 'artifact_link': 'https://github.com/openrewrite/rewrite-migrate-java/blob/main/p/java-version-17.yml', 'reason': 'r', 'match': 'exact', 'confidence': 'high'}], 'notes': ''}
    monkeypatch.setattr(picker_agent, 'get_chat_model', lambda **kw: NotingModel(script=[call('search_repositories', query='org:openrewrite'), call('search_code', query='UpgradeToJava17'), say(json.dumps(answer))], where=where, who='recipe_picker'))
    monkeypatch.setattr(routes, 'load_recipes', lambda link, rid: {'name': rid, 'recipes': [{'name': 'x.A', 'options': None}], 'other_recipes_in_file': []})
    monkeypatch.setattr(maven_apply, 'extract_project', lambda z, d: d)
    monkeypatch.setattr(maven_apply, 'run_maven_install', lambda p: {'success': True, 'duration_seconds': 0, 'stdout': '', 'stderr': ''})
    monkeypatch.setattr(maven_apply, 'run_recipe', lambda p, n, a: {'success': True, 'duration_seconds': 0, 'stdout': '', 'stderr': ''})
    monkeypatch.setattr(maven_apply, 'run_maven_build', lambda p, goals: {'return_code': 0, 'stdout': 'BUILD SUCCESS', 'stderr': '', 'duration_seconds': 1})
    client = TestClient(app)
    b = io.BytesIO()
    with zipfile.ZipFile(b, 'w') as z:
        z.writestr('demo/pom.xml', POM)

    def wait(jid, key, secs=60):
        end = time.time() + secs
        while time.time() < end:
            j = client.get(f'{BASE}/{jid}').json()
            if j[key]['status'] in ('done', 'failed'):
                return j
            time.sleep(0.05)
        raise AssertionError(f'timeout waiting for {key}')
    jid = client.post(BASE, files={'file': ('demo.zip', b.getvalue())}).json()['job_id']
    wait(jid, 'analysis')
    wait(jid, 'targets')
    assert client.post(f'{BASE}/{jid}/recipe-search', json={'target_ids': ['java-17']}).status_code == 200
    wait(jid, 'recipe_search')
    by = {who: (pid, th) for who, pid, th in where.calls}
    assert set(by) == {'detection', 'advisor', 'recipe_picker'}
    for who, (pid, th) in by.items():
        assert pid == os.getpid()
        assert th != threading.main_thread().name
