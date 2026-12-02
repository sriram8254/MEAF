# uv run --no-project python .\MEAF_Remove_Laya.py --check

# uv run --no-project python .\MEAF_Remove_Laya.py
# uv sync
# uv run uvicorn app.main:app --reload --port 8000

"""Update MEAF Project K to use only Mistral. Run from MEAF/backend."""
import argparse
import ast
import os
import re
import sys
import tempfile
from datetime import datetime
from pathlib import Path

ENGINE = r'''
"""Ask Mistral questions with a fixed list of allowed answers."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field

from meaf_agents.common import llm
from meaf_agents.common.config import env_bool
from meaf_agents.common.key_steps import detail, traced

BATCH = 20
SYSTEM = (
    'You are a software migration reviewer. Each case has project facts and one question. '
    'For each case, return the case number, question ID, and one answer from its allowed options. '
    'Use the project facts and established knowledge. When unsure, use the marked default.'
)


@dataclass(frozen=True)
class Question:
    id: str
    type: Literal['choice', 'score', 'noul']
    instructions: str
    default: str
    criteria: tuple[tuple[str, str], ...] = ()

    @property
    def options(self) -> list[str]:
        return ['yes', 'no'] if self.type == 'noul' else [name for name, _ in self.criteria]


@dataclass
class Decision:
    value: str
    source: str
    detail: str = ''


class _Verdict(BaseModel):
    number: int
    question: str
    answer: str


class _Verdicts(BaseModel):
    verdicts: list[_Verdict] = Field(default_factory=list)


@dataclass
class DecisionEngine:
    role: str = 'advisor'
    use_llm: bool = True
    degraded: bool = False
    counts: dict[str, int] = field(default_factory=dict)

    provider = 'mistral'

    def _llm_on(self) -> bool:
        return (
            self.use_llm and env_bool(f'MEAF_{self.role.upper()}_LLM', True)
            and llm.llm_available()
        )

    def _count(self, source: str) -> None:
        self.counts[source] = self.counts.get(source, 0) + 1

    def decide(self, state: str, questions: list[Question]) -> dict[str, Decision]:
        return self.decide_many([(state, questions)])[0]

    @traced('decisions')
    def decide_many(self, cases: list[tuple[str, list[Question]]]) -> list[dict[str, Decision]]:
        results: list[dict[str, Decision]] = [{} for _ in cases]
        pending = [(index, question) for index, (_, questions) in enumerate(cases)
                   for question in questions]
        if pending and self._llm_on():
            for start in range(0, len(pending), BATCH):
                chunk = pending[start:start + BATCH]
                answers = self._ask_mistral(cases, chunk)
                for (index, question), value in zip(chunk, answers):
                    if value is not None:
                        results[index][question.id] = Decision(value, 'mistral')
                        self._count('mistral')
        for index, question in pending:
            if question.id not in results[index]:
                self.degraded = True
                results[index][question.id] = Decision(question.default, 'default', 'No valid Mistral answer.')
                self._count('default')
        return results

    def _ask_mistral(self, cases, chunk) -> list[str | None]:
        cards = []
        for number, (index, question) in enumerate(chunk, start=1):
            allowed = []
            for name, meaning in question.criteria or tuple((value, '') for value in question.options):
                option = name + (' (default)' if name == question.default else '')
                allowed.append(option + (f' = {meaning}' if meaning else ''))
            cards.append(
                f'CASE {number}\nFACT CARD:\n{cases[index][0]}\n'
                f'QUESTION id={question.id}: {question.instructions}\n'
                f'ALLOWED OPTIONS: {"; ".join(allowed)}'
            )
        try:
            result = llm.ask_structured(_Verdicts, SYSTEM, '\n\n'.join(cards), model=llm.model_name(self.role))
        except Exception as exc:
            detail('MODEL_DECISION_ERROR', {'type': type(exc).__name__})
            return [None] * len(chunk)
        answers = {(v.number, v.question): v.answer.strip().casefold() for v in result.verdicts}
        return [
            next((value for value in question.options
                  if value.casefold() == answers.get((number, question.id))), None)
            for number, (_, question) in enumerate(chunk, start=1)
        ]


def get_engine(role: str = 'advisor', *, use_llm: bool = True) -> DecisionEngine:
    engine = DecisionEngine(role=role, use_llm=use_llm)
    detail('DECISION_PROVIDER', {'provider': engine.provider, 'enabled': engine._llm_on()})
    return engine
'''.lstrip("\n")

