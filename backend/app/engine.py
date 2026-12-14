"""Deterministic Rules Engine.

Implements Diagram 1 (End-to-End User Journey) from
'Mermaid + Markdown file only.md' exactly:

    Q1 producesRunningSystem
      No  -> Track 4 Reverse Engineering
      Yes -> Q2
    Q2 mixedApproaches
      Yes -> Track 6 Hybrid Modernization
      No  -> Q3
    Q3 existingSystem
      No  -> Track 5 Forward Engineering
      Yes -> Q4
    Q4 codeStrategy
      rebuild -> Track 3 Legacy Modernization
      reuse   -> Q5
    Q5 primaryChange
      platform    -> Track 2 Platform Migration
      application -> Track 1 Application Migration

    (always) DATAQ dataChanges -> Data Assurance ON/OFF
    (always) AIQ  aiAssisted   -> AI Overlay ON/OFF

AI can assist with wording. Rules decide the track. Tools verify. Humans approve.
"""
from .models import (
    Assessment,
    ArtifactRef,
    ClassificationResult,
    EvidenceRef,
    GateRef,
    PillarDepth,
    PipelineBlueprint,
)
from .rules import (
    AI_DIALS,
    ARTIFACTS,
    ALL_ARTIFACT_IDS,
    B_EVIDENCE,
    C_EVIDENCE,
    GATES,
    PILLAR_LABELS,
    TRACK_PROFILES,
)


class InvalidAssessment(ValueError):
    """Raised when the answers do not carry enough information to classify."""


def select_track(a: Assessment) -> str:
    if not a.produces_running_system:
        return "Reverse Engineering"

    if a.mixed_approaches is None:
        raise InvalidAssessment("mixed_approaches is required once produces_running_system is Yes.")
    if a.mixed_approaches:
        return "Hybrid Modernization"

    if a.existing_system is None:
        raise InvalidAssessment("existing_system is required once mixed_approaches is No.")
    if not a.existing_system:
        return "Forward Engineering"

    if a.code_strategy is None:
        raise InvalidAssessment("code_strategy is required once existing_system is Yes.")
    if a.code_strategy == "rebuild":
        return "Legacy Modernization"

    if a.primary_change is None:
        raise InvalidAssessment("primary_change is required once code_strategy is 'reuse'.")
    return "Platform Migration" if a.primary_change == "platform" else "Application Migration"


def _rationale(a: Assessment, track: str, profile: dict) -> list[str]:
    """Short narrative checklist shown under 'Why this was selected', matching
    the tone of MEAF_FIGMA_Screens.svg's result screen (e.g. "You're working
    with an existing codebase and plan to reuse or convert it.").
    """
    lines = []
    if track == "Reverse Engineering":
        lines.append("This work is analysis-only \u2014 no running system will be produced.")
    elif track == "Hybrid Modernization":
        lines.append("Different modules in this program follow different modernization approaches, so one coordinated assurance view is used.")
    elif track == "Forward Engineering":
        lines.append("There's no existing system to transform, so the solution will be engineered from approved intent.")
    elif track == "Legacy Modernization":
        lines.append("An existing system is in scope, but you'll study its behavior and engineer a replacement rather than convert the code directly.")
    elif track == "Platform Migration":
        lines.append("You're working with an existing codebase and plan to reuse or convert it.")
        lines.append("The main change is the cloud, server, container, or infrastructure platform \u2014 not the application itself.")
    else:  # Application Migration
        lines.append("You're working with an existing codebase and plan to reuse or convert it.")
        lines.append("The main change is the application runtime, language, or framework \u2014 not infrastructure.")

    if a.ai_assisted:
        ai_clause = "and the AI-Assisted overlay is active, adding mandatory transparency and heavy validation."
    else:
        ai_clause = "and AI-assisted generation is not in scope."

    if a.data_changes:
        lines.append(f"Data moves or changes in this project, so Data Assurance is switched on, {ai_clause}")
    else:
        lines.append(f"Data remains unchanged in this project, {ai_clause}")

    return lines


