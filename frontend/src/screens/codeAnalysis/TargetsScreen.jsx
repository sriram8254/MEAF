import React, { useEffect, useMemo, useRef, useState } from 'react';
import { validateTargets } from '../../codeAnalysisApi.js';

const ORIGIN_LABEL = {
  catalog: 'Curated',
  llm: 'AI-suggested · unverified until the recipe search',
  custom: 'Custom',
};

// categories -> technologies -> options. A technology is one "set": you pick at most one option in it.
function buildGroups(targets) {
  const cats = [];
  targets.forEach((t) => {
    let cat = cats.find((c) => c.category === t.category);
    if (!cat) { cat = { category: t.category, techs: [] }; cats.push(cat); }
    let tech = cat.techs.find((x) => x.group === t.technology.toLowerCase());
    if (!tech) {
      tech = { group: t.technology.toLowerCase(), technology: t.technology, current: t.from_label, items: [] };
      cat.techs.push(tech);
    }
    tech.items.push(t);
  });
  return cats;
}

function Option({ t, checked, flagged, onToggle }) {
  return (
    <button
      type="button"
      role="radio"
      aria-checked={checked}
      className={`ca-target${checked ? ' selected' : ''}${flagged ? ' flagged' : ''}`}
      onClick={onToggle}
    >
      <span className="ca-radio" aria-hidden="true" />
      <span className="ca-target-body">
        <span className="ca-target-top">
          <strong>{t.label}</strong>
          {t.recommended && <span className="ca-pill">RECOMMENDED</span>}
          <span className={`ca-pill ca-conf ${t.confidence}`}>{t.confidence.toUpperCase()}</span>
        </span>
        {t.rationale && <span className="ca-target-why">{t.rationale}</span>}
        {t.description && <span className="ca-muted-sm">{t.description}</span>}
        <span className={`ca-origin ${t.origin}`}>{ORIGIN_LABEL[t.origin] || t.origin}</span>
      </span>
    </button>
  );
}

const EMPTY_CUSTOM = { technology: '', toVersion: '', fromVersion: '' };

