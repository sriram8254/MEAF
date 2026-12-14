import React, { useState } from 'react';
import { applyLogUrl } from '../../codeAnalysisApi.js';

const RECIPE_LABEL = { pending: 'PENDING', applying: 'APPLYING', done: 'APPLIED', failed: 'FAILED', skipped: 'SKIPPED' };
const STEP_LABEL = { done: 'DONE', active: 'RUNNING', failed: 'FAILED', pending: 'WAITING', skipped: 'SKIPPED' };
const STAGE_ORDER = { queued: 0, preparing: 0, docker: 0, jdk: 1, baseline: 2, recipes: 3, final_build: 4, finished: 5 };
const FAILED_STEP = { docker: 'Docker set-up', jdk: 'JDK installation', baseline: 'Baseline build', recipe: 'OpenRewrite execution', final_build: 'Final build', runner: 'Docker runner' };

function seconds(s) {
  if (s == null) return null;
  return s < 60 ? `${Number(s).toFixed(1)} s` : `${Math.floor(s / 60)}m ${String(Math.round(s % 60)).padStart(2, '0')}s`;
}

// The five phases of the Docker run, each with a state the user can read at a glance.
function phases(result, running) {
  const recipes = result.recipes || [];
  const applied = recipes.filter((r) => r.status === 'done').length;
  const installs = result.jdks?.installs || [];
  const failureStage = result.failure?.stage;
  const install = result.install || {};
  const build = result.build || {};
  const jdk = (role) => result.jdks?.[role] ? `Java ${result.jdks[role]}` : '';
  const installText = installs.length
    ? installs.map((i) => `Java ${i.feature} ${i.status === 'cache_hit' ? '(cached)' : i.status === 'downloaded' ? '(downloaded)' : '(failed)'}`).join(' · ')
    : [result.jdks?.source, result.jdks?.rewrite, result.jdks?.target].filter(Boolean).length
      ? `Needs ${[...new Set([result.jdks.source, result.jdks.rewrite, result.jdks.target])].map((v) => `Java ${v}`).join(', ')}`
      : 'Chooses the JDKs for this project';

  const list = [
    { key: 'docker', title: 'Docker container', text: result.container ? `${result.container.name}${result.container.removed ? ' · removed after the run' : ''}` : 'Isolated container with a persistent JDK / Maven cache' },
    { key: 'jdk', title: 'JDK set-up', text: installText },
    { key: 'baseline', title: `Baseline build ${jdk('source') && `(${jdk('source')})`}`, text: install.duration_seconds != null ? `Original code · ${seconds(install.duration_seconds)}` : 'Builds the original code first' },
    { key: 'recipes', title: `OpenRewrite recipes (${jdk('rewrite')})`, text: `${applied} of ${recipes.length} applied, one at a time` },
    { key: 'final_build', title: `Final build ${jdk('target') && `(${jdk('target')})`}`, text: build.build_time_seconds != null ? `Migrated code · ${seconds(build.build_time_seconds)}` : 'Builds the migrated code' },
  ];

  const current = STAGE_ORDER[result.stage] ?? 0;
  return list.map((p, i) => {
    let state;
    if (running) {
      state = i < current ? 'done' : i === current ? 'active' : 'pending';
    } else if (p.key === 'docker') {
      state = failureStage === 'docker' || failureStage === 'runner' ? 'failed' : 'done';
    } else if (p.key === 'jdk') {
      state = installs.some((x) => x.status === 'failed') ? 'failed' : installs.length ? 'done' : 'skipped';
    } else if (p.key === 'baseline') {
      state = install.status === 'done' ? (install.success ? 'done' : 'failed') : 'skipped';
    } else if (p.key === 'recipes') {
      state = recipes.some((r) => r.status === 'failed') ? 'failed' : recipes.length && applied === recipes.length ? 'done' : 'skipped';
    } else {
      state = build.status === 'done' ? (build.build_success ? 'done' : 'failed') : 'skipped';
    }
    return { ...p, state };
  });
}

function failingLog(result) {
  const f = result.failure || {};
  if (f.stage === 'recipe' && f.recipe_index) return result.recipes?.find((r) => r.index === f.recipe_index)?.log_tail;
  if (f.stage === 'baseline') return result.install?.log_tail;
  if (f.stage === 'final_build') return result.build?.raw_output_tail;
  if (f.stage === 'jdk') return (result.jdks?.installs || []).filter((i) => i.error).map((i) => `Java ${i.feature}: ${i.error}`).join('\n');
  return null;
}

function RecipeRow({ r }) {
  return (
    <li className={`ca-recipe-row ${r.status}`}>
      <span className="ca-num">{r.index}</span>
      <span className="ca-recipe-row-main">
        <span className="mono ca-recipe-row-name">{r.name}</span>
        {r.status === 'failed' && r.summary && <span className="ca-recipe-row-why">{r.summary}</span>}
        {r.status === 'done' && (r.duration_seconds != null || r.changed_files) && (
          <span className="ca-muted-sm">
            {seconds(r.duration_seconds)}{r.changed_files ? ` · ${r.changed_files} file${r.changed_files === 1 ? '' : 's'} changed` : ''}
          </span>
        )}
      </span>
      {r.status === 'applying' && <span className="ca-spinner ca-spinner-dark" />}
      <em className={`ca-status-pill ${r.status}`}>{RECIPE_LABEL[r.status] || r.status}</em>
    </li>
  );
}