def build_pipeline(a: Assessment) -> PipelineBlueprint:
    track = select_track(a)
    profile = TRACK_PROFILES[track]

    # --- classification -----------------------------------------------
    classification = ClassificationResult(
        track_number=profile["number"],
        track=track,
        track_description=profile["description"],
        risk_center=profile["risk_center"],
        rationale=_rationale(a, track, profile),
        data_assurance="ON" if a.data_changes else "OFF",
        ai_overlay="ON" if a.ai_assisted else "OFF",
    )

    # --- pillar depths (start from the master table, then apply switches)
    depths = dict(profile["depths"])
    if a.ai_assisted:
        depths["C"] = "Heavy (AI mandate \u2014 always heavy per AI overlay)"
        depths["E"] = "Heavy (AI audit trail)"
    if not a.data_changes:
        depths["Data"] = "N/A \u2014 no data movement in scope (approved rationale)"

    pillars = [
        PillarDepth(
            pillar=key,
            label=PILLAR_LABELS[key],
            depth=value,
            note="Escalated by the AI-Assisted overlay." if a.ai_assisted and key in ("C", "E") else None,
        )
        for key, value in depths.items()
    ]

    # --- required / N/A artifacts ---------------------------------------
    required_ids = set(profile["required_ids"])
    if a.data_changes:
        required_ids |= {9, 22, 23, 24}
    if a.ai_assisted:
        required_ids |= {11}

    required_artifacts = [
        ArtifactRef(id=i, name=ARTIFACTS[i]["name"], purpose=ARTIFACTS[i]["purpose"])
        for i in sorted(required_ids)
    ]
    na_ids = sorted(ALL_ARTIFACT_IDS - required_ids)
    default_reason = "Right-sized as Not Applicable for this track; rationale documented and approved by governance."
    na_artifacts = [
        ArtifactRef(
            id=i,
            name=ARTIFACTS[i]["name"],
            purpose=ARTIFACTS[i]["purpose"],
            reason=profile["na_reasons"].get(i, default_reason),
        )
        for i in na_ids
    ]

    # --- evidence ---------------------------------------------------------
    transformation_evidence = [
        EvidenceRef(
            id=eid,
            name=info["name"],
            kpi=info["kpi"],
            starred=eid in profile["b_starred"],
            active=True if eid != "B7" else a.data_changes,
            note="Mandatory data evidence \u2014 Data Assurance is ON." if eid == "B7" and a.data_changes else (
                "Not applicable \u2014 Data Assurance is OFF." if eid == "B7" else None
            ),
        )
        for eid, info in B_EVIDENCE.items()
    ]
    if a.ai_assisted:
        for ev in transformation_evidence:
            if ev.id == "B6":
                ev.note = "Hard gate under the AI overlay: 100% disclosure, no exceptions."

    validation_evidence = [
        EvidenceRef(
            id=eid,
            name=info["name"],
            kpi=info["kpi"],
            starred=eid in profile["c_starred"],
            active=True if eid != "C8" else a.data_changes,
            note="Mandatory data evidence \u2014 Data Assurance is ON." if eid == "C8" and a.data_changes else (
                "Not applicable \u2014 Data Assurance is OFF." if eid == "C8" else None
            ),
        )
        for eid, info in C_EVIDENCE.items()
    ]

    # --- gates --------------------------------------------------------------
    gates = [
        GateRef(
            id=g["id"],
            name=g["name"],
            exit_criteria=g["exit_criteria"],
            is_hardest=g["name"] == profile["hardest_gate"] or g["name"].startswith(profile["hardest_gate"].split(" \u00b7")[0]),
        )
        for g in GATES
    ]

    # --- reviewers ------------------------------------------------------------
    reviewers = ["Architecture Review", "Security Review", "Operations Review", "Governance Review"]
    if a.data_changes:
        reviewers.append("Data Review")
    if a.ai_assisted:
        reviewers.append("Human AI-Approval Review (AI audit trail)")
    if profile["lead_review"] not in reviewers:
        reviewers.insert(0, profile["lead_review"])

    return PipelineBlueprint(
        classification=classification,
        pillars=pillars,
        required_artifacts=required_artifacts,
        na_artifacts=na_artifacts,
        transformation_evidence=transformation_evidence,
        validation_evidence=validation_evidence,
        gates=gates,
        lead_review=profile["lead_review"],
        reviewers=reviewers,
        hardest_gate=profile["hardest_gate"],
        star_b_evidence=", ".join(profile["b_starred"]) or "\u2014",
        star_c_evidence=", ".join(profile["c_starred"]) or "\u2014",
        tools=profile["tools"],
        weighting=profile["weighting"],
        ai_dials=AI_DIALS if a.ai_assisted else None,
    )
