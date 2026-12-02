"""Laya System 1 Controller for Step 2 (Target Advisor):

- Stage 2 (Out-of-YAML Discovery):
  1. Laya Gate 1 (`noul`): Decides whether an out-of-YAML technology warrants its own
     migration target.
  2. Calls `lookup_technology_releases` + `verify_recipe`.
  3. Laya Gate 2 (`choice` + `score` + `noul`): Picks the best recipe, rates recipe
     quality, and gates the candidate.
- Stage 3 (Final Group Ranking & Confidence):
  Uses Laya (`choice` + `score`) along with runtime/server context (e.g., Open Liberty)
  and `compat.py` rules to deterministically pick the single `RECOMMENDED` target and
  `CONFIDENCE` level for every technology group.
  """
from __future__ import annotations
from meaf_agents.common.key_steps import traced as _key_trace, detail as _key_detail
from dataclasses import dataclass, field
from meaf_agents.common.config import env_int
from meaf_agents.common.knowledge import Knowledge
from meaf_agents.common.versions import fmt, parse_version
from meaf_agents.decisions.engine import DecisionEngine, Question
from meaf_agents.decisions.questions import ADVISOR_QUESTIONS, KEEP_CANDIDATE, RECIPE_QUALITY, component_card, target_group_card
from meaf_agents.target_advisor.agent_tools import lookup_technology_releases, verify_recipe
from meaf_agents.target_advisor.catalog import CatalogEntry, entry_claims, language_versions_for
from meaf_agents.target_advisor.compat import has_errors, validate_selection
from meaf_agents.target_advisor.models import Confidence, MigrationTarget, slugify
from meaf_agents.target_advisor.releases import Release, ReleaseCatalog, ReleaseInfo
from meaf_agents.version_detection.models import CurrentWorkspaceProfile, StackComponent
STRUCTURAL = ('language', 'runtime', 'framework', 'platform', 'build_tool')
GATED = ('persistence', 'testing', 'logging', 'library')
NEVER = ('noise', 'build_plugin', 'container', 'ci', 'database', 'server', 'spec')
CATEGORY = {'language': 'Language runtime', 'runtime': 'Language runtime', 'framework': 'Framework', 'platform': 'Platform', 'persistence': 'Persistence', 'testing': 'Testing', 'logging': 'Logging', 'build_tool': 'Build tool', 'library': 'Library'}
ROLE_RANK = {r: i for i, r in enumerate(STRUCTURAL + GATED)}
MAX_RECOMMENDED = 4
DEFAULT_PATH = 'long_term_support'

@dataclass
class Unit:
    name: str
    role: str
    version: str | None
    ecosystem: str | None
    package: str | None
    product: str | None
    scope: str | None
    source: str | None
    members: int = 1

@dataclass
class OutOfYamlResult:
    targets: list[MigrationTarget] = field(default_factory=list)
    detected: list[str] = field(default_factory=list)
    paths: dict[str, str] = field(default_factory=dict)
    trace: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

def _vkey(version: str | None) -> tuple[int, ...]:
    return parse_version(version) or (10 ** 9,)

def _legacy_stack(p: CurrentWorkspaceProfile, knowledge: Knowledge) -> list[StackComponent]:
    out: list[StackComponent] = []
    for lang in p.language:
        versions = language_versions_for(p, lang)
        out.append(StackComponent(key=f'language:{lang.lower()}', name=lang, role='language', version=fmt(min(versions)) if versions else None))
    for t in p.technologies:
        known = knowledge.component(t.name, t.name)
        role = (known.role if known and known.role else None) or (t.type if t.type in CATEGORY else 'framework')
        v = parse_version(t.version)
        out.append(StackComponent(key=f'tech:{t.name.lower()}', name=t.name, role=role, version=fmt(v), raw_version=t.version))
    for d in p.dependencies:
        eco = d.ecosystem or ('maven' if d.name.count(':') == 1 else None)
        if eco:
            v = parse_version(d.version)
            out.append(StackComponent(key=f'{eco}:{d.name.lower()}', name=d.name, role='library', ecosystem=eco, package=d.name, version=fmt(v), scope=d.scope))
    return out