RECOMMENDATION = r'''
"""Mistral recommendations checked against MEAF compatibility rules."""
import json
from pydantic import BaseModel, Field
from meaf_agents.common import llm
from meaf_agents.common.key_steps import detail, traced
from meaf_agents.target_advisor.compat import validate_selection

MAX_RECOMMENDED = 4


class _Pick(BaseModel):
    target_id: str
    reason: str = Field(description='One short sentence explaining this recommendation.')


class _Plan(BaseModel):
    selections: list[_Pick] = Field(default_factory=list)
    notes: str = ''


_SYSTEM = """You advise on software migration using only the provided project facts
and existing candidate targets. Select a suitable combination for this project.
Return candidate target IDs exactly; never invent a technology, version, requirement,
or recipe. Choose at most one target per technology group and respect max_recommended.
Check requirements against the combined selected versions and detected current versions.
LTS and version recency are context, not mandatory selection rules. Do not automatically
choose the highest LTS, newest version, or an old catalog recommendation.
Give one short reason for each selected target. Unknown facts stay unknown.
A release being available does not establish server compatibility or recipe coverage.
You may return no selections if the evidence is insufficient.
If validation feedback is supplied, revise the plan to address it."""


@traced('recommend')
def recommend(targets, paths=None, *, profile=None, engine=None):
    limit = MAX_RECOMMENDED
    for target in targets:
        target.recommended = False
    if not targets:
        return []
    enabled = engine is not None and engine._llm_on()
    if not enabled:
        if engine is not None:
            engine.degraded = True
        detail('RECOMMENDATIONS_UNAVAILABLE', {'reason': 'Mistral is disabled, unavailable, or discovery used its fallback.'})
        return []
    by_id = {target.id: target for target in targets}
    if len(by_id) != len(targets):
        engine.degraded = True
        detail('RECOMMENDATIONS_UNAVAILABLE', {'reason': 'Candidate IDs are not unique.'})
        return []
    candidates = []
    for target in targets:
        item = target.model_dump(mode='json')
        item.pop('recommended', None)
        candidates.append(item)
    context = {
        'profile': profile.model_dump(mode='json') if profile is not None else {},
        'candidates': candidates,
        'max_recommended': limit,
    }
    feedback = []
    for attempt in range(1, 3):
        request = {**context, 'validation_feedback': feedback}
        detail('RECOMMENDATION_REQUEST', {
            'attempt': attempt, 'candidate_count': len(candidates),
        })
        try:
            raw = llm.ask_structured(_Plan, _SYSTEM, json.dumps(request, ensure_ascii=False),
                                     model=llm.model_name('advisor'))
            plan = raw if isinstance(raw, _Plan) else _Plan.model_validate(raw)
        except Exception as exc:
            engine.degraded = True
            detail('RECOMMENDATION_ERROR', {'type': type(exc).__name__})
            return []
        ids = [pick.target_id for pick in plan.selections]
        detail('RECOMMENDATION_RESPONSE', {'attempt': attempt, 'target_ids': ids})
        feedback = []
        if len(ids) > limit:
            feedback.append(f'Choose at most {limit} targets.')
        if len(set(ids)) != len(ids):
            feedback.append('Do not repeat target IDs.')
        unknown = [tid for tid in ids if tid not in by_id]
        if unknown:
            feedback.append('Unknown target IDs: ' + ', '.join(unknown))
        if any(not pick.reason.strip() for pick in plan.selections):
            feedback.append('Each selected target needs a short explanation.')
        chosen = [by_id[tid] for tid in ids if tid in by_id]
        issues = validate_selection(chosen, targets) if chosen else []
        feedback.extend(issue.message for issue in issues if issue.level == 'error')
        detail('RECOMMENDATION_VALIDATION', {
            'attempt': attempt, 'errors': feedback,
            'issues': [issue.model_dump(mode='json') for issue in issues],
        })
        if not feedback:
            for pick in plan.selections:
                target = by_id[pick.target_id]
                target.recommended = True
                target.rationale = pick.reason.strip()
            engine._count('mistral')
            detail('RECOMMENDATIONS_RESULT', {
                'source': 'mistral', 'target_ids': ids,
                'reasons': {pick.target_id: pick.reason.strip() for pick in plan.selections},
            })
            return ids
    engine.degraded = True
    detail('RECOMMENDATIONS_UNAVAILABLE', {'reason': 'Mistral returned an invalid plan twice.', 'errors': feedback})
    return []
'''.lstrip("\n")

