import React from 'react';

export default function ProgressBar({ current, total, stepLabel }) {
  const pct = Math.round((current / total) * 100);
  return (
    <div className="progress-wrap">
      <p className="step-count">STEP {String(current).padStart(2, '0')} OF {String(total).padStart(2, '0')}</p>
      <p className="step-label">{stepLabel}</p>
      <div className="progress-track" aria-hidden="true">
        <div className="progress-fill" style={{ width: `${pct}%` }} />
      </div>
    </div>
  );
}
