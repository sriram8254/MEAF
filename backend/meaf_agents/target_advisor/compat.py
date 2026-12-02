"""Deterministic compatibility validation across selected migration targets."""
from __future__ import annotations
from meaf_agents.target_advisor.catalog import fmt, less_than, parse_version
from meaf_agents.target_advisor.models import Issue, MigrationTarget

def _current_versions(universe: list[MigrationTarget]) -> dict[str, tuple[int, ...]]:
    cur: dict[str, tuple[int, ...]] = {}
    for t in universe:
        v = parse_version(t.from_version)
        if v and (t.group not in cur or less_than(v, cur[t.group])):
            cur[t.group] = v
    return cur

def validate_selection(selected: list[MigrationTarget], universe: list[MigrationTarget]) -> list[Issue]:
    issues: list[Issue] = []
    if not selected:
        return [Issue(level='error', message='Select at least one migration target.')]
    by_group: dict[str, list[MigrationTarget]] = {}
    for t in selected:
        by_group.setdefault(t.group, []).append(t)
    for group in by_group.values():
        if len(group) > 1:
            names = ' and '.join((t.label for t in group))
            issues.append(Issue(level='error', target_ids=[t.id for t in group], message=f'{names} are alternatives for {group[0].technology}. Choose only one.'))
    current = _current_versions(universe)
    chosen = {g: parse_version(ts[0].to_version) for g, ts in by_group.items()}
    for t in selected:
        for req in t.requires:
            need = parse_version(req.min_version)
            g = req.technology.strip().lower()
            have = chosen.get(g) or current.get(g)
            if need is None:
                continue
            if have is None:
                issues.append(Issue(level='warning', target_ids=[t.id], message=f'{t.label} needs {req.technology} {req.min_version}+, but the current {req.technology} version is unknown.'))
            elif less_than(have, need):
                where = 'after your selection' if g in chosen else 'currently'
                issues.append(Issue(level='error', target_ids=[t.id], message=f'{t.label} needs {req.technology} {req.min_version}+, but the project would be on {req.technology} {fmt(have)} ({where}). Also select {req.technology} {req.min_version} or newer.'))
    ids = {t.id: t for t in selected}
    for t in selected:
        for inc in t.includes:
            if inc in ids and ids[inc].group != t.group:
                issues.append(Issue(level='warning', target_ids=[t.id, inc], message=f'{t.label} already includes {ids[inc].label}; selecting both is redundant (the second run will find little to change).'))
    unverified = [t for t in selected if t.origin in ('llm', 'custom')]
    if unverified:
        issues.append(Issue(level='info', target_ids=[t.id for t in unverified], message='AI-suggested and custom targets are unverified: the recipe search may only find a partial match.'))
    registry = [t for t in selected if t.origin == 'registry']
    if registry:
        issues.append(Issue(level='info', target_ids=[t.id for t in registry], message='Targets from public release data have a verified version, but a ready-made recipe may not exist: the recipe search may only find a partial match.'))
    return issues

def has_errors(issues: list[Issue]) -> bool:
    return any((i.level == 'error' for i in issues))