TEST_HELPER = r'''
def _install_mistral_answers(monkeypatch):
    import json
    import re
    from meaf_agents.common import llm
    monkeypatch.setenv('MISTRAL_API_KEY', 'offline-test-key')

    def answer(schema, system, user, *, model=None):
        if schema.__name__ == '_Plan':
            request = json.loads(user)
            ids = {t['id'] for t in request['candidates']}
            picks = [tid for tid in ('java-11', 'jakarta-ee-10') if tid in ids]
            return schema(selections=[{'target_id': tid, 'reason': 'Offline test choice.'} for tid in picks])
        verdicts = []
        for case in re.split(r'(?=CASE \d+\n)', user):
            match = re.search(r'CASE (\d+).*?QUESTION id=(\w+):', case, re.S)
            if not match:
                continue
            number, question = int(match.group(1)), match.group(2)
            values = {'needs_target': 'yes' if 'technology: lodash\n' in case else 'no',
                      'priority': 'low', 'upgrade_path': 'newest_stable', 'role': 'library'}
            verdicts.append({'number': number, 'question': question, 'answer': values[question]})
        return schema(verdicts=verdicts)

    monkeypatch.setattr(llm, 'ask_structured', answer)
'''


def update_advisor_tests(source):
    tree = ast.parse(source)
    edits = []
    revised = 0
    for node in tree.body:
        if isinstance(node, ast.ImportFrom):
            if node.module == 'meaf_agents.decisions' and any(alias.name == 'laya_adapter' for alias in node.names):
                edits.append((node, ''))
            if node.module == 'tests.decision_fakes':
                kept = [alias.name for alias in node.names if alias.name not in {'FakeLaya', 'sure', 'unsure'}]
                if kept:
                    edits.append((node, 'from tests.decision_fakes import ' + ', '.join(kept)))
        if isinstance(node, ast.FunctionDef) and node.name.startswith('test_') and 'laya' in node.name:
            node.name = node.name.replace('_laya_picks_recommended', '_mistral_picks_recommended').removesuffix('_and_laya')
            if not any(arg.arg == 'monkeypatch' for arg in node.args.args):
                node.args.args.append(ast.arg(arg='monkeypatch'))
            node.body = [statement for statement in node.body if not (
                isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call)
                and isinstance(statement.value.func, ast.Attribute) and statement.value.func.attr == 'set_adapter'
            )]
            node.body.insert(0, ast.parse('_install_mistral_answers(monkeypatch)').body[0])
            edits.append((node, ast.unparse(node)))
            revised += 1
    source = replace_nodes(source, edits)
    if revised and top_level(source, '_install_mistral_answers') is None:
        source += '\n\n' + TEST_HELPER
    return with_docstring(source, 'Test catalog suppression and public release lookup with mocked Mistral.')


def update_decision_tests(source):
    if not re.search(r'\b(?:calibrate|laya_adapter)\b', source):
        return source
    edits = []
    for node in ast.parse(source).body:
        if isinstance(node, ast.ImportFrom) and node.module in ('pathlib', 'meaf_agents.decisions', 'tests.decision_fakes'):
            edits.append((node, ''))
        elif isinstance(node, ast.FunctionDef) and (
            'laya' in node.name or node.name == 'test_seed_examples_are_valid'
        ):
            edits.append((node, ''))
    source = replace_nodes(source, edits)
    source += '''


def test_mistral_answers_are_checked_against_allowed_options(monkeypatch):
    calls = []
    mistral(monkeypatch, {(1, 'role'): 'framework', (2, 'needs_target'): 'maybe'}, calls)
    out = DecisionEngine().decide(CARD, [ROLE, NEEDS_TARGET])
    assert (out['role'].value, out['role'].source) == ('framework', 'mistral')
    assert (out['needs_target'].value, out['needs_target'].source) == ('no', 'default')
    assert len(calls) == 1
'''
    return with_docstring(source, 'Test Mistral answers and defaults.')


