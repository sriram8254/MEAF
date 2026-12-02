"""Stage 1 of Target Advisor: matches targets_catalog.yaml and suppresses umbrella sub-specs."""
from __future__ import annotations
from meaf_agents.common.key_steps import traced as _key_trace, detail as _key_detail
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any
import yaml
from pydantic import BaseModel, Field
from meaf_agents.common.versions import Version, fmt, less_than, norm_name, normalize_java, parse_version, split_labelled_version
from meaf_agents.target_advisor.models import Confidence, MigrationTarget, Requirement
from meaf_agents.version_detection.models import CurrentWorkspaceProfile
DEFAULT_CATALOG = Path(__file__).with_name('targets_catalog.yaml')
CATEGORY_ORDER = ['Language runtime', 'Framework', 'Jakarta EE', 'Platform', 'Persistence', 'Testing', 'Logging', 'Build tool', 'Library']
_norm = norm_name

class Detect(BaseModel):
    language: str | None = None
    names: list[str] = Field(default_factory=list)
    exclude: list[str] = Field(default_factory=list)
    unless: list[str] = Field(default_factory=list)

class AppliesWhen(BaseModel):
    from_lt: str | None = None

class CatalogEntry(BaseModel):
    id: str
    category: str
    technology: str
    label: str
    to_version: str | None = None
    description: str = ''
    detect: Detect
    applies_when: AppliesWhen = Field(default_factory=AppliesWhen)
    recipe_hint: str | None = None
    repo_hint: str | None = None
    keywords: list[str] = Field(default_factory=list)
    recommended: bool = False
    requires: list[Requirement] = Field(default_factory=list)
    includes: list[str] = Field(default_factory=list)

@lru_cache(maxsize=4)
def _load(path: str) -> tuple[CatalogEntry, ...]:
    raw: list[dict[str, Any]] = yaml.safe_load(Path(path).read_text(encoding='utf-8')) or []
    return tuple((CatalogEntry(**item) for item in raw))

def catalog_path(path: str | Path | None=None) -> Path:
    return Path(path or os.getenv('MEAF_TARGET_CATALOG') or DEFAULT_CATALOG)

def load_catalog(path: str | Path | None=None) -> list[CatalogEntry]:
    file = catalog_path(path)
    return list(_load(str(file))) if file.is_file() else []

def entry_claims(entry: CatalogEntry, names: list[str], language: str | None=None) -> bool:
    if entry.detect.language:
        return bool(language) and entry.detect.language.lower() == language.lower()
    return bool(_match_signals(entry, [Signal(n, _norm(n), None, 'stack') for n in names if n]))

@dataclass(frozen=True)
class Signal:
    name: str
    norm: str
    version: Version | None
    source: str

    @property
    def display(self) -> str:
        return f'{self.name} {fmt(self.version)}' if self.version else self.name
_STRING_LISTS = ('testing_frameworks', 'runtimes', 'packaging', 'databases', 'deployment_platforms')

def collect_signals(p: CurrentWorkspaceProfile) -> list[Signal]:
    out: list[Signal] = []

    def add(name: str | None, version: str | None, source: str) -> None:
        if name and name.strip():
            out.append(Signal(name.strip(), _norm(name), parse_version(version), source))
    for t in p.technologies:
        add(t.name, t.version, 'technologies')
    for d in p.dependencies:
        add(d.name, d.version, 'dependencies')
    for attr in _STRING_LISTS:
        for s in getattr(p, attr):
            add(s, s, attr)
    for f in p.current_facts:
        add(f.name, f.value, 'current_facts')
    add(p.build_system, p.build_version, 'build_system')
    return out