@_key_trace('units')
def build_units(p: CurrentWorkspaceProfile, catalog: list[CatalogEntry], knowledge: Knowledge) -> tuple[list[Unit], list[str]]:
    components = list(p.stack) or _legacy_stack(p, knowledge)
    trace: list[str] = []
    named: dict[str, list[StackComponent]] = {}
    loose: list[StackComponent] = []
    covered: dict[str, int] = {}
    claimed = 0
    for c in sorted(components, key=lambda c: c.key):
        if c.role in NEVER:
            continue
        known = knowledge.component(c.package, c.name, c.ecosystem) if c.ecosystem else knowledge.component(c.name, c.name)
        display = known.name if known and known.name else None
        names = [n for n in (display, c.name, c.package) if n]
        if any((entry_claims(e, names, c.name if c.role == 'language' else None) for e in catalog)):
            claimed += 1
            continue
        fam = knowledge.family_of(c.package, c.name)
        if fam and display != fam.covered_by:
            covered[fam.covered_by] = covered.get(fam.covered_by, 0) + 1
            continue
        if display or not c.ecosystem:
            named.setdefault(display or c.name, []).append(c)
        else:
            loose.append(c)
    units: list[Unit] = []
    for name in sorted(named):
        items = named[name]
        versions = sorted({c.version for c in items if c.version and (not c.managed)}, key=_vkey) or sorted({c.version for c in items if c.version}, key=_vkey)
        first = sorted(items, key=lambda c: (len(c.package or c.name), c.key))[0]
        known = knowledge.component(first.package, first.name, first.ecosystem) if first.ecosystem else knowledge.component(first.name, first.name)
        role = min((c.role for c in items), key=lambda r: ROLE_RANK.get(r, 99))
        units.append(Unit(name=name, role=role, version=versions[0] if versions else None, ecosystem=first.ecosystem, package=first.package, product=(known.product if known else None) or knowledge.product_for(name), scope=first.scope, source=first.source, members=len(items)))
    buckets: dict[tuple, list[StackComponent]] = {}
    for c in loose:
        key = (c.ecosystem, c.family, c.version) if c.family and c.version else (c.ecosystem, c.key, c.version)
        buckets.setdefault(key, []).append(c)
    for key in sorted(buckets, key=lambda k: tuple((str(x) for x in k))):
        items = sorted(buckets[key], key=lambda c: (len(c.package or c.name), c.key))
        first = items[0]
        role = min((c.role for c in items), key=lambda r: ROLE_RANK.get(r, 99))
        units.append(Unit(name=first.package or first.name, role=role, version=first.version, ecosystem=first.ecosystem, package=first.package, product=None, scope=first.scope, source=first.source, members=len(items)))
    if claimed:
        trace.append(f'{claimed} detected item(s) are handled by the verified catalog.')
    for parent in sorted(covered):
        trace.append(f'{covered[parent]} part(s) move together with {parent} and are not offered separately.')
    units.sort(key=lambda u: (ROLE_RANK.get(u.role, 99), u.name.lower()))
    return (units, trace)

def confidence_for(*, current_known: bool, proven_newer: bool, priority: str | None=None) -> Confidence:
    if not current_known:
        return 'low'
    if not proven_newer or priority == 'low':
        return 'medium'
    return 'high'

