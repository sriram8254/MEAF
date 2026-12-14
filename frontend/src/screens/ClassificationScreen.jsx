import React from 'react';

export default function ClassificationScreen({ result, onContinue, onRestart, onChooseTrack }) {
  const { classification } = result;
  const dataOn = classification.data_assurance === 'ON';

  return (
    <main className="classification">
      <button className="back-link page-back" onClick={onRestart}>&larr; Start over</button>
      <p className="eyebrow">YOUR MEAF CLASSIFICATION</p>
      <h1>Your modernization path is ready.</h1>
      <p className="intro">Based on your answers, the deterministic MEAF rules selected the following assurance pipeline.</p>

      <section className="track-card">
        <span className="pill-on-dark">BASE TRACK SELECTED</span>
        <h2>Track {classification.track_number} &middot; {classification.track}</h2>
        <p>{classification.track_description}</p>
      </section>

      <section className={`data-card ${dataOn ? 'on' : 'off'}`}>
        <span className="pill-light">DATA ASSURANCE</span>
        <h2>{dataOn ? 'ON' : 'OFF'} <em>{dataOn ? 'DATA IN SCOPE' : 'NO DATA'}</em></h2>
        <p>
          {dataOn
            ? 'Data artifacts, B7, C8, and reconciliation controls are added because data moves or changes.'
            : 'No data moves or changes in this project.'}
        </p>
      </section>

      <section className="why">
        <h2>Why this was selected</h2>
        <hr className="divider" />
        <div className="why-row">
          <div className="why-list">
            {classification.rationale.map((line) => (
              <p key={line}><i aria-hidden="true">✓</i>{line}</p>
            ))}
          </div>
          <div className="classification-actions">
            <button className="btn-continue" onClick={onContinue}>
              Build my pipeline <span aria-hidden="true">→</span>
            </button>
            <button className="btn-continue choose-track-action" onClick={onChooseTrack}>
              Choose another track
            </button>
          </div>
        </div>
      </section>
    </main>
  );
}
