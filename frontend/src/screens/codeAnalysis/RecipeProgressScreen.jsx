import React, { useEffect, useRef, useState } from 'react';

const LABEL = { pending: 'PENDING', running: 'SEARCHING', done: 'FOUND', failed: 'FAILED' };

// The recipe agent is run once per selected target and doesn't emit progress events, so each
// target shows pending -> searching -> found/failed as the server finishes it.
export default function RecipeProgressScreen({ job, error, onRetry, onBack }) {
  const stage = job.recipe_search;
  const items = stage.items || [];
  const failed = stage.status === 'failed';
  const startRef = useRef(Date.now() - (stage.elapsed_seconds ?? 0) * 1000);
  const [, setTick] = useState(0);
  useEffect(() => {
    const id = setInterval(() => setTick((t) => t + 1), 500);
    return () => clearInterval(id);
  }, []);
  const elapsed = stage.status === 'running' ? (Date.now() - startRef.current) / 1000 : stage.elapsed_seconds ?? 0;

  const finished = items.filter((i) => i.status === 'done' || i.status === 'failed').length;
  const running = items.filter((i) => i.status === 'running').length;
  const pct = stage.status === 'done' ? 100
    : items.length ? Math.min(95, Math.round((100 * (finished + running * 0.5)) / items.length)) : 5;

  return (
    <main className="ca-screen">
      <button type="button" className="back-link page-back" onClick={onBack}>← Back to targets</button>
      <p className="eyebrow">Recipe selection</p>
      <h1>{failed ? 'Recipe search failed.' : 'Finding the right OpenRewrite recipes…'}</h1>
      <p className="intro">
        The recipe agent is searching the openrewrite repositories, one search per target you chose
        ({items.length || (job.selected_targets || []).length}).
      </p>

      <section className="ca-card">
        <div className="ca-progress-row"><strong>Overall progress</strong><strong className="ca-teal">{pct}%</strong></div>
        <div className="ca-bar"><div className="ca-bar-fill" style={{ width: `${pct}%` }} /></div>
        <div className="ca-progress-row ca-muted-sm"><span>Elapsed {elapsed.toFixed(1)} s</span><span>{finished} of {items.length} targets searched</span></div>

        <ol className="ca-steps">
          {items.map((it) => {
            const state = it.status === 'done' ? 'done' : it.status === 'running' ? 'active' : it.status === 'failed' ? 'failed' : 'pending';
            return (
              <li key={it.target_id} className={`ca-step ${state}`}>
                <span className="ca-step-dot">{state === 'done' ? '✓' : state === 'failed' ? '!' : ''}</span>
                <div>
                  <strong>{it.label}</strong>
                  <span>{it.status === 'failed' ? it.error : it.elapsed_seconds ? `${it.elapsed_seconds.toFixed(1)} s` : 'Search OpenRewrite repositories for a matching recipe'}</span>
                </div>
                <em>{LABEL[it.status] || it.status}</em>
              </li>
            );
          })}
        </ol>
      </section>

      {failed && (
        <section className="ca-card ca-card-error">
          <h2>No target could be searched</h2>
          <pre className="ca-json">{stage.error}</pre>
        </section>
      )}

      {!failed && (
        <div className="ca-note wide">
          <strong>You can keep this screen open</strong>
          <span>The next screen loads once every target has been searched. Going back does not stop a search that is already running.</span>
        </div>
      )}

      {error && <p className="ca-error">{error}</p>}

      <div className="ca-footer">
        {failed
          ? <button type="button" className="btn-continue" onClick={onRetry}>Retry</button>
          : <button type="button" className="btn-continue" disabled>Processing…</button>}
      </div>
    </main>
  );
}