def language_versions_for(p: CurrentWorkspaceProfile, language: str) -> list[Version]:
    """Versions of ONE language, so XML/HTML versions cannot become Java versions."""
    lang = language.strip().lower()

    def parse(text: str | None) -> Version | None:
        v = parse_version(text)
        return normalize_java(v) if lang == 'java' else v
    if getattr(p, 'language_details', None):
        paired = [v for item in p.language_details if item.language.strip().lower() == lang and (v := parse(item.version))]
        if paired:
            return paired
    exact = [v for c in p.stack if c.role == 'language' and c.name.lower() == lang and (v := parse(c.version))]
    if exact:
        return exact
    langs = [l.strip().lower() for l in p.language]
    found: list[Version] = []
    for i, entry in enumerate(p.language_versions):
        label, version = split_labelled_version(str(entry))
        if label is not None:
            if label.lower().split()[0] != lang:
                continue
        else:
            owner = langs[i] if len(langs) == len(p.language_versions) else langs[0] if i == 0 and langs else None
            if owner != lang:
                continue
        v = parse(version)
        if v:
            found.append(v)
    return found

def _match_signals(entry: CatalogEntry, signals: list[Signal]) -> list[Signal]:
    names = [_norm(n) for n in entry.detect.names]
    excl = [_norm(n) for n in entry.detect.exclude]
    return [s for s in signals if any((n in s.norm for n in names)) and (not any((x in s.norm for x in excl)))]

def _evaluate(entry: CatalogEntry, p: CurrentWorkspaceProfile, signals: list[Signal]) -> MigrationTarget | None:
    bound = parse_version(entry.applies_when.from_lt)
    langs = [l.lower() for l in p.language]
    if entry.detect.language:
        if entry.detect.language.lower() not in langs:
            return None
        versions = language_versions_for(p, entry.detect.language)
        present, where = (True, 'language_versions')
        evidence = [f'{entry.technology} {fmt(v)}' for v in versions[:1]]
        label_for = lambda cur: f'{entry.technology} {fmt(cur)}'
    else:
        matched = _match_signals(entry, signals)
        if not matched:
            return None
        if any((any((_norm(u) in s.norm for u in entry.detect.unless)) for s in signals)) and entry.detect.unless:
            return None
        tier = [s for s in matched if s.source == 'technologies'] or matched
        versions = [s.version for s in tier if s.version]
        present, where = (True, tier[0].source)
        evidence = [s.display for s in tier[:2]]
        label_for = lambda cur: next((s.display for s in tier if s.version == cur), evidence[0] if evidence else None)
    current = min(versions, key=lambda v: v + (0,) * (8 - len(v))) if versions else None
    if bound is not None and current is not None and (not less_than(current, bound)):
        return None
    if bound is None:
        confidence: Confidence = 'medium'
        rationale = f"{entry.technology} usage detected ({', '.join(evidence) or where})."
    elif current is None:
        confidence = 'low'
        rationale = f'{entry.technology} detected, but its version could not be determined - this may already be up to date.'
    else:
        confidence = 'high'
        rationale = f'{label_for(current)} detected in {where}; {entry.label} is newer.'
    return MigrationTarget(id=entry.id, category=entry.category, technology=entry.technology, label=entry.label, from_version=fmt(current), from_label=label_for(current) if current else None, to_version=entry.to_version, description=entry.description, rationale=rationale, confidence=confidence, origin='catalog', recommended=entry.recommended, recipe_hint=entry.recipe_hint, repo_hint=entry.repo_hint, search_hints=list(entry.keywords), requires=list(entry.requires), includes=list(entry.includes)) if present else None

def _sort_key(order: dict[str, int]):

    def key(item: tuple[int, MigrationTarget]):
        idx, t = item
        return (order.get(t.category, len(order)), idx)
    return key

@_key_trace('catalog')
def match_catalog(profile: CurrentWorkspaceProfile, catalog: list[CatalogEntry] | None=None) -> tuple[list[MigrationTarget], list[str]]:
    catalog = catalog if catalog is not None else load_catalog()
    signals = collect_signals(profile)
    found = [t for e in catalog if (t := _evaluate(e, profile, signals))]
    order = {c: i for i, c in enumerate(CATEGORY_ORDER)}
    ordered = [t for _, t in sorted(enumerate(found), key=_sort_key(order))]
    facts: list[str] = []
    for t in ordered:
        if t.from_label and t.from_label not in facts:
            facts.append(t.from_label)
    return (ordered, facts)
