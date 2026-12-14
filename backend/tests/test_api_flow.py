"""Full HTTP flow test."""
import io
import time
import zipfile
import pytest
from fastapi.testclient import TestClient
from app.code_analysis import agent_runner, routes
from app.main import app
from meaf_agents import discover_targets
from tests.runner_fakes import patch_docker_success
PROFILE = {'language': ['Java'], 'language_versions': ['1.8'], 'build_system': 'Maven', 'technologies': [{'name': 'Java EE', 'version': '7.0'}, {'name': 'Spring Boot', 'version': '2.7.5'}], 'dependencies': [], 'modules': []}
BASE = '/api/code-analysis/jobs'
LINK = 'https://github.com/openrewrite/{repo}/blob/main/src/main/resources/META-INF/rewrite/{f}.yml'

@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setenv('MEAF_ADVISOR_LLM', 'false')
    calls = []
    monkeypatch.setattr(agent_runner, 'run_detection', lambda zp, wd: (PROFILE, 'report'))
    monkeypatch.setattr(agent_runner, 'run_target_discovery', lambda p: discover_targets(p, use_llm=False).model_dump(mode='json'))

    def fake_picker(profile, target, workdir):
        calls.append(target['id'])
        shared = target['id'] in ('jakarta-ee-9', 'custom-bean-validation-2-0')
        f, repo, rid = ('jakarta-ee-9', 'rewrite-migrate-java', 'x.Jakarta') if shared else (f"java-version-{target['to_version']}", 'rewrite-migrate-java', f"x.Java{target['to_version']}")
        return {'elapsed_seconds': 1, 'token_usage': {'total': 10}, 'notes': '', 'artifacts': [{'recipe_id': rid, 'artifact_path': f'p/{f}.yml', 'artifact_link': LINK.format(repo=repo, f=f), 'reason': 'r', 'match': 'exact', 'confidence': 'high'}]}
    monkeypatch.setattr(agent_runner, 'run_recipe_picker', fake_picker)
    monkeypatch.setattr(routes, 'load_recipes', lambda link, rid: {'name': rid, 'display_name': rid, 'description': None, 'matched_recipe_id': True, 'recipes': [{'name': f'{rid}.A', 'options': None}, {'name': 'shared.Recipe', 'options': None}], 'other_recipes_in_file': []})
    ran = []
    patch_docker_success(monkeypatch, calls=ran)
    c = TestClient(app)
    c.calls, c.ran = (calls, ran)
    return c

def zip_bytes():
    b = io.BytesIO()
    with zipfile.ZipFile(b, 'w') as z:
        z.writestr('pom.xml', '<project/>')
    return b.getvalue()

def wait(client, jid, key):
    for _ in range(200):
        j = client.get(f'{BASE}/{jid}').json()
        if j[key]['status'] in ('done', 'failed'):
            return j
        time.sleep(0.03)
    raise AssertionError('timeout')

def start_apply(client):
    jid = client.post(BASE, files={'file': ('p.zip', zip_bytes())}).json()['job_id']
    wait(client, jid, 'analysis')
    wait(client, jid, 'targets')
    body = {'target_ids': ['jakarta-ee-9', 'java-17'], 'custom_targets': [{'technology': 'Bean Validation', 'to_version': '2.0'}]}
    assert client.post(f'{BASE}/{jid}/recipe-search', json=body).status_code == 200
    wait(client, jid, 'recipe_search')
    groups = client.get(f'{BASE}/{jid}/recipes').json()['groups']
    assert len(groups) == 2
    assert client.post(f'{BASE}/{jid}/apply').status_code == 200
    return jid, wait(client, jid, 'apply')


def test_multi_target_flow_end_to_end(client):
    jid, j = start_apply(client)
    assert j['apply']['status'] == 'done'
    result = j['apply_result']
    assert result['status'] == 'success' and result['build']['build_success']
    assert [r['status'] for r in result['recipes']] == ['done'] * len(result['recipes'])
    spec = client.ran[0]
    assert (spec['jdks']['source'], spec['jdks']['target']) == (8, 17)
    assert [r['name'] for r in spec['recipes']].count('shared.Recipe') == 1      # same recipe + artifact runs once
    log = client.get(f'{BASE}/{jid}/apply/log')
    assert log.status_code == 200 and 'full maven output' in log.text
    dl = client.get(f'{BASE}/{jid}/download')
    assert dl.status_code == 200 and dl.headers['content-type'] == 'application/zip'
    assert 'p_migrated.zip' in dl.headers['content-disposition']


def test_failed_recipe_is_not_reported_as_success(client, monkeypatch):
    patch_docker_success(monkeypatch, fail_recipe=2)
    jid, j = start_apply(client)
    assert j['apply']['status'] == 'failed'
    assert 'Recipe 2 failed during OpenRewrite execution.' in j['apply']['error']
    statuses = [r['status'] for r in j['apply_result']['recipes']]
    assert statuses[:2] == ['done', 'failed'] and set(statuses[2:]) <= {'skipped'}
    assert j['apply_result']['build']['status'] == 'skipped'
    dl = client.get(f'{BASE}/{jid}/download')
    assert dl.status_code == 200 and 'p_partially_migrated.zip' in dl.headers['content-disposition']


def test_unknown_job_and_premature_calls(client):
    assert client.get(f'{BASE}/nope').status_code == 404
    jid = client.post(BASE, files={'file': ('p.zip', zip_bytes())}).json()['job_id']
    wait(client, jid, 'analysis')
    assert client.post(f'{BASE}/{jid}/apply').status_code == 409
    assert client.get(f'{BASE}/{jid}/download').status_code == 409
    assert client.get(f'{BASE}/{jid}/apply/log').status_code == 404
