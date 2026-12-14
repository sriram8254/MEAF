"""Decision engine: Mistral (closed list of answers) -> documented default. No Laya, no disk cache."""
from meaf_agents.common import llm
from meaf_agents.decisions.engine import DecisionEngine, _Verdict, _Verdicts
from meaf_agents.decisions.questions import NEEDS_TARGET, PRIORITY, UPGRADE_PATH, component_card

CARD = component_card(name='org.acme:widget', ecosystem='maven', scope='compile', language='Java', current='1.0', latest='3.0')


def mistral(monkeypatch, answers, calls=None, fail=False):

    def ask(schema, system, user, *, model=None):
        if calls is not None:
            calls.append(user)
        if fail:
            raise RuntimeError('Mistral unreachable')
        return _Verdicts(verdicts=[_Verdict(number=n, question=q, answer=a) for (n, q), a in answers.items()])
    monkeypatch.setenv('MISTRAL_API_KEY', 'fake')
    monkeypatch.setattr(llm, 'ask_structured', ask)


def test_without_a_model_the_documented_default_is_used():
    out = DecisionEngine().decide(CARD, [NEEDS_TARGET, PRIORITY, UPGRADE_PATH])
    assert {k: (d.value, d.source) for k, d in out.items()} == {'needs_target': ('no', 'default'), 'priority': ('medium', 'default'), 'upgrade_path': ('long_term_support', 'default')}


def test_mistral_answers_are_used_and_matched_case_insensitively(monkeypatch):
    calls = []
    mistral(monkeypatch, {(1, 'needs_target'): 'YES', (2, 'priority'): 'high', (3, 'upgrade_path'): 'newest_stable'}, calls)
    engine = DecisionEngine()
    out = engine.decide(CARD, [NEEDS_TARGET, PRIORITY, UPGRADE_PATH])
    assert (out['needs_target'].value, out['needs_target'].source) == ('yes', 'mistral')
    assert (out['priority'].value, out['upgrade_path'].value) == ('high', 'newest_stable')
    assert len(calls) == 1 and 'id=needs_target' in calls[0] and 'ALLOWED OPTIONS: yes; no (default)' in calls[0]
    assert engine.counts == {'mistral': 3}


def test_answers_outside_the_allowed_options_fall_back_to_the_default(monkeypatch):
    mistral(monkeypatch, {(1, 'priority'): 'urgent'})
    out = DecisionEngine().decide(CARD, [PRIORITY])
    assert (out['priority'].value, out['priority'].source) == ('medium', 'default')


def test_unreachable_mistral_marks_the_engine_degraded(monkeypatch):
    mistral(monkeypatch, {}, fail=True)
    engine = DecisionEngine()
    out = engine.decide(CARD, [NEEDS_TARGET])
    assert out['needs_target'].source == 'default' and engine.degraded


def test_advisor_llm_switch_turns_mistral_off(monkeypatch):
    calls = []
    mistral(monkeypatch, {(1, 'needs_target'): 'yes'}, calls)
    monkeypatch.setenv('MEAF_ADVISOR_LLM', 'false')
    out = DecisionEngine().decide(CARD, [NEEDS_TARGET])
    assert out['needs_target'].source == 'default' and calls == []


def test_no_laya_module_remains():
    import importlib.util
    assert importlib.util.find_spec('meaf_agents.decisions.laya_adapter') is None
    assert importlib.util.find_spec('meaf_agents.target_advisor.laya_decider') is None
