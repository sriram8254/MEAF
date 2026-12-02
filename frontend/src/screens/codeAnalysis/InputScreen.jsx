import React, { useEffect, useRef, useState } from 'react';

const SOURCE_LANGUAGES = ['Java'];

function formatSize(bytes) {
  return bytes > 1024 * 1024 ? `${(bytes / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

export default function InputScreen({ initial, busy, error, onAnalyze, onBack }) {
  const [sourceLanguage, setSourceLanguage] = useState(initial?.sourceLanguage || 'Java');
  const [file, setFile] = useState(initial?.file || null);
  const [dragging, setDragging] = useState(false);
  const [fileError, setFileError] = useState(null);
  const [showErrorNotification, setShowErrorNotification] = useState(false);
  const inputRef = useRef(null);

  useEffect(() => {
    if (!error) {
      setShowErrorNotification(false);
      return undefined;
    }

    setShowErrorNotification(true);
    const timeout = setTimeout(() => setShowErrorNotification(false), 5000);
    return () => clearTimeout(timeout);
  }, [error]);

  function pick(f) {
    if (!f) return;
    if (!f.name.toLowerCase().endsWith('.zip')) {
      setFileError('Please upload your project as a .zip file.');
      return;
    }
    setFileError(null);
    setFile(f);
  }

  const ready = file && !busy;

  return (
    <main className="ca-screen">
      {error && showErrorNotification && (
        <div className="ca-error-notification" role="alert" aria-live="assertive">
          Analysis failed. Please try again later.
        </div>
      )}
      <button type="button" className="back-link page-back" onClick={onBack} disabled={busy}>← Back</button>
      <p className="eyebrow">Code analysis</p>
      <h1>Tell us what you’re migrating.</h1>
      <p className="intro">The analysis agent reads your source code, detects its language and framework versions, then suggests migration targets that fit it.</p>

      <div className="ca-grid-2">
        <section className="ca-card">
          <span className="ca-pill">1 · Source</span>
          <h2>Source code</h2>
          <p className="ca-muted">Choose the language and upload the code to analyze.</p>

          <label className="ca-label">Source language *</label>
          <select className="ca-select" value={sourceLanguage} onChange={(e) => setSourceLanguage(e.target.value)} disabled={busy}>
            {SOURCE_LANGUAGES.map((l) => <option key={l}>{l}</option>)}
          </select>

          <label className="ca-label">Source code *</label>
          <input ref={inputRef} type="file" accept=".zip" hidden onChange={(e) => pick(e.target.files?.[0])} />
          {!file ? (
            <div
              className={`ca-drop${dragging ? ' dragging' : ''}`}
              onClick={() => inputRef.current?.click()}
              onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
              onDragLeave={() => setDragging(false)}
              onDrop={(e) => { e.preventDefault(); setDragging(false); pick(e.dataTransfer.files?.[0]); }}
              role="button"
              tabIndex={0}
            >
              <span className="ca-drop-icon" aria-hidden="true">↑</span>
              <strong>Drag &amp; drop your project .zip here</strong>
              <span className="ca-link">or Browse files</span>
              <span className="ca-muted-sm">Accepted: .zip — max 100 MB</span>
            </div>
          ) : (
            <div className="ca-file">
              <span className="ca-file-badge">ZIP</span>
              <div className="ca-file-meta">
                <strong>{file.name}</strong>
                <span className="ca-muted-sm">{formatSize(file.size)} · ready to analyze</span>
              </div>
              <span className="ca-check" aria-hidden="true">✓</span>
              <div className="ca-file-actions">
                <button type="button" className="ca-textbtn" disabled={busy} onClick={() => inputRef.current?.click()}>Replace file</button>
                <button type="button" className="ca-textbtn muted" disabled={busy} onClick={() => setFile(null)}>Remove</button>
              </div>
            </div>
          )}
          {fileError && <p className="ca-error">{fileError}</p>}
        </section>

        <section className="ca-card">
          <span className="ca-pill">2 · Target</span>
          <h2>Chosen after analysis</h2>
          <p className="ca-muted">There is no fixed list of targets. They depend on what is in your code.</p>
          <ol className="ca-next">
            <li><strong>Analyze</strong><span>Detect the language, build tool, frameworks and their versions.</span></li>
            <li><strong>Suggest targets</strong><span>Offer the upgrades that make sense for what was found (runtime, framework, tests, Jakarta…), or enter your own.</span></li>
            <li><strong>Find recipes</strong><span>Search the OpenRewrite repositories for the recipe that matches your choice.</span></li>
          </ol>
          <div className="ca-note">
            <strong>Recipe source</strong>
            <code>openrewrite / * (discovered per target)</code>
          </div>
        </section>
      </div>

      <div className="ca-footer">
        <button
          type="button"
          className="btn-continue"
          disabled={!ready}
          onClick={() => onAnalyze({ file, sourceLanguage })}
        >
          {busy ? (<><span className="ca-spinner" /> Analyzing source code…</>) : 'Analyze source code'}
        </button>
      </div>
      {busy && <p className="ca-muted-sm ca-right">Reading your project — this can take a few minutes for larger codebases.</p>}
    </main>
  );
}