def update_old_logging_tests(source):
    if 'class FakeAgent:' not in source or 'laya_adapter' not in source:
        if 'laya' in source.lower():
            raise ValueError('The local logging tests still reference the removed provider. Review that test file.')
        return source
    source = re.sub(r'(?m)^ +class FakeAgent:\n.*?(?=^ +from meaf_agents.target_advisor import advisor)',
                    '', source, flags=re.S)
    source = re.sub(r"(?m)^ +['\"]LAYA_ENABLED['\"]:.+\n", '', source)
    source = source.replace('release parser, Laya adapter, and Maven helpers', 'release parser and Maven helpers')
    source = re.sub(
        r"for expected in \['RUN_CREATED'.*?\]:",
        "for expected in ['RUN_STARTED','DECISION_PROVIDER','CATALOG_MATCH','FINAL_TARGETS_SENT_TO_UI',\n"
        "                   'GITHUB_SEARCH_FINISHED','API_REQUEST','API_RESULT','BUILD_STARTED',\n"
        "                   'BUILD_FINISHED','TARGET_SELECTION','DOWNLOAD_PREPARED','STAGE_STATUS']:",
        source, flags=re.S,
    )
    for key in ('TEST', 'FULL', 'A', 'B', 'C', 'D', 'VALUE', 'ASYNC'):
        source = re.sub(rf"(\b(?:emit|event)\(){key!r}", rf"\g<1>'KEY_{key}'", source)
    source = source.replace("'HTTP_REQUEST',text", "'API_REQUEST',text").replace("'HTTP_RESPONSE',text", "'API_RESULT',text")
    source = source.replace("self.assertIn('17',text)", "self.assertNotIn('version',text)")
    source = source.replace("self.assertIn('body retained',log.path.read_text())", "self.assertNotIn('body retained',log.path.read_text())")
    source = source.replace('print("BUILD SAMPLE")', 'print(chr(65) * 20)')
    source = source.replace("self.assertIn('BUILD SAMPLE',text);self.assertIn('PROCESS_RESPONSE',text)",
                            "self.assertEqual(result.stdout.strip(),'A'*20);self.assertNotIn('A'*20,text);self.assertIn('BUILD_FINISHED',text)")
    source = source.replace("callback.on_llm_end({'answer':'answer','input_tokens':2},run_id='m1')",
                            "callback.on_llm_error(ValueError('sample error'),run_id='m1')")
    source = source.replace("self.assertIn('MISTRAL_REQUEST',text);self.assertIn('MISTRAL_RESPONSE',text)",
                            "self.assertNotIn('MISTRAL_REQUEST',text);self.assertIn('MISTRAL_ERROR',text)")
    source = source.replace("logger.write('FINAL STRUCTURED PROFILE',{'language':['Java']})",
                            "audit.event('DETECTION_PROFILE',{'language':['Java']})")
    source = source.replace("self.assertIn('FILE END',text);self.assertNotIn('truncated',text)",
                            "self.assertNotIn('FILE END',text);self.assertNotIn('truncated',text)")
    source = source.replace("self.assertIn('FINAL STRUCTURED PROFILE',text);self.assertIn('full detection report',text)",
                            "self.assertIn('SOURCE_DISCOVERY_FINAL',text);self.assertNotIn('full detection report',text)")
    return source


def top_level(source, name):
    return next(
        (node for node in ast.parse(source).body
         if isinstance(node, (ast.FunctionDef, ast.ClassDef)) and node.name == name),
        None,
    )


