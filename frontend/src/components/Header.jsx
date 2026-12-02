import React from 'react';

export default function Header({ showAvatar = false }) {
  return (
    <header className="app-header">
      <div className="brand">
        <span className="brand-mark" aria-hidden="true">M</span>
        <strong>Modernization Engineering Assurance Framework</strong>
      </div>
      {showAvatar && <span className="avatar" aria-hidden="true">JD</span>}
    </header>
  );
}
