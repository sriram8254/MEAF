"""Target Advisor (Step 2 of the pipeline):
Stage 1: Verified catalog (`targets_catalog.yaml`) + umbrella sub-spec suppression (`stack_knowledge.yaml`)
Stage 2: Out-of-YAML discovery with Laya (`noul` gate) + `lookup_technology_releases` + `verify_recipe`
Stage 3: Laya (`choice` + `score`) + deterministic compatibility rules (`compat.py`) for `RECOMMENDED` and `CONFIDENCE`
No SHA-256 disk caching.
"""
from __future__ import annotations
from meaf_agents.common.key_steps import traced as _key_trace, detail as _key_detail
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from concurrent.futures import TimeoutError as FutureTimeout
from meaf_agents.common.config import env_int
from meaf_agents.common.knowledge import load_knowledge
from meaf_agents.common.versions import parse_version
from meaf_agents.decisions.engine import DecisionEngine, get_engine
from meaf_agents.target_advisor.catalog import CATEGORY_ORDER, load_catalog, match_catalog
from meaf_agents.target_advisor.laya_decider import discover_out_of_yaml, recommend
from meaf_agents.target_advisor.models import MigrationTarget, TargetSuggestions
from meaf_agents.target_advisor.releases import ReleaseCatalog
from meaf_agents.version_detection.models import CurrentWorkspaceProfile
NO_TARGETS = 'No known upgrade path was detected automatically - you can still enter a custom target.'

def _apply_support(p: CurrentWorkspaceProfile) -> tuple[bool, str | None]:
    build = (p.build_system or '').lower()
    files = ' '.join(p.important_files + p.configuration_files).lower()
    if 'maven' in build or 'pom.xml' in files:
        return (True, None)
    if not build:
        return (True, 'The build system was not detected. Applying recipes currently requires Maven (pom.xml).')
    return (False, f'Detected build system: {p.build_system}. Recipes can be found for this project, but the Apply step currently runs Maven only.')

def _order(targets: list[MigrationTarget]) -> list[MigrationTarget]:
    rank = {c: i for i, c in enumerate(CATEGORY_ORDER)}
    catalog = [t for t in targets if t.origin == 'catalog']
    others = sorted((t for t in targets if t.origin != 'catalog'), key=lambda t: (rank.get(t.category, len(rank)), t.technology.lower(), parse_version(t.to_version) or (0,)))
    merged = catalog + others
    return [t for _, t in sorted(enumerate(merged), key=lambda it: (rank.get(it[1].category, len(rank)), it[0]))]

def _discover(p: CurrentWorkspaceProfile, engine: DecisionEngine, releases: ReleaseCatalog) -> TargetSuggestions:
    knowledge = load_knowledge()
    catalog = load_catalog()
    candidates, facts = match_catalog(p, catalog)
    ok, warning = _apply_support(p)
    dyn = discover_out_of_yaml(p, catalog, knowledge, releases, engine)
    targets = _order(candidates + dyn.targets)
    recommend(targets, dyn.paths, profile=p, engine=engine)
    notes = list(dyn.notes)
    if engine.degraded:
        notes.append('A model could not be reached for some judgement calls; safe defaults were used for those.')
    if not targets:
        notes.append(NO_TARGETS)
    trace = [f'{len(candidates)} target(s) from the verified catalog.', *dyn.trace]
    if engine.counts:
        trace.append('Judgement calls answered by: ' + ', '.join((f'{k} x{v}' for k, v in sorted(engine.counts.items()))) + '.')
    return TargetSuggestions(targets=targets, detected=list(dict.fromkeys(facts + dyn.detected)), notes='\n'.join(notes), used_llm=engine.counts.get('mistral', 0) > 0, trace=trace, apply_supported=ok, apply_warning=warning, fingerprint=None)

@_key_trace('fallback')
def _catalog_only(p: CurrentWorkspaceProfile, reason: str) -> TargetSuggestions:
    candidates, facts = match_catalog(p)
    targets = _order(candidates)
    recommend(targets, profile=p)
    ok, warning = _apply_support(p)
    notes = [reason] + ([] if targets else [NO_TARGETS])
    return TargetSuggestions(targets=targets, detected=facts, notes='\n'.join(notes), trace=[f'{len(candidates)} target(s) from the verified catalog.'], apply_supported=ok, apply_warning=warning)

@_key_trace('advisor')
def discover_targets(profile: dict | CurrentWorkspaceProfile, *, use_llm: bool=True, timeout: float | None=None, engine: DecisionEngine | None=None, releases: ReleaseCatalog | None=None) -> TargetSuggestions:
    p = profile if isinstance(profile, CurrentWorkspaceProfile) else CurrentWorkspaceProfile(**profile)
    engine = engine or get_engine('advisor', use_llm=use_llm)
    releases = releases or ReleaseCatalog()
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        future = pool.submit(copy_context().run, _discover, p, engine, releases)
        return future.result(timeout=timeout or env_int('MEAF_ADVISOR_TIMEOUT', 120))
    except FutureTimeout:
        return _catalog_only(p, 'Looking up newer releases took too long; showing verified catalog targets only.')
    except Exception as exc:
        return _catalog_only(p, f'Extended target discovery was unavailable ({type(exc).__name__}: {exc}); showing verified catalog targets only.')
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
