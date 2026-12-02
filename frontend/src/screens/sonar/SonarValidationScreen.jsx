import React, { useEffect, useState } from 'react';
import { runSonarValidation } from '../../sonarApi.js';

// status: 'running' | 'success' | 'failed'
export default function SonarValidationScreen({ sessionId, onDone }) {
  const [status, setStatus] = useState('running');
  const [error, setError] = useState(null);

  useEffect(() => {
    let cancelled = false;

    async function run() {
      setStatus('running');
      setError(null);
      try {
        const data = await runSonarValidation(sessionId);
        if (cancelled) return;
        const result = data.sonar_result;
        if (result && result.status === 'success') {
          setStatus('success');
        } else {
          setStatus('failed');
          setError(result?.error_message || 'SonarQube analysis did not complete successfully.');
        }
      } catch (err) {
        if (cancelled) return;
        setStatus('failed');
        setError(err.message || 'Could not reach the migration backend.');
      }
    }

    run();
    return () => {
      cancelled = true;
    };
  }, [sessionId]);

  function retry() {
    setStatus('running');
    setError(null);
    runSonarValidation(sessionId)
      .then((data) => {
        const result = data.sonar_result;
        if (result && result.status === 'success') {
          setStatus('success');
        } else {
          setStatus('failed');
          setError(result?.error_message || 'SonarQube analysis did not complete successfully.');
        }
      })
      .catch((err) => {
        setStatus('failed');
        setError(err.message || 'Could not reach the migration backend.');
      });
  }

  return (
    <main className="sonar-screen">
      <p className="eyebrow">VALIDATION</p>
      <h1>SonarQube Analysis</h1>
      <p className="intro">
        Running static analysis against the migrated Java 25 project using your existing Maven setup.
      </p>

      <section className={`sonar-status-card status-${status}`}>
        {status === 'running' && (
          <>
            <span className="sonar-status-icon spin" aria-hidden="true">⏳</span>
            <div>
              <h2>Running...</h2>
              <p>This calls the real SonarQube scan — it can take a few minutes on larger projects.</p>
            </div>
          </>
        )}
        {status === 'success' && (
          <>
            <span className="sonar-status-icon" aria-hidden="true">✓</span>
            <div>
              <h2>SonarQube Analysis Completed</h2>
              <p>Results have been pulled from your SonarQube server.</p>
            </div>
          </>
        )}
        {status === 'failed' && (
          <>
            <span className="sonar-status-icon" aria-hidden="true">✗</span>
            <div>
              <h2>SonarQube Analysis Failed</h2>
              <p>{error}</p>
            </div>
          </>
        )}
      </section>

      <div className="sonar-actions">
        {status === 'failed' && (
          <button className="btn-continue" onClick={retry}>
            Retry Analysis
          </button>
        )}
        {status === 'success' && (
          <button className="btn-continue" onClick={onDone}>
            View SonarQube Results <span aria-hidden="true">→</span>
          </button>
        )}
        {status === 'failed' && (
          <button className="btn-continue" onClick={onDone}>
            View Details <span aria-hidden="true">→</span>
          </button>
        )}
      </div>
    </main>
  );
}