def replace_nodes(source, replacements):
    lines = source.splitlines(keepends=True)
    for node, replacement in sorted(replacements, key=lambda item: item[0].lineno, reverse=True):
        start = min([node.lineno, *(d.lineno for d in getattr(node, 'decorator_list', []))])
        lines[start - 1:node.end_lineno] = [replacement + '\n'] if replacement else []
    return ''.join(lines)


def with_docstring(source, text):
    tree = ast.parse(source)
    if ast.get_docstring(tree) is None:
        return f'"""{text}"""\n' + source
    return replace_nodes(source, [(tree.body[0], f'"""{text}"""')])


def update_advisor(source):
    modules = {
        'meaf_agents.decisions.engine',
        'meaf_agents.target_advisor.laya_decider',
        'meaf_agents.target_advisor.mistral_controller',
    }
    tree = ast.parse(source)
    imports = [node for node in tree.body if isinstance(node, ast.ImportFrom) and node.module in modules]
    names = {alias.name for node in imports for alias in node.names}
    required = {'DecisionEngine', 'get_engine', 'discover_out_of_yaml', 'recommend'}
    if names != required or any(alias.asname for node in imports for alias in node.names):
        raise ValueError('Advisor imports differ from the supported Project K versions.')
    first, *others = imports
    source = replace_nodes(source, [
        (first, 'from meaf_agents.decisions.engine import DecisionEngine, get_engine\n'
                'from meaf_agents.target_advisor.discovery import discover_out_of_yaml\n'
                'from meaf_agents.target_advisor.recommendation import recommend'),
        *((node, '') for node in others),
    ])
    if 'Select targets manually if no recommendation is shown.' not in source:
        function = top_level(source, '_discover')
        if function is None:
            raise ValueError('Could not find the advisor execution method.')
        notes = next(
            (node for node in function.body if isinstance(node, ast.Assign)
             and any(isinstance(t, ast.Name) and t.id == 'notes' for t in node.targets)),
            None,
        )
        if notes:
            lines = source.splitlines(keepends=True)
            line = lines[notes.lineno - 1]
            indent = line[:len(line) - len(line.lstrip())]
            lines[notes.end_lineno:notes.end_lineno] = [
                indent + 'if targets and not any(target.recommended for target in targets):\n',
                indent + '    notes.append("Select targets manually if no recommendation is shown.")\n',
            ]
            source = ''.join(lines)
    return with_docstring(source, 'Find migration candidates and validate the Mistral recommendation.')


def update_discovery(source):
    removals = [(node, '') for name in ('_is_lts', 'preference', 'recommend')
                if (node := top_level(source, name)) is not None]
    if top_level(source, 'discover_out_of_yaml') is None:
        raise ValueError('Could not find the existing release discovery function.')
    compatibility = 'meaf_agents.target_advisor.compat'
    for node in ast.parse(source).body:
        if isinstance(node, ast.ImportFrom) and node.module == compatibility:
            if {alias.name for alias in node.names} <= {'has_errors', 'validate_selection'}:
                removals.append((node, ''))
    source = replace_nodes(source, removals)
    source = source.replace(', target_group_card', '')
    source = re.sub(r'^MAX_RECOMMENDED\s*=\s*\d+[ \t]*\n', '', source, flags=re.M)
    function = top_level(source, 'discover_out_of_yaml')
    if ast.get_docstring(function):
        doc = function.body[0]
        line = source.splitlines()[doc.lineno - 1]
        indent = line[:len(line) - len(line.lstrip())]
        source = replace_nodes(source, [(doc, indent + '"""Look up release lines and check recipe candidates."""')])
    return with_docstring(source, 'Find migration targets outside the verified catalog.')


def update_logging(source):
    function = top_level(source, 'project')
    if function is None:
        raise ValueError('Could not find the crisp log event filter.')
    for node in ast.walk(function):
        test = node.test if isinstance(node, ast.If) else None
        if (isinstance(test, ast.Compare) and isinstance(test.left, ast.Name)
                and test.left.id == 'name' and len(test.comparators) == 1
                and isinstance(test.comparators[0], ast.Constant)
                and test.comparators[0].value == 'LAYA_STATUS'):
            lines = source.splitlines(keepends=True)
            del lines[node.lineno - 1:node.body[-1].end_lineno]
            return ''.join(lines)
    return source


