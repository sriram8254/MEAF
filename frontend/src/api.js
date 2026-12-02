const API_BASE = import.meta.env.VITE_API_URL || 'http://localhost:8000';

export async function assess(answers) {
  const response = await fetch(`${API_BASE}/api/assess`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(answers),
  });
  if (!response.ok) {
    const detail = await response.json().catch(() => null);
    throw new Error(detail?.detail || `Request failed with status ${response.status}`);
  }
  return response.json();
}
