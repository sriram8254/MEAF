import React from 'react';

const MATCH = {
  exact: { text: 'EXACT MATCH', cls: 'high' },
  partial: { text: 'PARTIAL MATCH', cls: 'medium' },
  related: { text: 'RELATED ONLY', cls: 'low' },
};

export default function RecipeResultScreen({ job, busy, error, onBack, onViewRecipes }) {
  const r = job.recipe_result || {};
  const artifacts = r.artifacts || [];
  const perTarget = r.per_target || [];
  const primary = artifacts.filter((a) => a.primary);

  return (
    <main className="ca-screen">
      <button type="button" className="back-link page-back" onClick={onBack}>← Back to targets</button>
      <p className="eyebrow">Recipe agent result</p>
      <h1>{primary.length ? `Recipes found for ${primary.length} of ${perTarget.length} target${perTarget.length > 1 ? 's' : ''}.` : 'No matching recipe artifact.'}</h1>
      <p className="intro">
        {primary.length
          ? 'Check how closely each artifact matches what you asked for before applying it.'
          : 'The agent finished but did not find a recipe for your selection. Go back and try other targets.'}
      </p>

      {perTarget.map((p) => {
        const arts = artifacts.filter((a) => a.target_id === p.target_id);
        return (
          <section key={p.target_id} className="ca-card">
            <div className="ca-card-top">
              <span className="ca-pill">TARGET</span>
              <strong>{p.target_label}</strong>
              {p.status === 'none' && <span className="ca-pill ca-conf low">NO RECIPE FOUND</span>}
              {p.status === 'failed' && <span className="ca-pill ca-conf low">SEARCH FAILED</span>}
            </div>
            {p.error && <p className="ca-error">{p.error}</p>}
            {arts.map((a, i) => {
              const m = MATCH[a.match];
              return (
                <div key={`${a.artifact_path}-${i}`} className="ca-artifact">
                  <div className="ca-card-top">
                    <span className="ca-pill">{a.primary ? 'WILL BE APPLIED' : 'ALTERNATIVE · NOT APPLIED'}</span>
                    {m && <span className={`ca-pill ca-conf ${m.cls}`}>{m.text}</span>}
                    {a.confidence && <span className={`ca-pill ca-conf ${String(a.confidence).toLowerCase()}`}>{String(a.confidence).toUpperCase()} CONFIDENCE</span>}
                  </div>
                  {a.match && a.match !== 'exact' && (
                    <p className="ca-warn-text">This recipe does not fully do what “{p.target_label}” says. Review the reason below, or go back and pick a different target.</p>
                  )}
                  <dl className="ca-kv">
                    <dt>Recipe ID</dt><dd className="mono">{a.recipe_id}</dd>
                    <dt>Artifact path</dt><dd className="mono">{a.artifact_path}</dd>
                    <dt>Artifact link</dt>
                    <dd className="mono"><a href={a.artifact_link} target="_blank" rel="noreferrer">{a.artifact_link}</a></dd>
                  </dl>
                  {a.reason && (<><h3 className="ca-sub">Reason</h3><p className="ca-body">{a.reason}</p></>)}
                </div>
              );
            })}
            {p.notes && <p className="ca-muted-sm"><strong>Agent notes:</strong> {p.notes}</p>}
          </section>
        );
      })}

      {error && <p className="ca-error">{error}</p>}
      <div className="ca-footer">
        <button type="button" className="btn-continue" disabled={!primary.length || busy} onClick={onViewRecipes}>
          {busy ? 'Reading YAML…' : 'View recipes'}
        </button>
      </div>
    </main>
  );
}
