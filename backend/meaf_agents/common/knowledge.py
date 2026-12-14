"""Loads stack_knowledge.yaml: umbrella-family and product mappings."""
from __future__ import annotations
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any
import yaml
DEFAULT_KNOWLEDGE = Path(__file__).with_name('stack_knowledge.yaml')

def _hit(patterns: tuple[str, ...], *candidates: str | None) -> bool:
    values = [c.lower() for c in candidates if c]
    for p in patterns:
        if p.endswith('*'):
            if any((v.startswith(p[:-1]) for v in values)):
                return True
        elif p in values:
            return True
    return False

@dataclass(frozen=True)
class KnownComponent:
    match: tuple[str, ...]
    name: str | None = None
    role: str | None = None
    product: str | None = None
    eco: tuple[str, ...] = ()

@dataclass(frozen=True)
class Family:
    family: str
    covered_by: str
    match: tuple[str, ...]

@dataclass(frozen=True)
class Knowledge:
    products: dict[str, str]
    families: tuple[Family, ...]
    components: tuple[KnownComponent, ...]

    def component(self, package: str | None, name: str | None, ecosystem: str | None=None) -> KnownComponent | None:
        hits = [c for c in self.components if (not c.eco or (ecosystem or '').lower() in c.eco) and _hit(c.match, package, name)]
        exact = [c for c in hits if _hit(tuple((p for p in c.match if not p.endswith('*'))), package, name)]
        return (exact or hits or [None])[0]

    def family_of(self, package: str | None, name: str | None) -> Family | None:
        return next((f for f in self.families if _hit(f.match, package, name)), None)

    def family(self, family: str | None) -> Family | None:
        return next((f for f in self.families if f.family == family), None)

    def product_for(self, name: str) -> str | None:
        return {k.lower(): v for k, v in self.products.items()}.get(name.lower())

@lru_cache(maxsize=4)
def _load(path: str) -> Knowledge:
    file = Path(path)
    raw: dict[str, Any] = yaml.safe_load(file.read_text(encoding='utf-8')) or {}
    low = lambda items: tuple((str(i).lower() for i in items or []))
    return Knowledge(products={str(k): str(v) for k, v in (raw.get('products') or {}).items()}, families=tuple((Family(str(f['family']), str(f['covered_by']), low(f.get('match'))) for f in raw.get('families') or [])), components=tuple((KnownComponent(low(c.get('match')), c.get('name'), c.get('role'), c.get('product'), low(c.get('eco'))) for c in raw.get('components') or [])))

def load_knowledge(path: str | Path | None=None) -> Knowledge:
    return _load(str(path or os.getenv('MEAF_STACK_KNOWLEDGE') or DEFAULT_KNOWLEDGE))