def update_pyproject(source):
    source = re.sub(r"(?mi)^[ \t]*(['\"])laya(?:[<>=!~; \[][^'\"\n]*)?\1[ \t]*,?[ \t]*(?:#[^\n]*)?\n", '', source)
    sections = re.split(r'(?m)(?=^\s*\[[^\n]+\]\s*$)', source)
    for index, section in enumerate(sections):
        if section.lstrip().startswith('[project.optional-dependencies]'):
            section = re.sub(r'(?m)^[ \t]*laya[ \t]*=[ \t]*\[[^]]*\][^\n]*\n?', '', section)
            header, _, remainder = section.lstrip().partition('\n')
            if not remainder.strip():
                section = '\n'
            sections[index] = section
    final = ''.join(sections)
    if re.search(r'(?i)\blaya\b', final):
        raise ValueError('Found another Laya declaration in pyproject.toml. Review that declaration first.')
    return final


def clean_env(source):
    return re.sub(r'(?m)^[ \t]*# [- ]+Laya[^\n]*\n.*?(?=^[ \t]*# [- ]+live release lookup)', '',
                  source, flags=re.S)


def remove_env_settings(source):
    return re.sub(r'(?m)^[ \t]*(?:(?:#[ \t]*|export[ \t]+))?LAYA_[A-Z_]+[ \t]*=[^\n]*\n?', '', source)


def update_readme(source):
    new = source.replace(' --extra laya', '')
    new = re.sub(r'(?m)^Optional Laya installation and calibration.*?^## Checks and limits\s*',
                 '## Checks and limits\n\n', new, flags=re.S)
    new = re.sub(r'(?m)^# 3\. Optional: Install & calibrate Laya.*?(?=^# 4\.)', '', new, flags=re.S)
    new = new.replace(' and laya_calibration folder', '')
    new = new.replace('\nand laya_calibration folder', '')
    new = new.replace(' Laya calibration can be reused.', '')
    new = new.replace('and all 97 seed calibration rows were checked.', 'were checked.')
    new = new.replace('Mistral, Laya, GitHub', 'Mistral, GitHub')
    new = new.replace(' + Laya + ', ' + ')
    new = re.sub(
        r'(?m)^   │   2\. Stage 2 — Out-of-YAML Discovery .*?(?=^   ▼\ntargets)',
        '   │   2. Release lookup and recipe verification for technologies outside the catalog\n'
        '   │   3. Mistral proposes targets and Python checks their compatibility\n', new, flags=re.S,
    )
    return new


def update_conftest(source):
    return ''.join(line for line in source.splitlines(keepends=True) if 'laya' not in line.lower())


def update_fakes(source):
    return with_docstring(
        replace_nodes(source, [(node, '') for name in ('FakeLaya', 'sure', 'unsure')
                                if (node := top_level(source, name))]),
        'Offline fixtures for public release sources.',
    )


def update_pipeline_test(source):
    name = 'test_whole_pipeline_runs_in_process_on_background_threads'
    fn = top_level(source, name)
    if fn and 'MEAF_ADVISOR_LLM' not in ast.get_source_segment(source, fn):
        start = fn.body[0].lineno - 1
        lines = source.splitlines(keepends=True)
        line = lines[start]
        indent = line[:len(line) - len(line.lstrip())]
        lines.insert(start, indent + "monkeypatch.setenv('MEAF_ADVISOR_LLM', 'false')\n")
        return ''.join(lines)
    return source


