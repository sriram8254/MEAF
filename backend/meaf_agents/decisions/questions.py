"""Typed decision questions answered by Mistral (or their documented default) and the fact-card builder."""
from __future__ import annotations

from meaf_agents.decisions.engine import Question

NEEDS_TARGET = Question(id='needs_target', type='yesno', default='no', instructions='Does upgrading this technology deserve its own migration target, because the new major version needs real code changes across the project?')
PRIORITY = Question(id='priority', type='score', default='medium', instructions='How important is it to upgrade this technology now?', criteria=(('low', ''), ('medium', ''), ('high', '')))
UPGRADE_PATH = Question(id='upgrade_path', type='choice', default='long_term_support', instructions='Which upgrade is the safest sensible default for this technology?', criteria=(('long_term_support', 'the newest long-term-support release; newest stable if there is no LTS'), ('newest_stable', 'the newest stable release even if it is not long-term support'), ('next_step', 'the closest newer release, as a first small step')))
RECIPE_QUALITY = Question(id='recipe_quality', type='score', default='partial', instructions='Rate how well the discovered OpenRewrite recipe matches the requested target upgrade.', criteria=(('unverified', ''), ('partial', ''), ('exact', '')))
KEEP_CANDIDATE = Question(id='keep_candidate', type='yesno', default='yes', instructions='Should this verified candidate target be included in the final migration suggestions?')
ADVISOR_QUESTIONS = [NEEDS_TARGET, PRIORITY, UPGRADE_PATH]


def component_card(*, name: str, ecosystem: str | None = None, scope: str | None = None, language: str | None = None, current: str | None = None, latest: str | None = None, role: str | None = None, runtimes: list[str] | None = None) -> str:
    lines = [f'technology: {name}', f"ecosystem: {ecosystem or 'unknown'}", f"used as: {scope or 'unknown'}", f"project language: {language or 'unknown'}"]
    if role:
        lines.append(f'role: {role}')
    if current or latest:
        lines.append(f"current version: {current or 'unknown'}")
        lines.append(f"newest stable version: {latest or 'unknown'}")
    if runtimes:
        lines.append(f"detected runtimes: {', '.join(runtimes)}")
    return '\n'.join(lines)
