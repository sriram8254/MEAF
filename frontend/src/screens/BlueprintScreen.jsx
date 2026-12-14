import React, { useState } from 'react';
import PillarBar from '../components/PillarBar.jsx';

const TABS = ['Overview', 'Artifacts', 'Evidence', 'Gates', 'Reviewers & Tools'];

export default function BlueprintScreen({ result, onRestart }) {
  const [tab, setTab] = useState('Overview');
  const { classification, pillars, required_artifacts, na_artifacts, transformation_evidence,
    validation_evidence, gates, reviewers, hardest_gate, star_b_evidence, star_c_evidence,
    tools, weighting, ai_dials } = result;

  return (
    <main className="blueprint">
      <button className="back-link page-back" onClick={onRestart}>&larr; Start a new assessment</button>
      <p className="eyebrow">YOUR MEAF BLUEPRINT</p>
      <h1>Track {classification.track_number} &middot; {classification.track} assurance plan</h1>

      <nav className="tabs">
        {TABS.map((t) => (
          <button key={t} className={`tab ${tab === t ? 'active' : ''}`} onClick={() => setTab(t)}>
            {t}
          </button>
        ))}
      </nav>

      {tab === 'Overview' && (
        <section className="tab-panel grid-2">
          <div>
            <h2>Pillar depth map</h2>
            {pillars.map((p) => <PillarBar key={p.pillar} pillar={p} />)}
            <h3>Suggested weighting</h3>
            <div className="weighting-row">
              {Object.entries(weighting).map(([k, v]) => (
                <span key={k} className="weighting-chip"><b>{k}</b>{v}</span>
              ))}
            </div>
          </div>
          <div>
            <h2>Star evidence &amp; lead review</h2>
            <div className="fact-list">
              <div><small>Star transformation evidence</small><b>{star_b_evidence}</b></div>
              <div><small>Star validation evidence</small><b>{star_c_evidence}</b></div>
              <div><small>Lead review</small><b>{result.lead_review}</b></div>
              <div><small>Hardest gate</small><b>{hardest_gate}</b></div>
            </div>
            {ai_dials && (
              <>
                <h3>AI-Assisted overlay dials (active)</h3>
                <ul className="ai-dials">
                  {ai_dials.map((d) => <li key={d}>{d}</li>)}
                </ul>
              </>
            )}
          </div>
        </section>
      )}

      {tab === 'Artifacts' && (
        <section className="tab-panel">
          <h2>Required artifacts ({required_artifacts.length} of 24)</h2>
          <div className="artifact-grid">
            {required_artifacts.map((item) => (
              <article key={item.id} className="artifact-card required">
                <b>#{item.id} {item.name}</b>
                <span>{item.purpose}</span>
              </article>
            ))}
          </div>
          <h2>Not applicable ({na_artifacts.length} of 24)</h2>
          <div className="artifact-grid">
            {na_artifacts.map((item) => (
              <article key={item.id} className="artifact-card na">
                <b>#{item.id} {item.name}</b>
                <span className="reason">{item.reason}</span>
              </article>
            ))}
          </div>
        </section>
      )}

      {tab === 'Evidence' && (
        <section className="tab-panel grid-2">
          <div>
            <h2>Transformation evidence (Pillar B)</h2>
            {transformation_evidence.map((ev) => (
              <div key={ev.id} className={`evidence-row ${ev.active ? '' : 'inactive'}`}>
                <b>{ev.starred ? '★ ' : ''}{ev.id} &middot; {ev.name}</b>
                <span>{ev.kpi}</span>
                {ev.note && <em>{ev.note}</em>}
              </div>
            ))}
          </div>
          <div>
            <h2>Validation evidence (Pillar C)</h2>
            {validation_evidence.map((ev) => (
              <div key={ev.id} className={`evidence-row ${ev.active ? '' : 'inactive'}`}>
                <b>{ev.starred ? '★ ' : ''}{ev.id} &middot; {ev.name}</b>
                <span>{ev.kpi}</span>
                {ev.note && <em>{ev.note}</em>}
              </div>
            ))}
          </div>
        </section>
      )}

      {tab === 'Gates' && (
        <section className="tab-panel">
          <h2>Five MEAF acceptance gates</h2>
          <div className="gate-list">
            {gates.map((g) => (
              <article key={g.id} className={`gate-card ${g.is_hardest ? 'hardest' : ''}`}>
                <b>{g.name} {g.is_hardest && <span className="badge">Hardest gate</span>}</b>
                <ul>
                  {g.exit_criteria.map((c) => <li key={c}>{c}</li>)}
                </ul>
              </article>
            ))}
          </div>
        </section>
      )}

      {tab === 'Reviewers & Tools' && (
        <section className="tab-panel grid-2">
          <div>
            <h2>Assurance &amp; reviewer plan</h2>
            <ul className="reviewer-list">
              {reviewers.map((r) => <li key={r}>{r}</li>)}
            </ul>
          </div>
          <div>
            <h2>Recommended tools</h2>
            {Object.entries(tools).map(([category, list]) => (
              <div key={category} className="tool-group">
                <small>{category}</small>
                <span>{list.join(', ')}</span>
              </div>
            ))}
          </div>
        </section>
      )}

    </main>
  );
}
