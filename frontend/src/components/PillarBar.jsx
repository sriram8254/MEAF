import React from 'react';

const WEIGHT = {
  heavy: 3,
  medium: 2,
  light: 1,
};

function weightOf(depth) {
  const d = depth.toLowerCase();
  if (d.startsWith('n/a')) return 0;
  if (d.includes('heavy')) return WEIGHT.heavy;
  if (d.includes('medium')) return WEIGHT.medium;
  if (d.includes('light')) return WEIGHT.light;
  return 2;
}

export default function PillarBar({ pillar }) {
  const w = weightOf(pillar.depth);
  return (
    <div className="pillar-row">
      <div className="pillar-row-head">
        <b>{pillar.label}</b>
        <span className={`depth-chip depth-${w}`}>{pillar.depth}</span>
      </div>
      <div className="pillar-track" aria-hidden="true">
        <div className={`pillar-fill fill-${w}`} style={{ width: `${(w / 3) * 100}%` }} />
      </div>
      {pillar.note ? <span className="pillar-note">{pillar.note}</span> : null}
    </div>
  );
}
