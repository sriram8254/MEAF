import React, { useState } from 'react';
import Header from './components/Header.jsx';
import LandingScreen from './screens/LandingScreen.jsx';
import TrackSelectScreen from './screens/TrackSelectScreen.jsx';
import TrackInfoScreen from './screens/TrackInfoScreen.jsx';
import InterviewScreen from './screens/InterviewScreen.jsx';
import ClassificationScreen from './screens/ClassificationScreen.jsx';
import BlueprintScreen from './screens/BlueprintScreen.jsx';
import { nextKey } from './data/questions.js';
import { answersForTrack, TRACKS } from './data/tracks.js';
import { assess } from './api.js';

const FIRST_QUESTION = 'produces_running_system';
const APPLICATION_MIGRATION_TRACK = 'Application Migration';

// Streamlit is mounted by Vite at this path, so the browser remains on the
// MEAF application's port instead of navigating to Streamlit's port directly.
function openApplicationMigration() {
  window.location.assign('/code-analysis');
}

export default function App() {
  // landing | chooseTrack | trackInfo | interview | classification | blueprint
  const [page, setPage] = useState('landing');
  const [path, setPath] = useState([FIRST_QUESTION]);
  const [answers, setAnswers] = useState({});
  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [selectedTrack, setSelectedTrack] = useState(TRACKS[0].key);
  const [infoTrack, setInfoTrack] = useState(null);

  const currentKey = path[path.length - 1];

  function goToChooseTrack() {
    setResult(null);
    setError(null);
    setPage('chooseTrack');
  }

  function startInterview() {
    setPath([FIRST_QUESTION]);
    setAnswers({});
    setResult(null);
    setError(null);
    setPage('interview');
  }

  function restart() {
    setPage('landing');
    setPath([FIRST_QUESTION]);
    setAnswers({});
    setResult(null);
    setError(null);
  }

  function answer(key, value) {
    setAnswers((prev) => ({ ...prev, [key]: value }));
  }

  function goBack() {
    if (page === 'interview') {
      if (path.length > 1) {
        setPath((prev) => prev.slice(0, -1));
      } else {
        setPage('chooseTrack');
      }
    } else if (page === 'trackInfo') {
      setPage('chooseTrack');
    } else if (page === 'chooseTrack') {
      setPage('landing');
    }
  }

  async function submit(finalAnswers) {
    setLoading(true);
    setError(null);
    try {
      const data = await assess(finalAnswers);
      if (data.classification?.track === APPLICATION_MIGRATION_TRACK) {
        openApplicationMigration();
        return;
      }
      setResult(data);
      setPage('classification');
    } catch (err) {
      setError(err.message || 'Could not reach the MEAF API. Start the FastAPI server and try again.');
    } finally {
      setLoading(false);
    }
  }

  function continueInterview() {
    const following = nextKey(currentKey, answers);
    if (following) {
      setPath((prev) => [...prev, following]);
    } else {
      submit(answers);
    }
  }

  function viewTrackInfo(trackKey) {
    setInfoTrack(trackKey);
    setPage('trackInfo');
  }

  function selectTrack(trackKey) {
    if (trackKey === APPLICATION_MIGRATION_TRACK) {
      openApplicationMigration();
      return;
    }
    setSelectedTrack(trackKey);
  }

  function selectTrackAndBuild(trackKey) {
    setSelectedTrack(trackKey);
    if (trackKey === APPLICATION_MIGRATION_TRACK) {
      openApplicationMigration();
      return;
    }
    submit(answersForTrack(trackKey));
  }

  const showAvatar = page === 'classification' || page === 'blueprint';

  return (
    <>
      <Header showAvatar={showAvatar} />
      {page === 'landing' && <LandingScreen onChooseTrack={goToChooseTrack} />}
      {page === 'chooseTrack' && (
        <TrackSelectScreen
          selectedKey={selectedTrack}
          onSelect={selectTrack}
          onViewInfo={viewTrackInfo}
          onSuggestTrack={startInterview}
          onBuild={() => selectTrackAndBuild(selectedTrack)}
          onBack={goBack}
          loading={loading}
          error={error}
        />
      )}
      {page === 'trackInfo' && (
        <TrackInfoScreen
          trackKey={infoTrack}
          onBack={goBack}
          onSelect={selectTrackAndBuild}
          loading={loading}
          error={error}
        />
      )}
      {page === 'interview' && (
        <InterviewScreen
          questionKey={currentKey}
          answers={answers}
          onAnswer={answer}
          onBack={goBack}
          onContinue={continueInterview}
          loading={loading}
          error={error}
        />
      )}
      {page === 'classification' && result && (
        <ClassificationScreen
          result={result}
          onContinue={() => setPage('blueprint')}
          onRestart={restart}
          onChooseTrack={goToChooseTrack}
        />
      )}
      {page === 'blueprint' && result && (
        <BlueprintScreen result={result} onRestart={restart} />
      )}
    </>
  );
}
