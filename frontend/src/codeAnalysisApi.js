// Talks to the MEAF FastAPI backend (same base URL as src/api.js) — code-analysis router.
const API_BASE = import.meta.env.VITE_API_URL || 'http://localhost:8000';
const BASE = `${API_BASE}/api/code-analysis/jobs`;

async function parse(response) {
  if (!response.ok) {
    const detail = await response.json().catch(() => null);
    const msg = Array.isArray(detail?.detail) ? detail.detail.map((d) => d.msg).join('; ') : detail?.detail;
    throw new Error(msg || `Request failed with status ${response.status}`);
  }
  return response.json();
}

// No target is sent here: targets are discovered from the uploaded code.
export async function startAnalysis(file, { sourceLanguage }) {
  const form = new FormData();
  form.append('file', file);
  form.append('source_language', sourceLanguage);
  return parse(await fetch(BASE, { method: 'POST', body: form }));
}

export async function getJob(jobId) {
  return parse(await fetch(`${BASE}/${jobId}`));
}

export async function refreshTargets(jobId) {
  return parse(await fetch(`${BASE}/${jobId}/targets/refresh`, { method: 'POST' }));
}

// selection = { targetIds: ['java-17', 'jakarta-ee-9'], customTargets: [{ technology, toVersion, fromVersion }] }
function selectionBody(selection) {
  return JSON.stringify({
    target_ids: selection.targetIds || [],
    custom_targets: (selection.customTargets || []).map((c) => ({
      technology: c.technology,
      to_version: c.toVersion || null,
      from_version: c.fromVersion || null,
    })),
  });
}
const JSON_POST = (body) => ({ method: 'POST', headers: { 'Content-Type': 'application/json' }, body });

// Is this combination sensible? -> { ok, issues: [{ level, message, target_ids }] }
export async function validateTargets(jobId, selection) {
  return parse(await fetch(`${BASE}/${jobId}/targets/validate`, JSON_POST(selectionBody(selection))));
}

export async function startRecipeSearch(jobId, selection) {
  return parse(await fetch(`${BASE}/${jobId}/recipe-search`, JSON_POST(selectionBody(selection))));
}

// -> { groups: [{ target_labels, artifact, name, recipes: [...] }] }  one group per distinct recipe YAML
export async function getRecipes(jobId) {
  return parse(await fetch(`${BASE}/${jobId}/recipes`));
}

export async function startApply(jobId) {
  return parse(await fetch(`${BASE}/${jobId}/apply`, { method: 'POST' }));
}

export function downloadUrl(jobId) {
  return `${BASE}/${jobId}/download`;
}