def discover_out_of_yaml(p: CurrentWorkspaceProfile, catalog: list[CatalogEntry], knowledge: Knowledge, releases: ReleaseCatalog, engine: DecisionEngine) -> OutOfYamlResult:
    """Laya Gate 1, release and recipe lookup, then Laya Gate 2."""
    result = OutOfYamlResult()
    units, result.trace = build_units(p, catalog, knowledge)
    if not releases.online:
        _key_detail("RELEASE_LOOKUPS_DISABLED", {"reason": "MEAF_RELEASE_LOOKUP is false."})
        result.trace.append('Public release look-ups are switched off (MEAF_RELEASE_LOOKUP=false): only catalog targets are offered.')
        return result
    budget = env_int('MEAF_MAX_REGISTRY_LOOKUPS', 40)
    found: list[tuple[Unit, ReleaseInfo, list[Release]]] = []
    skipped = 0
    for unit in units:
        if unit.role in GATED + ('build_tool',) and (not unit.version):
            _key_detail("TARGET_SKIPPED", {"technology": unit.name, "reason": 'Current version is unknown.'})
            continue
        if budget <= 0:
            _key_detail("TARGET_SKIPPED", {"technology": unit.name, "reason": 'Registry lookup budget reached.'})
            skipped += 1
            continue
        budget -= 1
        info, options = lookup_technology_releases(unit.package or unit.name, unit.ecosystem, unit.version, releases=releases, knowledge=knowledge)
        if not info and unit.product:
            info = releases.product(unit.product)
            if info:
                _, options = lookup_technology_releases(unit.name, unit.ecosystem, unit.version, releases=releases, knowledge=knowledge)
        if info and options:
            found.append((unit, info, options))
    if skipped:
        result.trace.append(f'{skipped} lower-priority package(s) were not checked (look-up budget MEAF_MAX_REGISTRY_LOOKUPS).')
    if releases.degraded:
        result.notes.append('Some public release data could not be reached (' + ', '.join(sorted(set(releases.errors))) + '); a few technologies may be missing from the list.')
    language = p.language[0] if p.language else None
    cards = [(component_card(name=u.package or u.name, ecosystem=u.ecosystem, scope=u.scope, language=language, current=u.version, latest=opts[-1].latest, role=u.role, runtimes=p.runtimes), ADVISOR_QUESTIONS) for u, _, opts in found]
    verdicts = engine.decide_many(cards) if cards else []
    limit = env_int('MEAF_MAX_DYNAMIC_TECHNOLOGIES', 8)
    held_back: list[str] = []
    offered = 0
    for (unit, info, options), verdict in zip(found, verdicts):
        if unit.role in GATED and verdict['needs_target'].value != 'yes':
            _key_detail("TARGET_SKIPPED", {"technology": unit.name, "reason": 'Model/default decision did not request a separate target.'})
            held_back.append(f'{unit.name} {unit.version} -> {options[-1].latest}')
            continue
        if offered >= limit:
            _key_detail("TARGET_SKIPPED", {"technology": unit.name, "reason": 'Dynamic target group limit reached.'})
            held_back.append(f"{unit.name} {unit.version or '?'} -> {options[-1].latest}")
            continue
        recipe_hint: str | None = None
        repo_hint: str | None = None
        if (language or '').lower() == 'java' or unit.ecosystem in ('maven', 'gradle-plugin'):
            hits = verify_recipe(unit.name)
            if len(hits) == 1:
                recipe_hint = hits[0]['recipe_id']
                repo_hint = hits[0]['repo']
            elif len(hits) > 1:
                pick_q = Question(id='pick_recipe', type='choice', default=hits[0]['recipe_id'], instructions=f'Which OpenRewrite recipe best matches upgrading {unit.name}?', criteria=tuple(((h['recipe_id'], h['repo']) for h in hits[:15])))
                rcard = f'technology: {unit.name}\ncurrent: {unit.version}\ntarget: {options[-1].line}'
                rdec = engine.decide(rcard, [pick_q, RECIPE_QUALITY, KEEP_CANDIDATE])
                if rdec['keep_candidate'].value == 'no':
                    _key_detail("TARGET_SKIPPED", {"technology": unit.name, "reason": 'Recipe review rejected this candidate.'})
                    held_back.append(f'{unit.name} {unit.version} -> {options[-1].latest}')
                    continue
                recipe_hint = rdec['pick_recipe'].value
                repo_hint = next((h['repo'] for h in hits if h['recipe_id'] == recipe_hint), 'rewrite-migrate-java')
        offered += 1
        current = parse_version(unit.version)
        group = unit.name.strip().lower()
        result.paths[group] = verdict['upgrade_path'].value if verdict['upgrade_path'].source != 'default' else DEFAULT_PATH
        from_label = f'{unit.name} {unit.version}' if unit.version else None
        if from_label:
            result.detected.append(from_label)
        for rel in options:
            label = f'{unit.name} {rel.line}' + (' (LTS)' if rel.lts else '')
            where = f' in {unit.source}' if unit.source else ''
            rationale = f'{from_label} detected{where}; {label} is a newer supported release.' if current else f'{unit.name} detected{where}, but its version is not stated - this may already be up to date.'
            result.targets.append(MigrationTarget(id=f'reg-{slugify(unit.name)}-{slugify(rel.line)}', category=CATEGORY.get(unit.role, 'Library'), technology=unit.name, label=label, from_version=unit.version, from_label=from_label, to_version=rel.line, lts=rel.lts, description=f'Newest release in this line: {rel.latest} (source: {info.source}).', rationale=rationale, origin='registry', confidence=confidence_for(current_known=bool(current), proven_newer=bool(current), priority=verdict['priority'].value if verdict['priority'].source != 'default' else None), recipe_hint=recipe_hint, repo_hint=repo_hint, search_hints=[f'{unit.name} {rel.line}', f'Upgrade {unit.name}']))
        result.trace.append(f"{unit.name}: {len(options)} newer release line(s) from {info.source} (own target decided by {verdict['needs_target'].source})." if unit.role in GATED else f'{unit.name}: {len(options)} newer release line(s) from {info.source}.')
    if held_back:
        shown = ', '.join(held_back[:6]) + (f' and {len(held_back) - 6} more' if len(held_back) > 6 else '')
        result.notes.append(f'Newer major versions exist for: {shown}. They were not turned into targets (ordinary library updates); add one as a custom target if you need it.')
    return result

