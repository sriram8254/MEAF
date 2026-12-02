// Metadata for the "Choose track" flow added in MEAF_FIGMA_Screens_v5_final.svg
// (frames "CHOOSE TRACK (new)" and "TRACK N INFO"). Copy is taken verbatim from
// the mockup; required-artifact counts and hardest-gate labels match the base
// (Data Assurance OFF, AI Overlay OFF) numbers in backend/app/rules.py exactly,
// since selecting a track here skips the interview and submits these canonical
// answers to the same deterministic /api/assess endpoint the guided interview
// uses. Each `answers` object is the minimal set of interview answers that
// makes backend/app/engine.py::select_track return that track.

export const TRACKS = [
  {
    number: 1,
    key: 'Application Migration',
    name: 'Application Migration',
    description:
      'Reuse or convert an existing codebase where the primary change is the application language, runtime, or framework (e.g. JEE \u2192 Spring Boot, .NET Framework \u2192 ASP.NET Core). Business behavior must not change.',
    riskCenter: 'Making sure the upgraded application behaves exactly like the original.',
    whyChoose: [
      'Fastest path when business logic must stay identical.',
      'Automation tooling (OpenRewrite/Moderne) carries most of the effort.',
      'Star evidence: B1, B2, B3 \u2014 feasibility, acceleration, timeline.',
    ],
    requiredCount: 10,
    hardestGate: 'Gate 3 \u00b7 Validation Approval',
    answers: {
      produces_running_system: true,
      mixed_approaches: false,
      existing_system: true,
      code_strategy: 'reuse',
      primary_change: 'application',
    },
  },
  {
    number: 2,
    key: 'Platform Migration',
    name: 'Platform Migration',
    description:
      'The application moves to a new platform or infrastructure (on-prem \u2192 cloud, app server \u2192 containers/Kubernetes, one cloud \u2192 another). Code changes are small; the runtime environment changes a lot.',
    riskCenter: 'Making sure the application runs reliably on its new platform.',
    whyChoose: [
      'Best fit when the code barely changes but the environment does.',
      'Infrastructure-as-code and container tooling do most of the work.',
      'Star evidence: C1, C4, C7 \u2014 runtime, independence, deployability.',
    ],
    requiredCount: 9,
    hardestGate: 'Gate 4 \u00b7 Operational Readiness',
    answers: {
      produces_running_system: true,
      mixed_approaches: false,
      existing_system: true,
      code_strategy: 'reuse',
      primary_change: 'platform',
    },
  },
  {
    number: 3,
    key: 'Legacy Modernization',
    name: 'Legacy Modernization',
    description:
      'An old system is analyzed (Reverse Engineering) and a new system is engineered (Forward Engineering) to replace it. Combines discovery and rebuild in one program.',
    riskCenter: "Getting the new system's design right and moving its data over safely.",
    whyChoose: [
      "Needed when the legacy system's own code can't be trusted or reused.",
      'Combines SME/domain review with parallel-run validation.',
      'Star evidence: B4, B7, C6, C8 \u2014 capability, data, correctness.',
    ],
    requiredCount: 22,
    hardestGate: 'Gate 1 & Gate 3',
    answers: {
      produces_running_system: true,
      mixed_approaches: false,
      existing_system: true,
      code_strategy: 'rebuild',
    },
  },
  {
    number: 4,
    key: 'Reverse Engineering',
    name: 'Reverse Engineering',
    description:
      'The existing system is analyzed to discover capabilities, business rules, data semantics, interfaces, events, and operational behavior. Nothing is built \u2014 output feeds a downstream project.',
    riskCenter: 'Capturing an accurate picture of how the existing system really works.',
    whyChoose: [
      'Use this when you must document a system before touching it.',
      'Produces the intent artifacts a later Forward Engineering effort needs.',
      'Star evidence: B6 \u2014 AI transparency for any extraction tooling.',
    ],
    requiredCount: 10,
    hardestGate: 'Inventory sign-off',
    answers: {
      produces_running_system: false,
    },
  },
  {
    number: 5,
    key: 'Forward Engineering',
    name: 'Forward Engineering',
    description:
      'A new solution is built from approved business and architectural intent. May be pure greenfield, or may replace/integrate with existing capabilities.',
    riskCenter: 'Building from complete, approved requirements and proving the new system works.',
    whyChoose: [
      'Right choice for greenfield builds or net-new capabilities.',
      'Heaviest emphasis on requirements and architecture up front.',
      'Star evidence: B4, C6 \u2014 capability realization, correctness.',
    ],
    requiredCount: 23,
    hardestGate: 'Gate 1 \u00b7 Engineering Intent Approval',
    answers: {
      produces_running_system: true,
      mixed_approaches: false,
      existing_system: false,
    },
  },
  {
    number: 6,
    key: 'Hybrid Modernization',
    name: 'Hybrid Modernization',
    description:
      'Different capabilities follow different strategies in one program (some migrate, some are rebuilt via RE+FE, some are new). Common in large enterprise programs.',
    riskCenter: 'Keeping one consistent, coordinated view across every strategy in the program.',
    whyChoose: [
      'Use when a program spans multiple tracks at once.',
      'Adds one program-level coordination and governance layer.',
      'Star evidence: B4, C6, C8 across every capability in scope.',
    ],
    requiredCount: 24,
    hardestGate: 'Gate 5 \u00b7 Release Approval',
    answers: {
      produces_running_system: true,
      mixed_approaches: true,
    },
  },
];

export function trackByKey(key) {
  return TRACKS.find((t) => t.key === key) || null;
}

// Builds a complete Assessment payload for a directly-selected track. Data
// Assurance and the AI overlay are not asked on the "Choose track" screen, so
// both default OFF here (matching the base required-artifact counts above) --
// they can still be turned on by going through "Suggest a track" instead.
export function answersForTrack(key) {
  const track = trackByKey(key);
  if (!track) return null;
  return { ...track.answers, data_changes: false, ai_assisted: false };
}
