import React from 'react';
import { downloadUrl } from '../../codeAnalysisApi.js';

export default function DownloadScreen({ job, onBack, onRestart }) {
  const result = job.apply_result || {};
  const build = result.build || {};
  const recipes = result.recipes || [];
  const appliedCount = recipes.filter((r) => r.status === 'done').length;
  const failedCount = recipes.filter((r) => r.status === 'failed').length;

  return (
    <main className="ca-screen">
      <p className="eyebrow">Download</p>
      <h1>Your migrated project is ready.</h1>
      <p className="intro">
        {appliedCount} of {recipes.length} recipes applied successfully
        {failedCount > 0 ? `, ${failedCount} failed` : ''}. Download the updated source below.
      </p>

      <div className="ca-hero">
        <div><span>RECIPES APPLIED</span><strong>{appliedCount} / {recipes.length}</strong></div>
        <span className="ca-hero-arrow" aria-hidden="true">→</span>
        <div><span>BUILD</span><strong>{build.build_success ? 'SUCCESS' : 'FAILURE'}</strong></div>
      </div>

      {failedCount > 0 && (
        <div className="ca-note wide" style={{ borderColor: '#c53030' }}>
          <strong>Some recipes failed to apply</strong>
          <span>The zip still contains whatever changes did apply. Check the previous screen's logs for details on {failedCount === 1 ? 'the failed recipe' : `the ${failedCount} failed recipes`}.</span>
        </div>
      )}

      <section className="ca-card" style={{ textAlign: 'center', padding: '40px 24px' }}>
        <span className="ca-file-badge" style={{ margin: '0 auto 14px', width: 56, height: 64 }}>ZIP</span>
        <h2 style={{ marginBottom: 6 }}>{job.file_name?.replace(/\.zip$/i, '') || 'project'}_migrated.zip</h2>
        <p className="ca-muted-sm" style={{ marginBottom: 22 }}>Contains your project with all applied recipes and build output.</p>
        <a className="btn-continue" style={{ textDecoration: 'none', display: 'inline-block' }} href={downloadUrl(job.job_id)} download>
          Download zip
        </a>
      </section>

      <div className="ca-footer">
        <button type="button" className="back-link" onClick={onBack}>← Back to apply &amp; build</button>
        <button type="button" className="btn-continue" onClick={onRestart}>Start a new analysis</button>
      </div>
    </main>
  );
}
