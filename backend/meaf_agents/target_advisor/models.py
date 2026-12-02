from __future__ import annotations
import re
from typing import Literal
from pydantic import BaseModel, Field
Confidence = Literal['high', 'medium', 'low']
Origin = Literal['catalog', 'registry', 'llm', 'custom']

def slugify(text: str) -> str:
    return re.sub('[^a-z0-9]+', '-', text.lower()).strip('-') or 'target'

class Requirement(BaseModel):
    technology: str
    min_version: str

class Issue(BaseModel):
    level: Literal['error', 'warning', 'info']
    message: str
    target_ids: list[str] = Field(default_factory=list)

class MigrationTarget(BaseModel):
    id: str
    category: str = 'Other'
    technology: str
    label: str
    from_version: str | None = None
    from_label: str | None = None
    to_version: str | None = None
    description: str = ''
    rationale: str = ''
    confidence: Confidence = 'medium'
    origin: Origin = 'catalog'
    lts: bool = False
    recommended: bool = False
    recipe_hint: str | None = None
    repo_hint: str | None = None
    search_hints: list[str] = Field(default_factory=list)
    requires: list[Requirement] = Field(default_factory=list)
    includes: list[str] = Field(default_factory=list)

    @property
    def group(self) -> str:
        return self.technology.strip().lower()

    @classmethod
    def custom(cls, technology: str, to_version: str | None=None, from_version: str | None=None, description: str | None=None) -> 'MigrationTarget':
        technology = technology.strip()
        to_version = (to_version or '').strip() or None
        label = f'{technology} {to_version}'.strip()
        return cls(id=f'custom-{slugify(label)}', category='Custom', technology=technology, label=label, from_version=(from_version or '').strip() or None, to_version=to_version, description=(description or '').strip(), rationale='Entered manually.', confidence='medium', origin='custom')

class TargetSuggestions(BaseModel):
    targets: list[MigrationTarget] = Field(default_factory=list)
    detected: list[str] = Field(default_factory=list)
    notes: str = ''
    used_llm: bool = False
    trace: list[str] = Field(default_factory=list)
    apply_supported: bool = True
    apply_warning: str | None = None
    fingerprint: str | None = None
