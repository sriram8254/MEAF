"""Central decision engine: Laya (when route=='auto' and not abstain) -> Mistral closed-list -> Default.
No SHA-256 disk caching."""
from __future__ import annotations
from meaf_agents.common.key_steps import traced as _key_trace, detail as _key_detail
from dataclasses import dataclass, field
from typing import Literal
from pydantic import BaseModel, Field
from meaf_agents.common import llm
from meaf_agents.common.run_logging import event
from meaf_agents.common.config import env_bool
from meaf_agents.decisions import laya_adapter
BATCH = 20
YES, NO = ('yes', 'no')

@dataclass(frozen=True)
class Question:
    id: str
    type: Literal['choice', 'score', 'noul']
    instructions: str
    default: str
    criteria: tuple[tuple[str, str], ...] = ()

    @property
    def options(self) -> list[str]:
        return [YES, NO] if self.type == 'noul' else [c[0] for c in self.criteria]

    def laya_schema(self) -> dict:
        schema: dict = {'type': self.type, 'instructions': self.instructions}
        if self.type == 'choice':
            schema['criteria'] = {k: v for k, v in self.criteria}
        elif self.type == 'score':
            schema['criteria'] = [c[0] for c in self.criteria]
        return schema

@dataclass
class Decision:
    value: str
    source: str
    detail: str = ''

class _Verdict(BaseModel):
    number: int = Field(description='The number of the case this answer belongs to.')
    question: str = Field(description='The question id.')
    answer: str = Field(description='Exactly one of the allowed options for that question.')

class _Verdicts(BaseModel):
    verdicts: list[_Verdict] = Field(default_factory=list)
_SYSTEM = 'You are a careful software-modernisation reviewer. For every numbered case you get a short\nfact card and one or more questions. Each question lists its allowed options.\nAnswer every question with EXACTLY one of its allowed options, copied letter for letter.\nUse only the facts on the card and well-established knowledge about the named technology.\nIf you are not sure, choose the option marked (default).'

def _read_laya(q: Question, ans: dict) -> tuple[str | None, bool]:
    value: str | None = None
    if q.type == 'choice':
        value = ans.get('choice')
    elif q.type == 'score':
        score = ans.get('score')
        if isinstance(score, (int, float)) and q.options:
            value = q.options[max(0, min(len(q.options) - 1, int(round(score))))]
        elif isinstance(score, str):
            value = score
    else:
        p = ans.get('noul')
        if isinstance(p, bool):
            value = YES if p else NO
        elif isinstance(p, (int, float)):
            value = YES if p >= 0.5 else NO
        elif isinstance(p, str) and p.lower() in (YES, NO):
            value = p.lower()
    if value not in q.options:
        return (None, False)
    plausible = ans.get('prediction_set')
    sure = ans.get('route') == 'auto' and (not ans.get('abstain')) and (not (isinstance(plausible, (list, tuple, set)) and len(plausible) > 1))
    return (value, sure)

@dataclass
class DecisionEngine:
    role: str = 'advisor'
    use_llm: bool = True
    degraded: bool = False
    counts: dict[str, int] = field(default_factory=dict)

    def _laya(self):
        return laya_adapter.get_adapter()

    def _llm_on(self) -> bool:
        return self.use_llm and env_bool(f'MEAF_{self.role.upper()}_LLM', True) and llm.llm_available()

    def _count(self, source: str) -> None:
        self.counts[source] = self.counts.get(source, 0) + 1

    def decide(self, state: str, questions: list[Question]) -> dict[str, Decision]:
        return self.decide_many([(state, questions)])[0]

    @_key_trace('decisions')
    def decide_many(self, cases: list[tuple[str, list[Question]]]) -> list[dict[str, Decision]]:
        results: list[dict[str, Decision]] = [{} for _ in cases]
        open_items: list[tuple[int, Question, str | None]] = []
        laya = self._laya()
        laya_ok = laya.available()
        event('LAYA_STATUS', {'available': laya_ok, 'enabled': getattr(laya, 'enabled', None), 'error': getattr(laya, 'error', None)})
        for i, (state, questions) in enumerate(cases):
            answers: dict[str, dict] = {}
            if laya_ok:
                try:
                    answers = laya.predict(state, {q.id: q.laya_schema() for q in questions})
                except Exception:
                    self.degraded = True
            for q in questions:
                value, sure = _read_laya(q, answers.get(q.id) or {})
                if value is not None and sure:
                    results[i][q.id] = Decision(value, 'laya')
                    self._count('laya')
                else:
                    open_items.append((i, q, value))
        if open_items and self._llm_on():
            for start in range(0, len(open_items), BATCH):
                chunk = open_items[start:start + BATCH]
                for (i, q, _), value in zip(chunk, self._ask_mistral(cases, chunk)):
                    if value is not None:
                        results[i][q.id] = Decision(value, 'mistral')
                        self._count('mistral')
        for i, q, _ in open_items:
            if q.id not in results[i]:
                results[i][q.id] = Decision(q.default, 'default')
                self._count('default')
        event('DECISION_RESULTS', [{key: {'value': d.value, 'source': d.source, 'detail': d.detail} for key, d in row.items()} for row in results])
        return results

    def _ask_mistral(self, cases: list[tuple[str, list[Question]]], chunk: list[tuple[int, Question, str | None]]) -> list[str | None]:
        lines: list[str] = []
        for n, (i, q, guess) in enumerate(chunk, start=1):
            options = '; '.join((f"{name}{(' (default)' if name == q.default else '')}{(' = ' + meaning if meaning else '')}" for name, meaning in q.criteria or ((YES, ''), (NO, ''))))
            hint = f'\nA fast first-pass model leaned towards: {guess} (not sure).' if guess else ''
            lines.append(f'CASE {n}\nFACT CARD:\n{cases[i][0]}\nQUESTION id={q.id}: {q.instructions}\nALLOWED OPTIONS: {options}{hint}')
        try:
            out = llm.ask_structured(_Verdicts, _SYSTEM, '\n\n'.join(lines), model=llm.model_name(self.role))
        except Exception:
            self.degraded = True
            return [None] * len(chunk)
        by_key = {(v.number, v.question): v.answer.strip() for v in out.verdicts}
        answers: list[str | None] = []
        for n, (_, q, _) in enumerate(chunk, start=1):
            raw = by_key.get((n, q.id))
            match = next((o for o in q.options if raw is not None and o.lower() == raw.lower()), None)
            answers.append(match)
        return answers

def get_engine(role: str='advisor', *, use_llm: bool=True) -> DecisionEngine:
    return DecisionEngine(role=role, use_llm=use_llm)
