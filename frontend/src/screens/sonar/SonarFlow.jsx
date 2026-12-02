import React, { useState } from 'react';
import Header from '../../components/Header.jsx';
import SonarValidationScreen from './SonarValidationScreen.jsx';
import SonarResultsScreen from './SonarResultsScreen.jsx';

// Small standalone flow, separate from App.jsx's own state machine, reached
// by full-page navigation from the migration UI:
//   /sonar-validation?session=<id>  ->  /sonar-results?session=<id> (in-place)
export default function SonarFlow({ initialPath, sessionId }) {
  const startOnResults = initialPath.startsWith('/sonar-results');
  const [page, setPage] = useState(startOnResults ? 'results' : 'validation');

  if (!sessionId) {
    return (
      <>
        <Header />
        <main className="sonar-screen">
          <p className="eyebrow">VALIDATION</p>
          <h1>SonarQube Analysis</h1>
          <p className="intro">
            No migration session was passed in. Go back to the Application Migration track,
            finish the migration, then continue from there.
          </p>
        </main>
      </>
    );
  }

  return (
    <>
      <Header />
      {page === 'validation' && (
        <SonarValidationScreen sessionId={sessionId} onDone={() => setPage('results')} />
      )}
      {page === 'results' && (
        <SonarResultsScreen sessionId={sessionId} onBack={() => setPage('validation')} />
      )}
    </>
  );
}
