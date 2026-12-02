// Talks to the OpenRewrite Migration backend (application_migration/backend),
// which is the service that already owns the migration session and its
// project workspace on disk. Separate from src/api.js, which talks to the
// MEAF rules-engine backend for the guided-interview track.
// The main MEAF API owns port 8000. Migration sessions (including the
// SonarQube endpoints) are served by application_migration/backend on 8001.
const MIGRATION_API_BASE = import.meta.env.VITE_MIGRATION_API_URL || 'http://localhost:8001';

async function request(method, path) {
  const response = await fetch(`${MIGRATION_API_BASE}${path}`, { method: method.toUpperCase() });
  if (!response.ok) {
    const detail = await response.json().catch(() => null);
    throw new Error(detail?.detail || `Request failed with status ${response.status}`);
  }
  return response.json();
}

// Triggers a real SonarQube scan (via the project's existing Maven setup)
// and blocks until it finishes. This is what drives the Validation screen's
// Running -> Completed/Failed state — no simulated/timed progress.
export async function runSonarValidation(sessionId) {
  return request('post', `/api/sessions/${sessionId}/sonar`);
}

// Re-fetches the last stored result for a session (used by the Results
// screen so a page refresh doesn't require re-running the scan).
export async function getSonarResult(sessionId) {
  return request('get', `/api/sessions/${sessionId}/sonar`);
}
