from __future__ import annotations
from typing import Any
from pydantic import BaseModel, Field, field_validator, model_validator

def _drop_nulls(v):
    if isinstance(v, list):
        return [x for x in v if x is not None]
    return v

class Evidence(BaseModel):
    file: str
    line: int | None = None
    detail: str
    quote: str | None = None

class CurrentFact(BaseModel):
    category: str
    name: str
    value: str | None = None
    confidence: str = 'high'
    evidence: list[Evidence] = Field(default_factory=list)

class LanguageVersion(BaseModel):
    """Pairs each programming language with its own version so XML/HTML/JSP versions never mix into Java."""
    language: str = Field(description='Programming language name (e.g. Java, Python, TypeScript, C#, Go, Elixir).')
    version: str | None = Field(default=None, description="Explicitly declared version of this language (e.g. '1.8', '17', '3.11'), or null if not stated.")

class Technology(BaseModel):
    name: str
    version: str | None = Field(default=None, description='Explicit version written in the project files, or null if not stated. Never guess or use XML schema versions.')
    type: str = 'technology'
    confidence: str = 'high'
    evidence: list[Evidence] = Field(default_factory=list)

class Dependency(BaseModel):
    name: str
    version: str | None = None
    scope: str | None = None
    module: str | None = None
    ecosystem: str | None = None
    evidence: list[Evidence] = Field(default_factory=list)

class ModuleInfo(BaseModel):
    name: str
    path: str
    type: str | None = None
    packaging: str | None = None
    technologies: list[str] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)

    @field_validator('*', mode='before')
    @classmethod
    def _no_null_items(cls, v):
        return _drop_nulls(v)

class StackComponent(BaseModel):
    key: str
    name: str
    role: str = 'library'
    ecosystem: str | None = None
    package: str | None = None
    version: str | None = None
    raw_version: str | None = None
    scope: str | None = None
    family: str | None = None
    managed: bool = False
    source: str | None = None
    line: int | None = None
    origin: str = 'agent'
    role_source: str = 'rule'

class CurrentWorkspaceProfile(BaseModel):
    """Compact machine-readable representation of the CURRENT workspace."""
    project_name: str | None = None
    project_type: str | None = None
    build_system: str | None = None
    build_version: str | None = Field(default=None, description='Exact version of the build tool ONLY if explicitly declared (e.g. wrapper file). Must be null if not stated. Never use XML <modelVersion>4.0.0</modelVersion>.')
    language: list[str] = Field(default_factory=list)
    language_versions: list[str] = Field(default_factory=list)
    language_details: list[LanguageVersion] = Field(default_factory=list)
    technologies: list[Technology] = Field(default_factory=list)
    dependencies: list[Dependency] = Field(default_factory=list)
    modules: list[ModuleInfo] = Field(default_factory=list)
    packaging: list[str] = Field(default_factory=list)
    runtimes: list[str] = Field(default_factory=list)
    databases: list[str] = Field(default_factory=list)
    testing_frameworks: list[str] = Field(default_factory=list)
    deployment_platforms: list[str] = Field(default_factory=list)
    configuration_files: list[str] = Field(default_factory=list)
    important_files: list[str] = Field(default_factory=list)
    current_facts: list[CurrentFact] = Field(default_factory=list)
    stack: list[StackComponent] = Field(default_factory=list)
    fingerprint: str | None = None
    detector_version: str | None = None
    unknowns: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)

    @field_validator('*', mode='before')
    @classmethod
    def _no_null_items(cls, v):
        return _drop_nulls(v)

    @model_validator(mode='after')
    def _sync_language_details(self) -> 'CurrentWorkspaceProfile':
        if self.language_details and (not self.language):
            self.language = [ld.language for ld in self.language_details if ld.language]
        if self.language_details and (not self.language_versions):
            self.language_versions = [f'{ld.language} {ld.version}' for ld in self.language_details if ld.language and ld.version]
        return self

class ToolEvent(BaseModel):
    timestamp: str
    tool: str
    arguments: dict[str, Any]
    output: str
    duration_ms: int | None = None
    error: str | None = None

class AgentEvent(BaseModel):
    timestamp: str
    role: str
    content: str | None = None
    tool_calls: list[dict] = Field(default_factory=list)

class AgentResponse(BaseModel):
    profile: CurrentWorkspaceProfile
    detailed_report: str
    session_id: str
    log_path: str
    tool_call_count: int
    available_tools: list[str] = Field(default_factory=list)
    called_tools: list[str] = Field(default_factory=list)
