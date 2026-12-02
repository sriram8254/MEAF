"""Step 2 tests: verifies Umbrella Sub-Spec Suppression, Laya Gate 1 & Gate 2, and Live Release Lookup."""
from meaf_agents import detect_workspace, discover_targets
from meaf_agents.decisions import laya_adapter
from meaf_agents.target_advisor.catalog import language_versions_for
from meaf_agents.target_advisor.releases import ReleaseCatalog
from meaf_agents.version_detection.models import CurrentWorkspaceProfile as P
from tests.decision_fakes import JAVA_EE, NODE_REACT, PYTHON_DJANGO, REGISTRY_PAGES, FakeLaya, FakeRegistry, make_zip, sure

def profile_of(tmp_path, files, name='p.zip'):
    return detect_workspace(make_zip(tmp_path / name, files), logs_dir=tmp_path / 'logs').profile

def advise(profile, pages=REGISTRY_PAGES, **kw):
    registry = FakeRegistry(pages)
    return (discover_targets(profile, releases=ReleaseCatalog(fetch=registry), **kw), registry)

def test_java_ee_sub_specs_are_suppressed_and_laya_picks_recommended(tmp_path):
    laya_adapter.set_adapter(FakeLaya({'technology group: Java': {'recommend_target': sure(choice='java-11')}, 'technology group: Jakarta EE': {'recommend_target': sure(choice='jakarta-ee-10')}}))
    res, _ = advise(profile_of(tmp_path, JAVA_EE))
    rec = [t.id for t in res.targets if t.recommended]
    assert 'java-11' in rec and 'jakarta-ee-10' in rec
    assert not any((word in t.technology.lower() for t in res.targets for word in ('jms', 'validation', 'websocket', 'jpa', 'servlet')))

def test_out_of_yaml_python_and_node_stacks_use_release_lookup_and_laya(tmp_path):
    res, _ = advise(profile_of(tmp_path, PYTHON_DJANGO))
    assert [t.id for t in res.targets] == ['reg-python-3-11', 'reg-python-3-12', 'reg-django-4-2', 'reg-django-5-1']
    laya_adapter.set_adapter(FakeLaya({'technology: lodash': {'needs_target': sure(noul=0.91), 'priority': {'score': 0.1, 'route': 'auto', 'abstain': False}, 'upgrade_path': sure(choice='newest_stable')}}))
    nres, _ = advise(profile_of(tmp_path, NODE_REACT, 'n.zip'))
    assert any((t.id == 'reg-lodash-4' for t in nres.targets))

def test_versions_of_other_languages_never_become_java_zero():
    mixed = P(language=['Java', 'JavaScript'], language_versions=['Java 1.8', 'JavaScript ES5', 'XML 1.0'])
    assert language_versions_for(mixed, 'java') == [(8,)]
