import React from 'react';
import { createRoot } from 'react-dom/client';
import App from './App.jsx';
import SonarFlow from './screens/sonar/SonarFlow.jsx';
import CodeAnalysisFlow from './screens/codeAnalysis/CodeAnalysisFlow.jsx';
import './styles.css';

// Minimal path-based entry point: /code-analysis renders the Application Migration flow,
// /sonar-validation and /sonar-results the SonarQube flow, everything else the guided pipeline.
function Root() {
  const path = window.location.pathname;
  const isSonarRoute = path.startsWith('/sonar-validation') || path.startsWith('/sonar-results');

  if (path.startsWith('/code-analysis')) {
    return <CodeAnalysisFlow />;
  }

  if (isSonarRoute) {
    const sessionId = new URLSearchParams(window.location.search).get('session');
    return <SonarFlow initialPath={path} sessionId={sessionId} />;
  }

  return <App />;
}

createRoot(document.getElementById('root')).render(<Root />);
