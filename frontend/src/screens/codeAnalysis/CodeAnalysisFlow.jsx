import React, { useEffect, useRef, useState } from 'react';
import Header from '../../components/Header.jsx';
import InputScreen from './InputScreen.jsx';
import VersionsScreen from './VersionsScreen.jsx';
import TargetsScreen from './TargetsScreen.jsx';
import RecipeProgressScreen from './RecipeProgressScreen.jsx';
import RecipeResultScreen from './RecipeResultScreen.jsx';
import RecipesScreen from './RecipesScreen.jsx';
import ApplyBuildScreen from './ApplyBuildScreen.jsx';
import DownloadScreen from './DownloadScreen.jsx';
import { getJob, getRecipes, refreshTargets, startAnalysis, startApply, startRecipeSearch } from '../../codeAnalysisApi.js';
import './codeAnalysis.css';

const POLL_MS = 2000;
const MAX_MISSES = 5;          // consecutive failed polls (~10 s) before giving up
const JOB_GONE = 'This job no longer exists on the server (the backend was probably restarted). Start a new analysis.';

// input -> versions -> targets -> recipeProgress -> recipeResult -> recipes -> apply -> download
export default function CodeAnalysisFlow() {
  const [page, setPage] = useState('input');
  const [form, setForm] = useState(null);
  const [job, setJob] = useState(null);
  const [recipes, setRecipes] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [connection, setConnection] = useState(null);
  const timer = useRef(null);

  const stopPolling = () => { clearInterval(timer.current); timer.current = null; };
  useEffect(() => stopPolling, []);

  // Polls the job until `pick(job)` reports a terminal state. Short network blips are retried;
  // a 404 means the in-memory job is gone (backend restart), which no retry can fix.
  function poll(jobId, pick, onDone) {
    stopPolling();
    let misses = 0;
    let inFlight = false;
    timer.current = setInterval(async () => {
      if (inFlight) return;
      inFlight = true;
      try {
        const data = await getJob(jobId);
        misses = 0;
        setConnection(null);
        setJob(data);
        const stage = pick(data);
        if (stage.status === 'done' || stage.status === 'failed') {
          stopPolling();
          onDone(data, stage);
        }
      } catch (err) {
        if (err.status === 404) {
          stopPolling();
          setBusy(false);
          setConnection(null);
          setError(JOB_GONE);
        } else if (++misses >= MAX_MISSES) {
          stopPolling();
          setBusy(false);
          setConnection(null);
          setError(`${err.message} Status updates stopped; reload the page to try again.`);
        } else {
          setConnection('Lost the connection to the MEAF backend — retrying…');
        }
      } finally {
        inFlight = false;
      }
    }, POLL_MS);
  }

  async function analyze(values) {
    setForm(values);
    setBusy(true);
    setError(null);
    try {
      const { job_id } = await startAnalysis(values.file, values);
      poll(job_id, (j) => j.analysis, (data, stage) => {
        setBusy(false);
        if (stage.status === 'done') {
          setPage('versions');
          // Target discovery keeps running on the server while the user reads the version table.
          poll(job_id, (j) => j.targets, () => {});
        } else {
          setError(stage.error || 'Version analysis failed.');
        }
      });
    } catch (err) {
      setBusy(false);
      setError(err.message);
    }
  }

  async function retryTargets() {
    setError(null);
    try {
      await refreshTargets(job.job_id);
      setJob((j) => ({ ...j, targets: { ...j.targets, status: 'running', error: null } }));
      poll(job.job_id, (j) => j.targets, () => {});
    } catch (err) {
      setError(err.message);
    }
  }

  async function pickRecipes(selection) {
    setError(null);
    setRecipes(null);
    setBusy(true);
    try {
      await startRecipeSearch(job.job_id, selection);
      setJob(await getJob(job.job_id));          // never show the previous search's results on the next screen
      setPage('recipeProgress');
      poll(job.job_id, (j) => j.recipe_search, (data, stage) => {
        if (stage.status === 'done') setPage('recipeResult');
        // on failure the progress screen renders the error + retry
      });
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  // Re-run the same selection (suggested ids + the custom ones, rebuilt from what the server stored).
  function retrySearch() {
    const chosen = job.selected_targets || [];
    pickRecipes({
      targetIds: chosen.filter((t) => t.origin !== 'custom').map((t) => t.id),
      customTargets: chosen.filter((t) => t.origin === 'custom')
        .map((t) => ({ technology: t.technology, toVersion: t.to_version, fromVersion: t.from_version })),
    });
  }

  async function viewRecipes() {
    setBusy(true);
    setError(null);
    try {
      setRecipes(await getRecipes(job.job_id));
      setPage('recipes');
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  // Starts Apply & Build and stays on the apply screen until it finishes; the screen then shows a
  // success or failure summary. The download screen is only reached on request.
  async function applyRecipes() {
    setBusy(true);
    setError(null);
    try {
      await startApply(job.job_id);
      setJob(await getJob(job.job_id));          // fresh state: no stale result from an earlier run
      setPage('apply');
      poll(job.job_id, (j) => j.apply, (data) => setJob(data));
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  function chooseTargets() {
    setError(null);
    setPage('targets');
    if (job?.targets?.status === 'running' || job?.targets?.status === 'idle') {
      poll(job.job_id, (j) => j.targets, () => {});
    } else {
      stopPolling();
    }
  }

  function backTo(target) {
    stopPolling();
    setError(null);
    setConnection(null);
    setPage(target);
  }

  return (
    <>
      <Header showAvatar />
      {connection && <div className="ca-connection" role="status">{connection}</div>}
      {page === 'input' && <InputScreen initial={form} busy={busy} error={error} onAnalyze={analyze} onBack={() => window.location.assign('/')} />}
      {page === 'versions' && job && (
        <VersionsScreen job={job} error={error} onBack={() => backTo('input')} onChooseTarget={chooseTargets} />
      )}
      {page === 'targets' && job && (
        <TargetsScreen job={job} error={error} busy={busy} onBack={() => backTo('versions')} onRefresh={retryTargets} onFindRecipes={pickRecipes} />
      )}
      {page === 'recipeProgress' && job && (
        <RecipeProgressScreen job={job} error={error} onRetry={retrySearch} onBack={() => backTo('targets')} />
      )}
      {page === 'recipeResult' && job && (
        <RecipeResultScreen job={job} busy={busy} error={error} onBack={() => backTo('targets')} onViewRecipes={viewRecipes} />
      )}
      {page === 'recipes' && recipes && (
        <RecipesScreen recipes={recipes} job={job} busy={busy} error={error} onBack={() => backTo('recipeResult')} onApply={applyRecipes} />
      )}
      {page === 'apply' && job && (
        <ApplyBuildScreen job={job} error={error} busy={busy} onBack={() => backTo('recipes')} onRetry={applyRecipes}
          onContinue={() => backTo('download')} />
      )}
      {page === 'download' && job && (
        <DownloadScreen job={job} onBack={() => backTo('apply')} onRestart={() => { stopPolling(); window.location.reload(); }} />
      )}
    </>
  );
}
