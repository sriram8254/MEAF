import React from 'react';
import { TRACKS } from '../data/tracks.js';

export default function TrackSelectScreen({
  selectedKey,
  onSelect,
  onViewInfo,
  onSuggestTrack,
  onBuild,
  onBack,
  loading,
  error,
}) {
  return (
    <main className="track-select">
      <button type="button" className="back-link page-back" onClick={onBack}>
        &larr; Back
      </button>
      <p className="eyebrow">CHOOSE TRACK</p>
      <h1>Select a track directly, or answer a short set of questions.</h1>

      <section className="suggest-banner">
        <div>
          <b>Not sure which track fits?</b>
          <span>Answer quick questions — MEAF identifies your modernization path.</span>
        </div>
        <button type="button" className="btn-dark-sm" onClick={onSuggestTrack}>
          Start assessment
        </button>
      </section>

      <div className="track-grid">
        {TRACKS.map((track) => {
          const selected = track.key === selectedKey;
          return (
            <article key={track.key} className={`track-pick-card ${selected ? 'selected' : ''}`}>
              <div className="track-pick-head">
                <span className="pill-light">TRACK {track.number}</span>
                <button
                  type="button"
                  className="info-btn"
                  aria-label={`About ${track.name}`}
                  onClick={() => onViewInfo(track.key)}
                >
                  i
                </button>
              </div>
              <button type="button" className="track-pick-body" onClick={() => onSelect(track.key)}>
                <h3>{track.name}</h3>
                <p>{track.description}</p>
              </button>
            </article>
          );
        })}
      </div>

      {error && <p className="form-error">{error}</p>}

      <hr className="divider" />

      <footer className="question-footer">
        <button type="button" className="btn-continue" disabled={loading} onClick={onBuild}>
          {loading ? 'Building…' : 'Build my pipeline'} <span aria-hidden="true">→</span>
        </button>
      </footer>
    </main>
  );
}
