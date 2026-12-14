import React, { useEffect, useState } from 'react';
import { getSonarResult } from '../../sonarApi.js';

function MetricCard({ label, value, tone = 'neutral' }) {
  const display = value === null || value === undefined || value === '' ? 'N/A' : value;
  return (
    <div className={`sonar-metric-card tone-${tone}`}>
      <div className="sonar-metric-label">{label}</div>
      <div className="sonar-metric-value">{display}</div>
    </div>
  );
}

function qualityGateTone(status) {
  if (status === 'OK') return 'good';
  if (status === 'ERROR') return 'bad';
  return 'neutral';
}

export default function SonarResultsScreen({ sessionId, onBack }) {
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [result, setResult] = useState(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    getSonarResult(sessionId)
      .then((data) => {
        if (cancelled) return;
        setResult(data.sonar_result);
      })
      .catch((err) => {
        if (cancelled) return;
        setError(err.message || 'Could not reach the migration backend.');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [sessionId]);

  const metrics = result?.metrics;
  const gateStatus = metrics?.quality_gate_status ?? 'N/A';

  return (
    <main className="sonar-screen">
      <button className="back-link page-back" onClick={onBack}>&larr; Back to validation</button>
      <p className="eyebrow">VALIDATION RESULTS</p>
      <h1>SonarQube Results</h1>
      <p className="intro">Results as reported by SonarQube for this migrated project.</p>

      {loading && <p>Loading results…</p>}
      {!loading && error && <p className="sonar-error">{error}</p>}

      {!loading && !error && !result && (
        <p>No SonarQube run found for this session yet. Go back and run the analysis first.</p>
      )}

      {!loading && !error && result && (
        <>
          {result.status !== 'success' && (
            <div className="sonar-status-card status-failed" style={{ marginBottom: 24 }}>
              <span className="sonar-status-icon" aria-hidden="true">✗</span>
              <div>
                <h2>SonarQube Analysis Failed</h2>
                <p>{result.error_message || 'The scan did not complete successfully.'}</p>
              </div>
            </div>
          )}

          {result.log_tail && (
            <details className="sonar-scan-log">
              <summary>View scan log</summary>
              <pre>{result.log_tail}</pre>
            </details>
          )}

          <section className={`sonar-quality-gate tone-${qualityGateTone(gateStatus)}`}>
            <span className="sonar-metric-label">QUALITY GATE</span>
            <h2>{gateStatus}</h2>
          </section>

          <div className="sonar-metric-grid">
            <MetricCard label="Bugs" value={metrics?.bugs} />
            <MetricCard label="Vulnerabilities" value={metrics?.vulnerabilities} />
            <MetricCard label="Code Smells" value={metrics?.code_smells} />
            <MetricCard label="Security Hotspots" value={metrics?.security_hotspots} />
            <MetricCard label="Coverage" value={metrics?.coverage ? `${metrics.coverage}%` : 'N/A'} />
            <MetricCard
              label="Duplications"
              value={metrics?.duplicated_lines_density ? `${metrics.duplicated_lines_density}%` : 'N/A'}
            />
          </div>

          {result.dashboard_url && result.status === 'success' && (
            <p style={{ marginTop: 20 }}>
              <a href={result.dashboard_url} target="_blank" rel="noreferrer">
                Open full report in SonarQube →
              </a>
            </p>
          )}

          {result.project_key && (
            <p className="sonar-project-key">Project key: <code>{result.project_key}</code></p>
          )}
        </>
      )}
    </main>
  );
}
