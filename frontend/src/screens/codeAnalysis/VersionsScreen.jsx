import React, { useState } from 'react';

export default function VersionsScreen({ job, error, onBack, onChooseTarget }) {
  const [showJson, setShowJson] = useState(false);
  const language = job.profile?.language?.[0] || job.source_language || 'Java';
  const version = job.detected_source_version;
  // Older backends sent "Java 8" here, newer ones send "8": never show "Java Java 8".
  const source = version ? (/^[A-Za-z]/.test(version) ? version : `${language} ${version}`) : 'Version not detected';
  const t = job.targets?.status;
  const count = job.target_suggestions?.targets?.length ?? 0;
  const next = t === 'running' || t === 'idle' ? 'Finding targets…' : t === 'failed' ? 'Enter a target' : count ? `${count} suggested` : 'Enter a target';

  return (
    <main className="ca-screen">
      <button type="button" className="back-link page-back" onClick={onBack}>← Edit inputs</button>
      <p className="eyebrow">Analysis result</p>
      <h1>Version analysis complete.</h1>
      <p className="intro">The agent detected the following versions in {job.file_name}.</p>

      <div className="ca-hero">
        <div><span>SOURCE</span><strong>{source}</strong></div>
        <span className="ca-hero-arrow" aria-hidden="true">→</span>
        <div><span>MIGRATION TARGETS</span><strong>{next}</strong></div>
      </div>

      <div className="ca-table-head">
        <h2>Detected details</h2>
        <button type="button" className="ca-textbtn" onClick={() => setShowJson((s) => !s)}>
          {showJson ? 'View table' : 'View raw JSON'}
        </button>
      </div>

      {showJson ? (
        <pre className="ca-json">{JSON.stringify(job.profile, null, 2)}</pre>
      ) : (
        <div className="ca-table-wrap">
          <table className="ca-table">
            <thead><tr><th>Key</th><th>Value</th></tr></thead>
            <tbody>
              {job.rows.map((r, i) => (
                <tr key={`${r.group}-${r.key}-${i}`}>
                  <td className="mono">{r.key}<span className="ca-group">{r.group}</span></td>
                  <td className="mono value">{r.value}</td>
                </tr>
              ))}
              {job.rows.length === 0 && <tr><td colSpan={2} className="ca-muted">The agent did not return any details.</td></tr>}
            </tbody>
          </table>
        </div>
      )}

      {error && <p className="ca-error">{error}</p>}
      <div className="ca-footer">
        <button type="button" className="btn-continue" onClick={onChooseTarget}>
          Choose migration target
        </button>
      </div>
    </main>
  );
}
