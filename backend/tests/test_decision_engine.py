"""Tests Laya + Mistral decision engine (stateless, no SHA-256 disk caching)."""
from pathlib import Path
from meaf_agents.common import llm
from meaf_agents.decisions import calibrate, laya_adapter
from meaf_agents.decisions.engine import DecisionEngine, _Verdict, _Verdicts
from meaf_agents.decisions.questions import ALL, NEEDS_TARGET, PRIORITY, ROLE, UPGRADE_PATH, component_card
from tests.decision_fakes import FakeLaya, sure, unsure
CARD = component_card(name='org.acme:widget', ecosystem='maven', scope='compile', language='Java', current='1.0', latest='3.0')

def mistral(monkeypatch, answers, calls=None):

    def ask(schema, system, user, *, model=None):
        if calls is not None:
            calls.append(user)
        return _Verdicts(verdicts=[_Verdict(number=n, question=q, answer=a) for (n, q), a in answers.items()])
    monkeypatch.setenv('MISTRAL_API_KEY', 'fake')
    monkeypatch.setattr(llm, 'ask_structured', ask)

def test_without_any_model_the_documented_default_is_used():
    out = DecisionEngine().decide(CARD, [ROLE, NEEDS_TARGET, PRIORITY, UPGRADE_PATH])
    assert {k: (d.value, d.source) for k, d in out.items()} == {'role': ('library', 'default'), 'needs_target': ('no', 'default'), 'priority': ('medium', 'default'), 'upgrade_path': ('long_term_support', 'default')}

def test_laya_answer_is_accepted_only_when_laya_routes_auto():
    laya_adapter.set_adapter(FakeLaya({'org.acme:widget': {'role': sure(choice='framework'), 'needs_target': {'noul': 0.93, 'route': 'auto', 'abstain': False, 'prediction_set': ['yes']}, 'priority': {'score': 1.8, 'route': 'auto', 'abstain': False}, 'upgrade_path': unsure(choice='newest_stable')}}))
    out = DecisionEngine().decide(CARD, [ROLE, NEEDS_TARGET, PRIORITY, UPGRADE_PATH])
    assert (out['role'].value, out['role'].source) == ('framework', 'laya')
    assert (out['needs_target'].value, out['priority'].value) == ('yes', 'high')
    assert (out['upgrade_path'].value, out['upgrade_path'].source) == ('long_term_support', 'default')

def test_mistral_is_asked_only_for_what_laya_was_unsure_about(monkeypatch):
    calls = []
    laya_adapter.set_adapter(FakeLaya({'org.acme:widget': {'role': sure(choice='testing'), 'needs_target': unsure(noul=0.55)}}))
    mistral(monkeypatch, {(1, 'needs_target'): 'YES'}, calls)
    out = DecisionEngine().decide(CARD, [ROLE, NEEDS_TARGET])
    assert out['role'].source == 'laya' and (out['needs_target'].value, out['needs_target'].source) == ('yes', 'mistral')
    assert len(calls) == 1 and 'id=needs_target' in calls[0] and ('id=role' not in calls[0])

def test_seed_examples_are_valid():
    rows = calibrate.load_rows(calibrate.SEED)
    assert len(rows) >= 60
    for row in rows:
        assert row['state'].startswith('technology: ') and set(row['gold']) == {q.id for q in ALL}
    assert Path(calibrate.SEED).name == 'seed_examples.csv'
