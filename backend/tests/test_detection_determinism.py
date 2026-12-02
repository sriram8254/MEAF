"""Step 1 tests: verifies session.txt logging, no Java 0 bug, no modelVersion 4.0.0 bug."""
import json
from pathlib import Path
from meaf_agents import detect_workspace
from meaf_agents.version_detection.models import CurrentWorkspaceProfile, LanguageVersion
from tests.decision_fakes import DOTNET, GO, JAVA_EE, NODE_REACT, PYTHON_DJANGO, make_zip

def detect(tmp_path, files, name='p.zip'):
    return detect_workspace(make_zip(tmp_path / name, files), logs_dir=tmp_path / 'logs')

def test_session_txt_is_written_and_java_ee_bugs_are_fixed(tmp_path):
    res = detect(tmp_path, JAVA_EE)
    p = res.profile
    assert (tmp_path / 'logs' / 'session.txt').is_file()
    assert Path(res.response.log_path).name == 'session.txt'
    assert p['build_system'] == 'Maven'
    assert p['build_version'] is None
    assert p['language'][0] == 'Java' and p['language_versions'] == ['Java 8']

def test_language_details_prevents_java_zero_bug():
    p = CurrentWorkspaceProfile(language_details=[LanguageVersion(language='Java', version='1.8'), LanguageVersion(language='HTML', version='5'), LanguageVersion(language='XML', version='1.0')])
    assert p.language == ['Java', 'HTML', 'XML']
    assert p.language_versions[0] == 'Java 1.8'

def test_other_stacks_detected_cleanly(tmp_path):
    py = detect(tmp_path, PYTHON_DJANGO, 'py.zip').profile
    assert py['language'] == ['Python'] and py['language_versions'] == ['Python 3.8']
    node = detect(tmp_path, NODE_REACT, 'node.zip').profile
    assert node['build_system'] == 'npm'
    dn = detect(tmp_path, DOTNET, 'dn.zip').profile
    assert dn['language'] == ['C#'] and dn['build_version'] == '3.1.426'
    go = detect(tmp_path, GO, 'go.zip').profile
    assert go['language_versions'] == ['Go 1.16']
