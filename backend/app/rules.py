"""Static MEAF v2.1 reference data.

Sourced from:
- MEAFDocument (2).md            -> 24 artifacts, B/C evidence sets, gates, KPIs
- MEAF-Pillar-Depth-Mapping.md   -> per-track pillar depth, star evidence, tools, weighting
- Mermaid + Markdown file only.md -> end-to-end decision flow (Diagram 1)

Nothing here is invented: every string maps back to a specific line in those
three documents so the deterministic engine stays auditable.
"""

# ---------------------------------------------------------------------------
# 1. The 24 Engineering Intent artifacts (Pillar A source of truth)
# ---------------------------------------------------------------------------
ARTIFACTS: dict[int, dict[str, str]] = {
    1: {"name": "Context Specification Document", "purpose": "Business context, modernization drivers, scope, constraints, stakeholders."},
    2: {"name": "Glossary / Ubiquitous Language", "purpose": "Shared business and technical terminology."},
    3: {"name": "Requirement Catalogue", "purpose": "Functional, non-functional, regulatory, and operational requirements."},
    4: {"name": "Feature Specifications", "purpose": "Feature-level behavior, rules, variations, acceptance conditions."},
    5: {"name": "Domain Model Specification", "purpose": "Business entities, concepts, relationships, domain semantics."},
    6: {"name": "Aggregate Specifications", "purpose": "Transactional consistency boundaries and domain ownership."},
    7: {"name": "API Specification", "purpose": "Synchronous service contracts."},
    8: {"name": "Event Catalog", "purpose": "Asynchronous event contracts and event semantics."},
    9: {"name": "Data Contract Specification", "purpose": "Interface-level data structures, schemas, formats, validation rules."},
    10: {"name": "Architecture Decision Records", "purpose": "Significant architecture decisions and rationale."},
    11: {"name": "AI-Agent Instruction Pack", "purpose": "AI/agent guidance, constraints, coding standards, generation rules."},
    12: {"name": "Implementation Plan", "purpose": "Delivery approach, sequencing, engineering roadmap."},
    13: {"name": "Task Breakdown Document", "purpose": "Decomposition of implementation into executable work items."},
    14: {"name": "Test Strategy", "purpose": "Test levels, coverage strategy, environments, quality gates."},
    15: {"name": "Security & Privacy Specification", "purpose": "Security, privacy, access control, encryption, compliance."},
    16: {"name": "Traceability Matrix", "purpose": "Requirements to design, implementation, tests, and evidence."},
    17: {"name": "Observability Specification", "purpose": "Logs, metrics, traces, alerts, dashboards, telemetry."},
    18: {"name": "Deployment Runbook", "purpose": "Deployment, rollback, configuration, operational procedures."},
    19: {"name": "Evaluation Specification", "purpose": "Acceptance criteria, KPIs, evaluation method, evidence expectations."},
    20: {"name": "Release Readiness Report Template", "purpose": "Release acceptance checklist and go-live readiness structure."},
    21: {"name": "Production Feedback Report Template", "purpose": "Feedback capture, production learning, continuous improvement."},
    22: {"name": "Data Model & Schema Specification", "purpose": "Logical/physical data structures, relationships, keys, constraints."},
    23: {"name": "Data Transition & Reconciliation Specification", "purpose": "Data onboarding, source-to-target mapping, reconciliation, cutover, parallel-run checks."},
    24: {"name": "Data Lineage, Retention & Privacy Specification", "purpose": "Lineage, ownership, classification, retention, archival, masking, privacy."},
}
ALL_ARTIFACT_IDS = set(ARTIFACTS.keys())

