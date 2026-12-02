"""Typed Laya/Mistral questions and deterministic fact-card builders."""
from __future__ import annotations
from meaf_agents.decisions.engine import Question
ROLE = Question(id='role', type='choice', default='library', instructions='What part does this technology play in the project?', criteria=(('framework', 'application framework that shapes how the whole app is written'), ('platform', 'platform, standard API set or specification the app is built on'), ('testing', 'test framework, mocking or assertion tool'), ('logging', 'logging library or logging facade'), ('persistence', 'database access, ORM or migration tool'), ('build_tool', 'compiler, bundler, linter, formatter or other build-time tool'), ('library', 'ordinary helper library used in some places'), ('noise', 'not a real part of the stack: example, placeholder or internal module')))
NEEDS_TARGET = Question(id='needs_target', type='noul', default='no', instructions='Does upgrading this technology deserve its own migration target, because the new major version needs real code changes across the project?')
PRIORITY = Question(id='priority', type='score', default='medium', instructions='How important is it to upgrade this technology now?', criteria=(('low', ''), ('medium', ''), ('high', '')))
UPGRADE_PATH = Question(id='upgrade_path', type='choice', default='long_term_support', instructions='Which upgrade is the safest sensible default for this technology?', criteria=(('long_term_support', 'the newest long-term-support release; newest stable if there is no LTS'), ('newest_stable', 'the newest stable release even if it is not long-term support'), ('next_step', 'the closest newer release, as a first small step')))
RECIPE_QUALITY = Question(id='recipe_quality', type='score', default='partial', instructions='Rate how well the discovered OpenRewrite recipe matches the requested target upgrade.', criteria=(('unverified', ''), ('partial', ''), ('exact', '')))
KEEP_CANDIDATE = Question(id='keep_candidate', type='noul', default='yes', instructions='Should this verified candidate target be included in the final migration suggestions?')
ALL = (ROLE, NEEDS_TARGET, PRIORITY, UPGRADE_PATH)
DETECTION_QUESTIONS = [ROLE]
ADVISOR_QUESTIONS = [NEEDS_TARGET, PRIORITY, UPGRADE_PATH]

def component_card(*, name: str, ecosystem: str | None=None, scope: str | None=None, language: str | None=None, current: str | None=None, latest: str | None=None, role: str | None=None, runtimes: list[str] | None=None) -> str:
    lines = [f'technology: {name}', f"ecosystem: {ecosystem or 'unknown'}", f"used as: {scope or 'unknown'}", f"project language: {language or 'unknown'}"]
    if role:
        lines.append(f'role: {role}')
    if current or latest:
        lines.append(f"current version: {current or 'unknown'}")
        lines.append(f"newest stable version: {latest or 'unknown'}")
    if runtimes:
        lines.append(f"detected runtimes: {', '.join(runtimes)}")
    return '\n'.join(lines)

def target_group_card(*, technology: str, current_version: str | None, language: str | None, runtimes: list[str], candidates: list[tuple[str, str, str]]) -> str:
    cand_lines = ', '.join((f"{cid} ({label}{(': ' + req if req else '')})" for cid, label, req in candidates))
    return '\n'.join([f'technology group: {technology}', f"current version: {current_version or 'unknown'}", f"primary language: {language or 'unknown'}", f"detected runtimes: {(', '.join(runtimes) if runtimes else 'none')}", f'candidates: {cand_lines}'])
