import React from 'react';
import { downloadUrl } from '../../codeAnalysisApi.js';

export default function DownloadScreen({ job, onBack, onRestart }) {
  const result = job.apply_result || {};
  const build = result.build || {};
  const recipes = result.recipes || [];
  const appliedCount = recipes.filter((r) => r.status === 'done').length;
  const failedCount = recipes.filter((r) => r.status === 'failed').length;
  const complete = job.apply?.status === 'done';
  const base = job.file_name?.replace(/\.zip$/i, '') || 'project';
  const fileName = `${base}${complete ? '_migrated' : '_partially_migrated'}.zip`;
  const buildText = build.status === 'done' ? (build.build_success ? 'SUCCESS' : 'FAILURE') : 'NOT RUN';

  return (
    <main className="ca-screen">
      <p className="eyebrow">Download</p>
      <h1>{complete ? 'Your migrated project is ready.' : 'The migration did not complete.'}</h1>
      <p className="intro">
        {complete
          ? `All ${recipes.length} recipe${recipes.length === 1 ? '' : 's'} were applied and the migrated project builds.`
          : `${appliedCount} of ${recipes.length} recipes were applied before the run stopped${failedCount ? ` (${failedCount} failed)` : ''}. `
            + 'The download contains the project in that intermediate state; it is not a finished migration.'}
      </p>

      <div className="ca-hero">
        <div><span>RECIPES APPLIED</span><strong>{appliedCount} / {recipes.length}</strong></div>
        <span className="ca-hero-arrow" aria-hidden="true">→</span>
        <div><span>FINAL BUILD</span><strong>{buildText}</strong></div>
      </div>

      {!complete && (
        <div className="ca-note wide ca-warn" role="alert">
          <strong>Partial result</strong>
          <span>{result.failure?.title || 'Apply & build stopped early.'} Go back to Apply &amp; build for the reason and the build log.</span>
        </div>
      )}

      {result.download_available ? (
        <section className="ca-card ca-download">
          <span className="ca-file-badge">ZIP</span>
          <h2>{fileName}</h2>
          <p className="ca-muted-sm">The project folder after Apply &amp; build, including the Maven build output.</p>
          <a className="btn-continue ca-download-link" href={downloadUrl(job.job_id)} download>Download zip</a>
        </section>
      ) : (
        <p className="ca-error">No project is available for download for this run.</p>
      )}

      <div className="ca-footer">
        <button type="button" className="back-link" onClick={onBack}>← Back to apply &amp; build</button>
        <button type="button" className="btn-continue" onClick={onRestart}>Start a new analysis</button>
      </div>
    </main>
  );
}