# ---------------------------------------------------------------------------
# 2. Transformation (B) and Validation (C) evidence sets
# ---------------------------------------------------------------------------
B_EVIDENCE: dict[str, dict[str, str]] = {
    "B1": {"name": "Modernization Feasibility", "kpi": "\u226570% automation eligibility"},
    "B2": {"name": "Acceleration Benefit", "kpi": "\u226550% effort reduction"},
    "B3": {"name": "Timeline Benefit", "kpi": "\u226550% schedule reduction"},
    "B4": {"name": "Capability Realization", "kpi": "\u226595% capability realization"},
    "B5": {"name": "Tool Transparency", "kpi": "100% disclosure"},
    "B6": {"name": "AI Transparency", "kpi": "100% disclosure"},
    "B7": {"name": "Data Transformation Feasibility", "kpi": "100% critical data entities assessed, \u226595% mapping coverage"},
}
C_EVIDENCE: dict[str, dict[str, str]] = {
    "C1": {"name": "Runtime Compatibility", "kpi": "100% build and startup success"},
    "C2": {"name": "Framework Compliance", "kpi": "100% compliance"},
    "C3": {"name": "Security Compliance", "kpi": "0 Critical, 0 High vulnerabilities"},
    "C4": {"name": "Platform Independence", "kpi": "0 prohibited dependencies"},
    "C5": {"name": "Architecture Compliance", "kpi": "0 architecture violations"},
    "C6": {"name": "Functional Correctness", "kpi": "\u226595% regression pass, 100% critical scenarios passed"},
    "C7": {"name": "Deployability", "kpi": "100% container image build success"},
    "C8": {"name": "Data Integrity & Reconciliation", "kpi": "100% critical data reconciled, 0 unresolved critical mismatches"},
}

# ---------------------------------------------------------------------------
# 3. Five acceptance gates (section 6 of MEAFDocument)
# ---------------------------------------------------------------------------
GATES: list[dict] = [
    {
        "id": 1,
        "name": "Gate 1 \u00b7 Engineering Intent Approval",
        "exit_criteria": [
            "All required artifacts generated",
            "Reviews completed",
            "Approvals completed",
            "Data intent artifacts reviewed and approved (where data is in scope)",
        ],
    },
    {
        "id": 2,
        "name": "Gate 2 \u00b7 Transformation Completion",
        "exit_criteria": [
            "Transformation Evidence Set (B1-B7) satisfied",
            "Modernization execution completed",
            "Automation metrics available",
            "Capability realization assessed",
            "Data transformation feasibility assessed where applicable",
        ],
    },
    {
        "id": 3,
        "name": "Gate 3 \u00b7 Validation Approval",
        "exit_criteria": [
            "Validation Evidence Set (C1-C8) satisfied",
            "Runtime validation passed",
            "Architecture validation passed",
            "Security validation passed",
            "Functional validation passed",
            "Data integrity and reconciliation validation passed where applicable",
        ],
    },
    {
        "id": 4,
        "name": "Gate 4 \u00b7 Operational Readiness",
        "exit_criteria": [
            "Deployment readiness confirmed",
            "Observability enabled",
            "Runbooks approved",
            "Data backup, restore, archival, and monitoring controls validated where applicable",
        ],
    },
    {
        "id": 5,
        "name": "Gate 5 \u00b7 Release Approval",
        "exit_criteria": [
            "Governance reviews completed",
            "Release readiness approved",
            "Data governance approvals completed",
        ],
    },
]

