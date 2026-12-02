// Mirrors the 6-step interview in MEAF_FIGMA_Screens.svg exactly (Step 01 of 06
// through Step 06 of 06). The AI-assisted question has been removed from the
// guided interview in this design — the backend still accepts an `ai_assisted`
// flag (defaulting to false) for API completeness, but the UI never asks it.

export const QUESTIONS = {
  produces_running_system: {
    order: 1,
    stepLabel: 'Project outcome',
    eyebrow: 'PROJECT OUTCOME',
    title: 'Are you only analyzing an existing system, or will you produce a running system?',
    help: 'Choose the outcome you expect when the work is complete.',
    options: [
      [true, 'We are modernizing, building, converting, or deploying software.'],
      [false, 'We need to understand an existing system and its behavior.'],
    ],
  },
  mixed_approaches: {
    order: 2,
    stepLabel: 'Approach mix',
    eyebrow: 'APPROACH MIX',
    title: 'Are different modules following different modernization approaches?',
    help: 'For example: migrate some modules, rebuild others, and add new capabilities.',
    options: [
      [true, 'The programme combines more than one modernization approach.'],
      [false, 'The project has a single, consistent strategy.'],
    ],
  },
  existing_system: {
    order: 3,
    stepLabel: 'Existing system',
    eyebrow: 'EXISTING SYSTEM',
    title: 'Is there an existing codebase or system?',
    help: 'Tell us whether this work starts from an existing application or codebase.',
    options: [
      [true, 'It has existing code, behavior, dependencies, or production data.'],
      [false, 'We are creating a product or capability without a legacy source system.'],
    ],
  },
  code_strategy: {
    order: 4,
    stepLabel: 'Code strategy',
    eyebrow: 'CODE STRATEGY',
    title: 'Are you reusing/converting existing code, or rebuilding from old behavior?',
    help: "Choose the approach that best describes the source code's role in the target system.",
    options: [
      ['reuse', 'Convert, refactor, or upgrade the current codebase to a target technology.'],
      ['rebuild', 'Use the old system as a source of requirements, then engineer a replacement.'],
    ],
  },
  primary_change: {
    order: 5,
    stepLabel: 'Primary change',
    eyebrow: 'PRIMARY CHANGE',
    title: 'What changes most: application runtime/framework or platform/infrastructure?',
    help: 'Choose the dimension where the most material transformation happens.',
    options: [
      ['application', 'Language, framework, runtime', 'For example: Java EE to Spring Boot or .NET Framework to .NET.'],
      ['platform', 'Cloud, server, container, infrastructure', 'For example: on-premises to cloud, containers, or Kubernetes.'],
    ],
  },
  data_changes: {
    order: 6,
    stepLabel: 'Data impact',
    eyebrow: 'DATA IMPACT',
    title: 'Will this project involve moving, modifying, or migrating data?',
    help: 'Choose the answer that reflects the scope of this modernization work.',
    options: [
      [true, 'Yes'],
      [false, 'No'],
    ],
  },
};

export const TOTAL_QUESTIONS = 6;

// Returns the next question key to ask, or null when the interview is
// complete and enough information exists to classify + assemble the pipeline.
export function nextKey(key, answers) {
  switch (key) {
    case 'produces_running_system':
      return answers.produces_running_system ? 'mixed_approaches' : 'data_changes';
    case 'mixed_approaches':
      return answers.mixed_approaches ? 'data_changes' : 'existing_system';
    case 'existing_system':
      return answers.existing_system ? 'code_strategy' : 'data_changes';
    case 'code_strategy':
      return answers.code_strategy === 'rebuild' ? 'data_changes' : 'primary_change';
    case 'primary_change':
      return 'data_changes';
    case 'data_changes':
      return null;
    default:
      return null;
  }
}

// A light client-side preview of which track the current answers point to.
// The backend's deterministic engine is always the source of truth for the
// final result; this is only used for an inline "likely path" hint.
export function previewTrack(answers) {
  if (answers.produces_running_system === false) return 'Reverse Engineering';
  if (answers.mixed_approaches === true) return 'Hybrid Modernization';
  if (answers.existing_system === false) return 'Forward Engineering';
  if (answers.code_strategy === 'rebuild') return 'Legacy Modernization';
  if (answers.primary_change === 'platform') return 'Platform Migration';
  if (answers.primary_change === 'application') return 'Application Migration';
  return null;
}
