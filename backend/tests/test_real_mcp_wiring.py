import json
import zipfile
from meaf_agents import detect_workspace, pick_recipes
from meaf_agents.recipe_picker import agent as picker_agent
from meaf_agents.target_advisor.models import MigrationTarget
from meaf_agents.version_detection.models import CurrentWorkspaceProfile
from tests.fakes import ScriptedChatModel, call, say
POM = '<project><modelVersion>4.0.0</modelVersion><groupId>x</groupId><artifactId>demo</artifactId><version>1</version>\n<properties><maven.compiler.source>1.8</maven.compiler.source></properties>\n<dependencies><dependency><groupId>javax</groupId><artifactId>javaee-api</artifactId><version>7.0</version></dependency></dependencies></project>'

def test_detection_agent_writes_session_txt_and_fixes_maven_4_0_0(tmp_path):
    zpath = tmp_path / 'demo.zip'
    with zipfile.ZipFile(zpath, 'w') as z:
        z.writestr('demo/pom.xml', POM)
    result = detect_workspace(zpath, logs_dir=tmp_path / 'logs', timeout=120)
    assert result.profile['project_name'] == 'demo' and result.profile['build_system'] == 'Maven'
    assert result.profile['language_versions'] == ['Java 8']
    assert result.profile['build_version'] is None
    assert (tmp_path / 'logs' / 'session.txt').is_file()

def test_recipe_picker_as_function_call_with_real_http_mcp(mock_github_mcp, monkeypatch, tmp_path):
    monkeypatch.setattr(picker_agent, 'GITHUB_MCP_URL', mock_github_mcp)
    monkeypatch.setenv('GITHUB_PERSONAL_ACCESS_TOKEN', 'fake-token')
    monkeypatch.setenv('MISTRAL_API_KEY', 'fake-key')
    answer = {'artifacts': [{'recipe_id': 'org.openrewrite.java.migrate.jakarta.JakartaEE10', 'artifact_path': 'src/main/resources/META-INF/rewrite/jakarta-ee-10.yml', 'artifact_link': 'https://github.com/openrewrite/rewrite-migrate-java/blob/main/src/main/resources/META-INF/rewrite/jakarta-ee-10.yml', 'reason': 'name found in YAML', 'match': 'exact', 'confidence': 'high'}], 'notes': ''}
    model = ScriptedChatModel(script=[call('search_repositories', query='org:openrewrite', perPage=100), call('search_code', query='JakartaEE10 repo:openrewrite/rewrite-migrate-java path:src/main/resources/META-INF/rewrite/'), say(json.dumps(answer))])
    monkeypatch.setattr(picker_agent, 'get_chat_model', lambda **kw: model)
    target = MigrationTarget(id='jakarta-ee-10', category='Jakarta EE', technology='Jakarta EE', label='Jakarta EE 10', to_version='10', recipe_hint='org.openrewrite.java.migrate.jakarta.JakartaEE10', repo_hint='rewrite-migrate-java')
    profile = CurrentWorkspaceProfile(language=['Java'], language_versions=['1.8'])
    res = pick_recipes(profile.model_dump(), target.model_dump(), tools_report_path=tmp_path / 'tools.md', timeout=60)
    assert res['artifacts'][0]['recipe_id'].endswith('JakartaEE10') and res['artifacts'][0]['match'] == 'exact'