# ---------------------------------------------------------------------------
# 4. Per-track profiles - MEAF-Pillar-Depth-Mapping.md, sections 2-8
# ---------------------------------------------------------------------------
# depths: baseline A-E + Data Assurance text exactly as printed in the master
# summary table (before any Data/AI switch adjustment is applied by the engine)
TRACK_PROFILES: dict[str, dict] = {
    "Application Migration": {
        "number": 1,
        "risk_center": "Proving nothing broke (Pillar C).",
        "description": "Reuse or convert an existing codebase where the primary change is the application language, runtime, or framework (e.g. JEE \u2192 Spring Boot, .NET Framework \u2192 ASP.NET Core). Business behavior must not change.",
        "depths": {"A": "Light", "B": "Heavy", "C": "Heavy", "D": "Medium", "E": "Light\u2013Medium", "Data": "Conditional"},
        "required_ids": [1, 3, 9, 10, 11, 12, 14, 16, 18, 20],
        "na_reasons": {
            2: "Ubiquitous language is already established for an unchanged domain.",
            4: "Feature behavior is not being redefined, only re-platformed.",
            5: "Domain model is unchanged during a runtime/framework migration.",
            6: "Aggregate boundaries are unchanged.",
            8: "Event contracts are unaffected unless the migration also changes eventing.",
            13: "Task breakdown is optional at this depth; covered by the Implementation Plan.",
            15: "Security posture is assumed unchanged; still recommended for re-confirmation.",
            17: "Observability is unchanged unless the migration also changes telemetry.",
            19: "A separate evaluation spec is optional; Test Strategy covers acceptance.",
            21: "Production feedback template is optional at this depth.",
            22: "No data model change in scope.",
            23: "No data transition in scope.",
            24: "No data lineage/retention change in scope.",
        },
        "b_starred": ["B1", "B2", "B3"],
        "c_starred": ["C6"],
        "lead_review": "Architecture Review",
        "hardest_gate": "Gate 3 \u00b7 Validation Approval",
        "weighting": {"A": "10%", "B": "25%", "C": "45%", "D": "10%", "E": "10%"},
        "tools": {
            "Transformation": ["OpenRewrite", "Moderne", "Migration reports & automation metrics"],
            "Build": ["Maven", "Gradle"],
            "Compatibility": ["jdeps", "Revapi"],
            "Testing": ["JUnit / xUnit"],
            "Architecture": ["ArchUnit / ArchUnitNET"],
            "Security": ["SonarQube", "Snyk", "OWASP Dependency-Check"],
            "Container": ["Trivy"],
        },
    },
    "Platform Migration": {
        "number": 2,
        "risk_center": "The system must run, deploy, and operate correctly on the new platform (Pillars C and D).",
        "description": "The application moves to a new platform/infrastructure (e.g. on-prem \u2192 cloud, app server \u2192 containers/Kubernetes, one cloud \u2192 another). Code changes are small; the runtime environment changes a lot.",
        "depths": {"A": "Light", "B": "Heavy", "C": "Heavy", "D": "Heavy", "E": "Medium", "Data": "Medium"},
        "required_ids": [1, 3, 10, 12, 14, 16, 17, 18, 20],
        "na_reasons": {
            2: "Terminology is unchanged for a platform-only move.",
            4: "Feature behavior is unchanged.",
            5: "Domain model is unchanged.",
            6: "Aggregate boundaries are unchanged.",
            7: "API contracts are unchanged unless the platform move also changes interfaces.",
            8: "Event contracts are unchanged unless the platform move also changes eventing.",
            9: "Data contracts are unchanged unless interfaces move too.",
            11: "No AI-generated artifacts unless the AI overlay is enabled.",
            13: "Task breakdown is optional; covered by the Implementation Plan.",
            15: "Security posture re-confirmed via Security Review, not a new spec, unless required by the platform.",
            19: "A separate evaluation spec is optional for a lift-and-shift style move.",
            21: "Production feedback template is optional at this depth.",
            22: "Data model is unchanged unless databases move.",
            24: "Lineage/retention unchanged unless data residency changes.",
        },
        "b_starred": ["B1", "B2", "B3"],
        "c_starred": ["C1", "C4", "C7"],
        "lead_review": "Operations Review",
        "hardest_gate": "Gate 4 \u00b7 Operational Readiness",
        "weighting": {"A": "10%", "B": "20%", "C": "30%", "D": "25%", "E": "10%"},
        "tools": {
            "Infrastructure": ["Terraform", "Pulumi", "IaC generators"],
            "Containers": ["Docker", "Kubernetes manifests / Helm"],
            "Runtime validation": ["Smoke tests", "Startup probes"],
            "Platform independence": ["Cloud-neutrality linting", "Dependency scanners"],
            "Deployability": ["CI/CD pipelines (container build success)"],
            "Operations": ["Prometheus/Grafana", "SLO dashboards", "Backup/restore tooling"],
        },
    },
    "Legacy Modernization": {
        "number": 3,
        "risk_center": "Defining the right intent (Pillar A) and moving the data safely (Data Assurance).",
        "description": "An old system is analyzed (Reverse Engineering) and a new system is engineered (Forward Engineering) to replace it.",
        "depths": {"A": "Heavy", "B": "Medium", "C": "Heavy", "D": "Medium\u2013Heavy", "E": "Medium\u2013Heavy", "Data": "Heavy"},
        "required_ids": sorted(ALL_ARTIFACT_IDS - {6, 13}),
        "na_reasons": {
            6: "Aggregate specification is optional; folded into the Domain Model Specification unless consistency boundaries are complex.",
            13: "Task breakdown is optional; covered by the Implementation Plan.",
        },
        "b_starred": ["B4", "B7"],
        "c_starred": ["C6", "C8"],
        "lead_review": "Domain Review + Data Review",
        "hardest_gate": "Gate 1 & Gate 3",
        "weighting": {"A": "25%", "B": "15%", "C": "30%", "D": "10%", "E": "10%", "Data": "10%"},
        "tools": {
            "Discovery": ["Static analysis / code mining tools", "Business-rule extraction"],
            "Build": ["Target-stack build tooling (Maven/Gradle/npm/etc.)"],
            "Testing": ["JUnit/xUnit", "Parity/replay testing vs legacy"],
            "Data reconciliation": ["SQL reconciliation", "Great Expectations", "dbt tests"],
            "Operations": ["Parallel-run comparison tooling"],
        },
    },
    "Reverse Engineering": {
        "number": 4,
        "risk_center": "Inventory accuracy. If discovery is wrong, everything downstream is wrong.",
        "description": "The existing system is analyzed to discover capabilities, business rules, data semantics, interfaces, events, and operational behavior. Nothing is built; output feeds a downstream FE/modernization project.",
        "depths": {"A": "Heavy (flipped \u2014 produces intent, not consumes it)", "B": "Light", "C": "Light\u2013Medium", "D": "Light / N/A", "E": "Medium", "Data": "Medium\u2013Heavy"},
        "required_ids": [1, 2, 3, 4, 7, 8, 9, 16, 22, 24],
        "na_reasons": {
            5: "Domain model is a downstream FE artifact, not an RE output.",
            6: "Aggregate specification is a downstream FE artifact.",
            10: "Architecture decisions belong to the downstream build, not discovery.",
            11: "No AI-generated build artifacts at the discovery stage unless AI is used for extraction.",
            12: "No implementation plan; this track produces inventories only.",
            13: "No task breakdown; nothing is built.",
            14: "No test strategy; validation here means inventory accuracy, not code correctness.",
            15: "Security spec is a downstream FE artifact.",
            17: "No system is deployed at this stage.",
            18: "No deployment runbook; nothing is built.",
            19: "Evaluation spec is a downstream FE artifact.",
            20: "No release; nothing ships.",
            21: "No production feedback; nothing runs.",
            23: "Data transition planning is a downstream FE/Legacy Modernization concern.",
        },
        "b_starred": ["B6"],
        "c_starred": [],
        "lead_review": "SME/Domain Review + Data Review",
        "hardest_gate": "Inventory sign-off",
        "weighting": {"A": "45%", "B": "5%", "C": "20%", "D": "0\u20135%", "E": "15%", "Data": "15%"},
        "tools": {
            "Discovery": ["Static analysis / code mining", "AI-assisted business-rule extraction (flagged for SME confirmation)"],
            "Cross-checks": ["API inventory vs. live traffic capture", "Data inventory vs. actual schemas"],
            "Validation": ["Transaction replay against documented rules"],
        },
    },
    "Forward Engineering": {
        "number": 5,
        "risk_center": "Intent completeness (Pillar A) and deterministic proof of the new build (Pillar C).",
        "description": "A new solution is built from approved business and architectural intent. May be pure greenfield, or may replace/integrate with existing capabilities.",
        "depths": {"A": "Heavy", "B": "Medium", "C": "Heavy", "D": "Medium", "E": "Medium", "Data": "Medium (Light if truly no legacy data)"},
        "required_ids": sorted(ALL_ARTIFACT_IDS - {23}),
        "na_reasons": {
            23: "Pure greenfield with no legacy data dependency \u2014 no data transition or reconciliation is needed.",
        },
        "b_starred": ["B4"],
        "c_starred": ["C6"],
        "lead_review": "Business Review + Architecture Review",
        "hardest_gate": "Gate 1 \u00b7 Engineering Intent Approval",
        "weighting": {"A": "30%", "B": "15%", "C": "30%", "D": "10%", "E": "10%", "Data": "5%"},
        "tools": {
            "Build": ["Standard build tooling for the target stack"],
            "Testing": ["JUnit/xUnit", "Contract testing"],
            "Architecture": ["ArchUnit / fitness functions"],
            "Security": ["SonarQube", "Snyk / OWASP Dependency-Check"],
            "Operations": ["Observability stack (metrics/logs/traces)", "SLO dashboards"],
        },
    },
    "Hybrid Modernization": {
        "number": 6,
        "risk_center": "Coordination \u2014 keeping one consistent assurance picture across mixed strategies.",
        "description": "Different capabilities follow different strategies in one program (e.g. some modules migrate, some are rebuilt via RE+FE, some are new). Common in large enterprise programs.",
        "depths": {"A": "Heavy (per capability + program layer)", "B": "Mixed", "C": "Heavy", "D": "Medium\u2013Heavy", "E": "Heavy", "Data": "Heavy"},
        "required_ids": sorted(ALL_ARTIFACT_IDS),
        "na_reasons": {},
        "b_starred": ["B4"],
        "c_starred": ["C6", "C8"],
        "lead_review": "Governance Review (program level)",
        "hardest_gate": "Gate 5 \u00b7 Release Approval",
        "weighting": {"A": "20%", "B": "15%", "C": "30%", "D": "10%", "E": "15%", "Data": "10%"},
        "tools": {
            "Coordination": ["Capability-to-Strategy Assignment Map", "Consolidated B/C evidence dashboard"],
            "Integration": ["End-to-end integration validation across strategy boundaries"],
            "Governance": ["One exception log, one release train, one audit trail"],
        },
        "notes": [
            "Hybrid is not a new depth profile \u2014 it applies this mapping per capability, plus one program-level coordination layer.",
            "Step 1: segment every capability into exactly one strategy (Track 1/2/3/4/5).",
            "Step 2: each capability inherits that track's pillar depth.",
            "Step 3: add the program-level layer \u2014 one Context Spec/Glossary/Traceability Matrix, a Capability-to-Strategy Assignment Map, consolidated dashboards, and one enterprise data model view for cross-boundary data.",
        ],
    },
}

