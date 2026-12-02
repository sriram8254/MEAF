import React from 'react';

const STATUS_LABEL = { pending: 'PENDING', applying: 'APPLYING', done: 'APPLIED', failed: 'FAILED' };

function RecipeRow({ r, i }) {
  return (
    <li className={`ca-recipe-row ${r.status}`}>
      <span className="ca-num">{i + 1}</span>
      <span className="mono ca-recipe-row-name">{r.name}</span>
      {r.status === 'applying' && <span className="ca-spinner ca-spinner-dark" />}
      <em className={`ca-status-pill ${r.status}`}>{STATUS_LABEL[r.status]}</em>
    </li>
  );
}

// Shows each recipe as pending -> applying -> applied/failed as the job is polled,
// then the build result. Parent redirects to the download screen once apply.status is 'done'.
export default function ApplyBuildScreen({ job, onBack }) {
  const stage = job.apply;
  const result = job.apply_result;
  const recipes = result?.recipes || [];
  const install = result?.install;
  const running = stage.status === 'running';
  const failed = stage.status === 'failed';
  const build = result?.build;
  const doneCount = recipes.filter((r) => r.status === 'done' || r.status === 'failed').length;

  return (
    <main className="ca-screen">
      <p className="eyebrow">Apply &amp; build</p>
      <h1>
        {running && 'Applying recipes and building the project…'}
        {failed && 'Apply / build did not complete.'}
        {stage.status === 'done' && 'All recipes applied — preparing your download…'}
      </h1>
      <p className="intro">
        The recipes for every target you chose are applied with OpenRewrite (<code>mvn rewrite:run</code>), one at a time, then the
        project is built with <code>mvn clean install</code> — the same commands your Application Migration
        pipeline already uses.
      </p>

      {failed && <p className="ca-error">{stage.error}</p>}

      {install && (
        <section className="ca-card" style={install.success === false ? { borderColor: '#c53030' } : undefined}>
          <div className="ca-progress-row">
            <strong>Preparing the project (mvn clean install -DskipTests)</strong>
            <em className={`ca-status-pill ${install.status === 'running' ? 'applying' : install.success ? 'done' : 'failed'}`}>
              {install.status === 'running' ? 'RUNNING' : install.success ? 'DONE' : 'FAILED'}
            </em>
          </div>
          {install.status === 'done' && !install.success && (
            <>
              <p className="ca-muted-sm" style={{ margin: '4px 0 10px' }}>
                Building the project's modules failed — recipes below likely failed for the same reason. See the log:
              </p>
              <pre className="ca-json">{install.log_tail}</pre>
            </>
          )}
        </section>
      )}

      {recipes.length > 0 && (
        <section className="ca-card">
          <div className="ca-progress-row"><strong>Recipes applied</strong><strong className="ca-teal">{doneCount} / {recipes.length}</strong></div>
          <div className="ca-bar"><div className="ca-bar-fill" style={{ width: `${(doneCount / recipes.length) * 100}%` }} /></div>
          {recipes.reduce((acc, r, i) => {
            const last = acc[acc.length - 1];
            if (!last || last.label !== r.target_label) acc.push({ label: r.target_label, rows: [] });
            acc[acc.length - 1].rows.push({ r, i });
            return acc;
          }, []).map((g) => (
            <div key={`${g.label}-${g.rows[0].i}`}>
              <h3 className="ca-sub ca-group-label">{g.label}</h3>
              <ol className="ca-recipes ca-recipes-status">
                {g.rows.map(({ r, i }) => <RecipeRow key={`${r.name}-${i}`} r={r} i={i} />)}
              </ol>
            </div>
          ))}
        </section>
      )}

      {build && (
        <div className="ca-tiles">
          <div className="ca-tile"><span>BUILD</span><strong>{build.build_success ? 'SUCCESS' : 'FAILURE'}</strong></div>
          <div className="ca-tile"><span>BUILD ERRORS</span><strong>{build.total_errors}</strong></div>
          <div className="ca-tile"><span>BUILD WARNINGS</span><strong>{build.total_warnings}</strong></div>
          <div className="ca-tile"><span>BUILD TIME</span><strong>{build.build_time_seconds?.toFixed(1)} s</strong></div>
        </div>
      )}

      <div className="ca-footer">
        <button type="button" className="back-link" onClick={onBack} disabled={running}>← Back to recipes</button>
        {running && <button type="button" className="btn-continue" disabled>Processing…</button>}
      </div>
    </main>
  );
}