def _is_lts(t: MigrationTarget) -> bool:
    return t.lts or 'lts' in t.label.lower()

def preference(group: list[MigrationTarget], path: str) -> list[MigrationTarget]:
    newest_first = sorted(group, key=lambda t: parse_version(t.to_version) or (0,), reverse=True)
    if path == 'next_step':
        return sorted(group, key=lambda t: parse_version(t.to_version) or (0,))
    if path == 'newest_stable':
        return newest_first
    return [t for t in newest_first if _is_lts(t)] + [t for t in newest_first if not _is_lts(t)]

@_key_trace('recommend')
def recommend(targets: list[MigrationTarget], paths: dict[str, str] | None=None, *, profile: CurrentWorkspaceProfile | None=None, engine: DecisionEngine | None=None) -> list[str]:
    """Pick at most one recommendation per technology group (max 4 total)."""
    paths = paths or {}
    groups: dict[str, list[MigrationTarget]] = {}
    for t in targets:
        groups.setdefault(t.group, []).append(t)
    flagged = {g: [t for t in ts if t.recommended and t.origin == 'catalog'] for g, ts in groups.items()}
    for t in targets:
        t.recommended = False
    chosen: list[MigrationTarget] = []
    for group, options in groups.items():
        if len(chosen) >= MAX_RECOMMENDED:
            break
        ids = {t.id for t in options}
        if any((ids & set(c.includes) for c in chosen)):
            continue
        laya_pick: MigrationTarget | None = None
        if engine is not None and len(options) > 1 and engine._laya().available():
            default_id = flagged[group][0].id if flagged[group] else preference(options, paths.get(group, DEFAULT_PATH))[0].id
            q = Question(id='recommend_target', type='choice', default=default_id, instructions='Which migration target is the safest recommended upgrade for this project and runtime?', criteria=tuple(((t.id, f"{t.label} (requires {', '.join((f'{r.technology} {r.min_version}+' for r in t.requires)) or 'none'})") for t in options[:15])))
            card = target_group_card(technology=options[0].technology, current_version=options[0].from_version, language=profile.language[0] if profile and profile.language else None, runtimes=profile.runtimes if profile else [], candidates=[(t.id, t.label, ', '.join((f'{r.technology}>={r.min_version}' for r in t.requires))) for t in options])
            dec = engine.decide(card, [q]).get('recommend_target')
            if dec and dec.source == 'laya':
                laya_pick = next((t for t in options if t.id == dec.value), None)
        if laya_pick is not None:
            ordered = [laya_pick] + [t for t in preference(options, paths.get(group, DEFAULT_PATH)) if t is not laya_pick]
        elif flagged[group]:
            ordered = flagged[group] + [t for t in preference(options, DEFAULT_PATH) if t not in flagged[group]]
        elif any((t.confidence == 'high' for t in options)):
            ordered = [t for t in preference(options, paths.get(group, DEFAULT_PATH)) if t.confidence == 'high']
        else:
            continue
        for candidate in ordered:
            if not has_errors(validate_selection(chosen + [candidate], targets)):
                chosen.append(candidate)
                break
    for t in chosen:
        t.recommended = True
    return [t.id for t in chosen]
