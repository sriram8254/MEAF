"""Step 2 tests: umbrella sub-spec suppression, Mistral gate for out-of-catalog technologies, live release lookup."""
from meaf_agents import detect_workspace, discover_targets
from meaf_agents.common import llm
from meaf_agents.decisions.engine import _Verdict, _Verdicts
from meaf_agents.target_advisor.catalog import language_versions_for
from meaf_agents.target_advisor.releases import ReleaseCatalog
from meaf_agents.version_detection.models import CurrentWorkspaceProfile as P
from tests.decision_fakes import JAVA_EE, NODE_REACT, PYTHON_DJANGO, REGISTRY_PAGES, FakeRegistry, make_zip


def profile_of(tmp_path, files, name='p.zip'):
    return detect_workspace(make_zip(tmp_path / name, files), logs_dir=tmp_path / 'logs').profile


def advise(profile, pages=REGISTRY_PAGES, **kw):
    registry = FakeRegistry(pages)
    return (discover_targets(profile, releases=ReleaseCatalog(fetch=registry), **kw), registry)


def test_java_ee_sub_specs_are_suppressed_and_recommendation_is_deterministic(tmp_path):
    res, _ = advise(profile_of(tmp_path, JAVA_EE))
    rec = [t.id for t in res.targets if t.recommended]
    assert 'java-21' in rec
    assert len({t.group for t in res.targets if t.recommended}) == len(rec)      # at most one per technology
    assert not any((word in t.technology.lower() for t in res.targets for word in ('jms', 'validation', 'websocket', 'jpa', 'servlet')))
    again, _ = advise(profile_of(tmp_path, JAVA_EE, 'again.zip'))
    assert [t.model_dump() for t in again.targets] == [t.model_dump() for t in res.targets]


def test_out_of_catalog_python_stack_uses_release_lookup(tmp_path):
    res, _ = advise(profile_of(tmp_path, PYTHON_DJANGO))
    assert [t.id for t in res.targets] == ['reg-python-3-11', 'reg-python-3-12', 'reg-django-4-2', 'reg-django-5-1']


def test_library_gets_its_own_target_only_when_mistral_says_so(tmp_path, monkeypatch):
    profile = profile_of(tmp_path, NODE_REACT, 'n.zip')
    without, _ = advise(profile)
    assert not any(t.id.startswith('reg-lodash') for t in without.targets)

    def ask(schema, system, user, *, model=None):
        verdicts = []
        for block in user.split('\n\n'):
            number = int(block.split('\n', 1)[0].split()[1])
            qid = block.split('QUESTION id=')[1].split(':', 1)[0]
            lodash = 'technology: lodash' in block
            answer = {'needs_target': 'yes' if lodash else 'no', 'priority': 'high', 'upgrade_path': 'newest_stable'}[qid]
            verdicts.append(_Verdict(number=number, question=qid, answer=answer))
        return _Verdicts(verdicts=verdicts)
    monkeypatch.setenv('MISTRAL_API_KEY', 'fake')
    monkeypatch.setattr(llm, 'ask_structured', ask)
    with_model, _ = advise(profile)
    assert any(t.id == 'reg-lodash-4' for t in with_model.targets)
    assert 'mistral' in ' '.join(with_model.trace)


def test_versions_of_other_languages_never_become_java_zero():
    mixed = P(language=['Java', 'JavaScript'], language_versions=['Java 1.8', 'JavaScript ES5', 'XML 1.0'])
    assert language_versions_for(mixed, 'java') == [(8,)]