function FailureSummary({ jobId, result }) {
  const [open, setOpen] = useState(false);
  const f = result.failure;
  const log = failingLog(result);
  return (
    <section className="ca-card ca-card-error ca-failure" role="alert">
      <h2>What went wrong</h2>
      <dl className="ca-kv">
        {f.recipe_name && (<><dt>Recipe</dt><dd className="mono">{f.recipe_name}</dd></>)}
        <dt>Failed step</dt><dd>{FAILED_STEP[f.stage] || f.stage || 'Unknown'}</dd>
        {f.explanation && (<><dt>Explanation</dt><dd>{f.explanation}</dd></>)}
        {f.summary && (<><dt>Error</dt><dd className="mono ca-failure-error">{f.summary}</dd></>)}
      </dl>
      <div className="ca-toolbar">
        {log && <button type="button" className="ca-textbtn" onClick={() => setOpen((v) => !v)} aria-expanded={open}>{open ? 'Hide technical details' : 'Show technical details'}</button>}
        <a className="ca-textbtn" href={applyLogUrl(jobId)} target="_blank" rel="noreferrer">Open the full build log</a>
      </div>
      {open && log && <pre className="ca-json ca-log">{log}</pre>}
    </section>
  );
}

// Live view of the Docker Apply & Build run, then a clear success or failure summary.
export default function ApplyBuildScreen({ job, error, busy, onBack, onRetry, onContinue }) {
  const stage = job.apply;
  const result = job.apply_result || {};
  const recipes = result.recipes || [];
  const running = stage.status === 'running';
  const failed = stage.status === 'failed';
  const succeeded = stage.status === 'done';
  const build = result.build;
  const steps = phases(result, running);
  const doneSteps = steps.filter((s) => s.state === 'done').length;
  const recipeShare = recipes.length ? recipes.filter((r) => r.status === 'done').length / recipes.length : 0;
  const pct = succeeded ? 100 : Math.min(98, Math.round(((doneSteps + (result.stage === 'recipes' ? recipeShare : 0)) / steps.length) * 100));
  const failure = result.failure;

  return (
    <main className="ca-screen">
      <p className="eyebrow">Apply &amp; build</p>
      <h1>
        {running && 'Applying recipes and building the project…'}
        {succeeded && 'Recipes applied and the migrated project builds.'}
        {failed && (failure?.title || 'Apply & build did not complete.')}
      </h1>
      <p className="intro">
        {running
          ? `${result.stage_label || 'Starting'}. Everything runs in an isolated Docker container: JDK set-up, a baseline build, one OpenRewrite recipe at a time, then a final build.`
          : succeeded
            ? `All ${recipes.length} recipe${recipes.length === 1 ? '' : 's'} applied and the final build succeeded in ${seconds(result.duration_seconds)}.`
            : 'Nothing after the failed step was run. Review the reason below; the technical details and the full build log are available if you need them.'}
      </p>

      {failure && <FailureSummary jobId={job.job_id} result={result} />}

      <section className="ca-card">
        <div className="ca-progress-row"><strong>Progress</strong><strong className="ca-teal">{failed ? 'Stopped' : `${pct}%`}</strong></div>
        <div className={`ca-bar${failed ? ' failed' : ''}`}><div className="ca-bar-fill" style={{ width: `${failed ? Math.max(pct, 4) : pct}%` }} /></div>
        <ol className="ca-steps">
          {steps.map((s) => (
            <li key={s.key} className={`ca-step ${s.state}`}>
              <span className="ca-step-dot">{s.state === 'done' ? '✓' : s.state === 'failed' ? '!' : ''}</span>
              <div><strong>{s.title}</strong><span>{s.text}</span></div>
              <em>{STEP_LABEL[s.state]}</em>
            </li>
          ))}
        </ol>
      </section>

      {recipes.length > 0 && (
        <section className="ca-card">
          <div className="ca-progress-row">
            <strong>Recipes</strong>
            <span className="ca-muted-sm">{recipes.filter((r) => r.status === 'done').length} / {recipes.length} applied</span>
          </div>
          {recipes.reduce((acc, r) => {
            const last = acc[acc.length - 1];
            if (!last || last.label !== r.target_label) acc.push({ label: r.target_label, rows: [] });
            acc[acc.length - 1].rows.push(r);
            return acc;
          }, []).map((g) => (
            <div key={`${g.label}-${g.rows[0].index}`}>
              <h3 className="ca-sub ca-group-label">{g.label}</h3>
              <ol className="ca-recipes ca-recipes-status">
                {g.rows.map((r) => <RecipeRow key={r.index} r={r} />)}
              </ol>
            </div>
          ))}
        </section>
      )}

      {build?.status === 'done' && (
        <div className="ca-tiles">
          <div className="ca-tile"><span>FINAL BUILD</span><strong>{build.build_success ? 'SUCCESS' : 'FAILURE'}</strong></div>
          <div className="ca-tile"><span>COMPILE ERRORS</span><strong>{build.total_errors}</strong></div>
          <div className="ca-tile"><span>WARNINGS</span><strong>{build.total_warnings}</strong></div>
          <div className="ca-tile"><span>BUILD TIME</span><strong>{seconds(build.build_time_seconds) || '-'}</strong></div>
        </div>
      )}

      {error && <p className="ca-error">{error}</p>}
      <div className="ca-footer">
        <button type="button" className="back-link" onClick={onBack} disabled={running}>← Back to recipes</button>
        {running && <button type="button" className="btn-continue" disabled><span className="ca-spinner" /> Processing…</button>}
        {succeeded && <button type="button" className="btn-continue" onClick={onContinue}>Continue to download</button>}
        {failed && (
          <span className="ca-footer-actions">
            {result.download_available && <button type="button" className="ca-textbtn" onClick={onContinue}>Download the partial result</button>}
            <button type="button" className="btn-continue" onClick={onRetry} disabled={busy}>{busy ? 'Starting…' : 'Run again'}</button>
          </span>
        )}
      </div>
    </main>
  );
}