PILLAR_LABELS = {
    "A": "Pillar A \u00b7 Engineering Intent",
    "B": "Pillar B \u00b7 Transformation",
    "C": "Pillar C \u00b7 Validation",
    "D": "Pillar D \u00b7 Operational",
    "E": "Pillar E \u00b7 Governance",
    "Data": "Data Assurance (cross-cutting)",
}

# ---------------------------------------------------------------------------
# 5. AI-Assisted Modernization overlay dials (section 8 of pillar-depth doc)
# ---------------------------------------------------------------------------
AI_DIALS = [
    "Dial 1 \u2014 Pillar A: Artifact #11 (AI-Agent Instruction Pack) becomes mandatory and heavy: allowed AI tools/models, generation rules, prohibited actions, prompt/context governance, human-approval checkpoints.",
    "Dial 2 \u2014 Pillar B: B6 AI Transparency becomes a hard gate at 100% disclosure, no exceptions. B5 Tool Transparency stays at 100%.",
    "Dial 3 \u2014 Pillar C: Validation becomes Heavy always, regardless of the base track \u2014 architecture rules, security scanning, functional correctness, and (if AI generated data mappings) C8 reconciliation at full depth.",
    "Dial 4 \u2014 Pillar E: AI audit trail becomes heavy \u2014 model/version evidence, human approval records for all AI output, exception management, AI usage disclosure preserved for Gate 5.",
]
