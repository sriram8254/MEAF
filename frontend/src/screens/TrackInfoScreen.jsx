import React from 'react';
import { trackByKey } from '../data/tracks.js';

export default function TrackInfoScreen({ trackKey, onBack, onSelect, loading, error }) {
  const track = trackByKey(trackKey);
  if (!track) return null;

  return (
    <main className="track-info">
      <button type="button" className="back-link page-back" onClick={onBack}>
        &larr; Back to all tracks
      </button>

      <span className="pill-light track-info-badge">TRACK {track.number}</span>
      <h1>{track.name}</h1>
      <p className="track-info-desc">{track.description}</p>

      <p className="eyebrow eyebrow-sm">RISK CENTER</p>
      <p className="track-info-risk">{track.riskCenter}</p>

      <p className="eyebrow eyebrow-sm">WHY TEAMS CHOOSE THIS TRACK</p>
      <div className="why-list">
        {track.whyChoose.map((line) => (
          <p key={line}><i aria-hidden="true">✓</i>{line}</p>
        ))}
      </div>

      {error && <p className="form-error">{error}</p>}

      <hr className="divider" />

      <footer className="question-footer">
        <button
          type="button"
          className="btn-continue"
          disabled={loading}
          onClick={() => onSelect(track.key)}
        >
          {loading ? 'Building…' : 'Select this track'}
        </button>
      </footer>
    </main>
  );
}