export default function TargetsScreen({ job, error, busy, onBack, onRefresh, onFindRecipes }) {
  const status = job.targets?.status;
  const loading = status === 'running' || status === 'idle';
  const suggestions = job.target_suggestions;
  const targets = suggestions?.targets || [];
  const cats = useMemo(() => buildGroups(targets), [targets]);

  const [picked, setPicked] = useState({});          // technology group -> target id (at most one each)
  const [customs, setCustoms] = useState([]);
  const [form, setForm] = useState(EMPTY_CUSTOM);
  const [showCustom, setShowCustom] = useState(false);
  const [check, setCheck] = useState({ ok: false, issues: [], pending: false, failed: null });
  const seq = useRef(0);

  const pickedIds = Object.values(picked);
  const count = pickedIds.length + customs.length;
  const byId = Object.fromEntries(targets.map((t) => [t.id, t]));

  // Live compatibility check (server owns the rules: Spring Boot 3 needs Java 17, one option per technology, ...)
  useEffect(() => {
    if (!count) { setCheck({ ok: false, issues: [], pending: false, failed: null }); return undefined; }
    const mine = ++seq.current;
    setCheck((c) => ({ ...c, pending: true, failed: null }));
    const id = setTimeout(async () => {
      try {
        const res = await validateTargets(job.job_id, { targetIds: pickedIds, customTargets: customs });
        if (mine === seq.current) setCheck({ ok: res.ok, issues: res.issues, pending: false, failed: null });
      } catch (err) {
        if (mine === seq.current) setCheck({ ok: false, issues: [], pending: false, failed: err.message });
      }
    }, 250);
    return () => clearTimeout(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [JSON.stringify(pickedIds), JSON.stringify(customs), job.job_id]);

  const flaggedIds = new Set(check.issues.filter((i) => i.level !== 'info').flatMap((i) => i.target_ids));

  function toggle(t) {
    setPicked((p) => {
      const next = { ...p };
      if (next[t.technology.toLowerCase()] === t.id) delete next[t.technology.toLowerCase()];
      else next[t.technology.toLowerCase()] = t.id;
      return next;
    });
  }

  function useRecommended() {
    const next = {};
    targets.filter((t) => t.recommended).forEach((t) => { next[t.technology.toLowerCase()] = t.id; });
    setPicked(next);
  }

  const customReady = form.technology.trim() && form.toVersion.trim();
  function addCustom() {
    if (!customReady) return;
    setCustoms((c) => [...c, { technology: form.technology.trim(), toVersion: form.toVersion.trim(), fromVersion: form.fromVersion.trim() }]);
    setForm(EMPTY_CUSTOM);
  }

  const canGo = !busy && count > 0 && !check.pending && !check.failed && check.ok;
  const hasRecommended = targets.some((t) => t.recommended);
  const notes = (suggestions?.notes || '').split('\n').filter(Boolean);

  return (
    <main className="ca-screen">
      <button type="button" className="back-link page-back" onClick={onBack}>← Back to analysis</button>
      <p className="eyebrow">Migration targets</p>
      <h1>What do you want to migrate to?</h1>
      <p className="intro">
        Pick <strong>one option per technology</strong>, and as many technologies as you like. For example one Java
        version <em>and</em> one Jakarta EE level. Options come from what the agent found in {job.file_name}.
      </p>

      {suggestions?.detected?.length > 0 && (
        <p className="ca-muted-sm ca-detected">
          <span>Detected:</span>{suggestions.detected.map((d) => <code key={d}>{d}</code>)}
        </p>
      )}
      {suggestions?.apply_warning && (
        <div className="ca-note wide ca-warn"><strong>Heads up</strong><span>{suggestions.apply_warning}</span></div>
      )}

      {loading && (
        <section className="ca-card ca-loading">
          <span className="ca-spinner ca-spinner-dark" />
          <div><strong>Working out which migrations fit your project…</strong><span className="ca-muted-sm">This usually takes a few seconds.</span></div>
        </section>
      )}

      {status === 'failed' && (
        <section className="ca-card ca-card-error">
          <h2>Couldn’t suggest targets automatically</h2>
          <p className="ca-muted-sm">{job.targets.error}</p>
          <button type="button" className="ca-textbtn" onClick={onRefresh}>Try again</button>
          <p className="ca-muted-sm">You can still add a target yourself below.</p>
        </section>
      )}

      {status === 'done' && (
        <>
          {notes.length > 0 && (
            <div className="ca-note wide">
              <strong>Things to check</strong>
              <ul className="ca-notes-list">{notes.map((n) => <li key={n}>{n}</li>)}</ul>
            </div>
          )}
          <div className="ca-toolbar">
            {hasRecommended && <button type="button" className="ca-textbtn" onClick={useRecommended}>★ Use recommended</button>}
            {count > 0 && <button type="button" className="ca-textbtn" onClick={() => { setPicked({}); setCustoms([]); }}>Clear selection</button>}
            <button type="button" className="ca-textbtn" onClick={onRefresh}>↻ Re-run suggestions</button>
          </div>

          {cats.map((c) => (
            <section key={c.category} className="ca-target-group">
              <h2 className="ca-list-title">{c.category}</h2>
              {c.techs.map((tech) => (
                <div key={tech.group} className="ca-tech">
                  <div className="ca-tech-head">
                    <strong>{tech.technology}</strong>
                    {tech.current && <span className="ca-muted-sm">currently <code>{tech.current}</code></span>}
                    <span className="ca-muted-sm ca-tech-hint">{tech.items.length > 1 ? 'choose one' : 'optional'}</span>
                  </div>
                  <div className="ca-targets" role="radiogroup" aria-label={tech.technology}>
                    {tech.items.map((t) => (
                      <Option key={t.id} t={t} checked={picked[tech.group] === t.id} flagged={flaggedIds.has(t.id)} onToggle={() => toggle(t)} />
                    ))}
                  </div>
                </div>
              ))}
            </section>
          ))}
        </>
      )}

      <section className="ca-card ca-custom">
        <button type="button" className="ca-custom-toggle" onClick={() => setShowCustom((v) => !v)} aria-expanded={showCustom}>
          <strong>+ Add a target that isn’t listed</strong>
          <span className="ca-muted-sm">Name any technology and version. The recipe agent will look for a matching OpenRewrite recipe.</span>
        </button>
        {showCustom && (
          <div className="ca-custom-fields">
            <div>
              <label className="ca-label" htmlFor="ct-tech">Technology *</label>
              <input id="ct-tech" className="ca-select" placeholder="e.g. Quarkus, Flyway" value={form.technology}
                onChange={(e) => setForm({ ...form, technology: e.target.value })} />
            </div>
            <div>
              <label className="ca-label" htmlFor="ct-to">Target version *</label>
              <input id="ct-to" className="ca-select" placeholder="e.g. 3.15" value={form.toVersion}
                onChange={(e) => setForm({ ...form, toVersion: e.target.value })} />
            </div>
            <div>
              <label className="ca-label" htmlFor="ct-from">Current version</label>
              <input id="ct-from" className="ca-select" placeholder="optional" value={form.fromVersion}
                onChange={(e) => setForm({ ...form, fromVersion: e.target.value })} />
            </div>
            <button type="button" className="btn-continue ca-add" disabled={!customReady} onClick={addCustom}>Add</button>
          </div>
        )}
      </section>

      {/* Selection summary + compatibility check */}
      <section className="ca-card ca-summary" aria-live="polite">
        <div className="ca-progress-row">
          <strong>Your migration</strong>
          <span className="ca-muted-sm">{count ? `${count} target${count > 1 ? 's' : ''}` : 'nothing selected yet'}</span>
        </div>
        {count > 0 && (
          <div className="ca-chips">
            {pickedIds.map((id) => (
              <span key={id} className="ca-chip">
                {byId[id]?.label}
                <button type="button" aria-label={`Remove ${byId[id]?.label}`} onClick={() => toggle(byId[id])}>×</button>
              </span>
            ))}
            {customs.map((c, i) => (
              <span key={`${c.technology}-${i}`} className="ca-chip custom">
                {c.technology} {c.toVersion}
                <button type="button" aria-label={`Remove ${c.technology}`} onClick={() => setCustoms((all) => all.filter((_, j) => j !== i))}>×</button>
              </span>
            ))}
          </div>
        )}
        {check.pending && <p className="ca-muted-sm">Checking compatibility…</p>}
        {check.failed && <p className="ca-error">Couldn’t check compatibility: {check.failed}</p>}
        {!check.pending && check.issues.length > 0 && (
          <ul className="ca-issues">
            {check.issues.map((i, k) => (
              <li key={k} className={`ca-issue ${i.level}`}>
                <em>{i.level === 'error' ? 'FIX' : i.level === 'warning' ? 'NOTE' : 'INFO'}</em>{i.message}
              </li>
            ))}
          </ul>
        )}
        {!count && <p className="ca-muted-sm">Choose at least one option above. Recipes are applied in a safe order (runtime first, then frameworks).</p>}
      </section>

      {error && <p className="ca-error">{error}</p>}
      <div className="ca-footer">
        <button type="button" className="back-link" onClick={onBack}>← Back to analysis</button>
        <button type="button" className="btn-continue" disabled={!canGo} onClick={() => onFindRecipes({ targetIds: pickedIds, customTargets: customs })}>
          {busy ? 'Starting…' : count ? `Find recipes for ${count} target${count > 1 ? 's' : ''}` : 'Select a target'}
        </button>
      </div>
    </main>
  );
}