def atomic_write(path, data):
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix='project-k-')
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def install(check=False):
    root = Path.cwd()
    agents = root / 'meaf_agents'
    target = agents / 'target_advisor'
    decisions = agents / 'decisions'
    tests = root / 'tests'
    legacy = target / 'laya_decider.py'
    discovery = target / 'discovery.py'
    logger = agents / 'common' / 'key_steps.py'
    project = root / 'pyproject.toml'
    if not (target / 'advisor.py').is_file() or not project.is_file():
        raise ValueError('Run this updater from MEAF/backend.')
    if not logger.is_file():
        raise ValueError('Apply the shorter single-run logging update first.')
    if discovery.exists() and legacy.exists():
        raise ValueError('Both advisor discovery files exist. Review them before upgrading.')
    if not legacy.is_file() and not discovery.is_file():
        raise ValueError('Could not find the advisor discovery file.')

    originals = {}
    changes = {}

    def edit(path, transform, default=None, optional=False):
        if path.is_file():
            original = path.read_bytes()
            source = original.decode('utf-8-sig').replace('\r\n', '\n')
        elif default is not None:
            original, source = None, default
        elif optional:
            return
        else:
            raise ValueError(f'Missing file: {path.name}')
        result = transform(source)
        if path.suffix == '.py':
            compile(result, str(path), 'exec')
        if result != source or original is None:
            originals[path] = original
            changes[path] = result.encode('utf-8')

    def replace_known(path, text, accepted=None):
        if path.exists() and accepted:
            existing = path.read_text(encoding='utf-8-sig')
            if existing != text and not accepted(existing):
                raise ValueError(f'{path.name} differs from the supported version.')
        edit(path, lambda _: text, default=text)

    if legacy.is_file():
        edit(discovery, update_discovery, default=legacy.read_text(encoding='utf-8-sig'))
        edit(target / 'advisor.py', update_advisor)
    replace_known(decisions / 'engine.py', ENGINE, lambda s: top_level(s, '_read_laya') is not None)
    replace_known(target / 'recommendation.py', RECOMMENDATION, lambda _: False)
    edit(logger, update_logging)
    edit(decisions / '__init__.py', lambda s: with_docstring(s, 'Structured Mistral decisions.'))
    edit(decisions / 'questions.py', lambda s: with_docstring(s, 'Decision questions and fact cards.'))
    edit(project, update_pyproject)
    edit(root / '.env.example', lambda s: remove_env_settings(clean_env(s)), optional=True)
    edit(root / '.env', remove_env_settings, optional=True)
    edit(root.parent / 'README.md', update_readme, optional=True)
    edit(root.parent / '.gitignore', lambda s: s.replace(
        '# Agent session logs and Laya calibration', '# Agent session logs and local backups',
    ).replace('backend/laya_calibration/\n', 'backend/project_k_cleanup_backups/\n'), optional=True)
    edit(tests / 'conftest.py', update_conftest, optional=True)
    edit(tests / 'decision_fakes.py', update_fakes, optional=True)
    edit(tests / 'test_pipeline_inprocess.py', update_pipeline_test, optional=True)
    edit(tests / 'test_advisor_determinism.py', update_advisor_tests, optional=True)
    edit(tests / 'test_decision_engine.py', update_decision_tests, optional=True)
    edit(tests / 'test_single_run_logging.py', update_old_logging_tests, optional=True)

    for path in (legacy, target / 'mistral_controller.py', decisions / 'laya_adapter.py',
                 decisions / 'calibrate.py', decisions / 'seed_examples.csv'):
        if path.is_file():
            originals[path] = path.read_bytes()
            changes[path] = None

    if not changes:
        print('Project K cleanup is already installed.')
        return
    print(f'Checked {len(changes)} file changes.')
    if check:
        print('Check only. No files changed.')
        return

    backup = root / 'project_k_cleanup_backups' / datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    for path, data in originals.items():
        if data is not None:
            saved = backup / path.relative_to(root.parent)
            saved.parent.mkdir(parents=True, exist_ok=True)
            saved.write_bytes(data)
    written = []
    try:
        for path, data in changes.items():
            if data is None:
                path.unlink()
            else:
                atomic_write(path, data)
            written.append(path)
    except BaseException:
        for path in reversed(written):
            if originals[path] is None:
                path.unlink(missing_ok=True)
            else:
                atomic_write(path, originals[path])
        raise
    print(f'Project K cleanup installed. Backup: {backup}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Install Project K with Mistral as the only advisor model.')
    parser.add_argument('--check', action='store_true')
    try:
        install(check=parser.parse_args().check)
    except Exception as exc:
        print(f'Update stopped: {exc}', file=sys.stderr)
        raise SystemExit(1)