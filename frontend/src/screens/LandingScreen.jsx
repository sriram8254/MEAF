import React from 'react';

const STEPS = [
  ['01', 'Choose a track directly, or get one suggested', 'Pick it yourself, or answer 6 quick questions.'],
  ['02', 'MEAF Track Determination', 'Apply deterministic rules for the base track.'],
  ['03', 'MEAF Assurance Blueprint Generation', 'Tailor pillars, artifacts, evidence, gates, and reviews.'],
];

export default function LandingScreen({ onChooseTrack }) {
  return (
    <main className="landing">
      <section className="hero">
        <h1>From Intent to Assurance. Modernize with Evidence.</h1>
        <p>
          Provides an evidence-driven modernization framework spanning engineering intent, transformation, validation,
          <br />
          operations, governance, and data assurance.
        </p>
      </section>

      <section className="how">
        <p className="eyebrow">HOW IT WORKS</p>
        <div className="how-grid">
          {STEPS.map(([number, title, copy]) => (
            <article key={number}>
              <b>{number}</b>
              <h3>{title}</h3>
              <span>{copy}</span>
            </article>
          ))}
        </div>
        <div className="how-action">
          <button className="cta" onClick={onChooseTrack}>
            Begin modernization planning <span aria-hidden="true">→</span>
          </button>
        </div>
      </section>
    </main>
  );
}
