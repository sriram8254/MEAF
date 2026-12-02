"""Pydantic schemas shared by the MEAF Guided Pipeline API."""
from typing import Literal, Optional
from pydantic import BaseModel, Field


class Assessment(BaseModel):
    """Raw answers captured by the guided interview (Diagram 1 in the mermaid flow)."""

    # Q1
    produces_running_system: bool = Field(
        ..., description="Will this produce a running system? False = analysis only."
    )
    # Q2 - only asked when Q1 is True
    mixed_approaches: Optional[bool] = Field(
        None, description="Are different modules using different modernization approaches?"
    )
    # Q3 - only asked when Q2 is False
    existing_system: Optional[bool] = Field(
        None, description="Is there an existing codebase/system?"
    )
    # Q4 - only asked when Q3 is True
    code_strategy: Optional[Literal["reuse", "rebuild"]] = Field(
        None, description="Reuse/convert existing code, or study and rebuild from behavior?"
    )
    # Q5 - only asked when Q4 == 'reuse'
    primary_change: Optional[Literal["application", "platform"]] = Field(
        None, description="What is changing most: application runtime/framework, or platform/infra?"
    )
    # DATAQ - always asked (Step 06 of 06 in the guided interview UI)
    data_changes: bool = Field(..., description="Is data moving or changing?")
    # AIQ - not asked in the current 6-step guided interview UI; kept for API
    # completeness and defaults to False. Pass true explicitly to exercise the
    # AI-Assisted overlay via the API directly.
    ai_assisted: bool = Field(
        False, description="Will AI generate or accelerate specs, code, tests, or mappings?"
    )


class ArtifactRef(BaseModel):
    id: int
    name: str
    purpose: str
    reason: Optional[str] = None


class EvidenceRef(BaseModel):
    id: str
    name: str
    kpi: str
    starred: bool = False
    active: bool = True
    note: Optional[str] = None


class GateRef(BaseModel):
    id: int
    name: str
    exit_criteria: list[str]
    is_hardest: bool = False


class PillarDepth(BaseModel):
    pillar: str
    label: str
    depth: str
    note: Optional[str] = None


class ClassificationResult(BaseModel):
    track_number: int
    track: str
    track_description: str
    risk_center: str
    rationale: list[str]
    data_assurance: Literal["ON", "OFF"]
    ai_overlay: Literal["ON", "OFF"]


class PipelineBlueprint(BaseModel):
    classification: ClassificationResult
    pillars: list[PillarDepth]
    required_artifacts: list[ArtifactRef]
    na_artifacts: list[ArtifactRef]
    transformation_evidence: list[EvidenceRef]
    validation_evidence: list[EvidenceRef]
    gates: list[GateRef]
    lead_review: str
    reviewers: list[str]
    hardest_gate: str
    star_b_evidence: str
    star_c_evidence: str
    tools: dict[str, list[str]]
    weighting: dict[str, str]
    ai_dials: Optional[list[str]] = None
