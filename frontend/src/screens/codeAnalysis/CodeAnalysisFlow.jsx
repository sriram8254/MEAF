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

// input -> versions -> targets -> recipeProgress -> recipeResult -> recipes -> apply -> download
export default function CodeAnalysisFlow() {
  const [page, setPage] = useState('input');
  const [form, setForm] = useState(null);
  const [job, setJob] = useState(null);
  const [recipes, setRecipes] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const timer = useRef(null);

  const stopPolling = () => { clearInterval(timer.current); timer.current = null; };
  useEffect(() => stopPolling, []);

  // Polls the job until `pick(job)` reports a terminal state.
  function poll(jobId, pick, onDone) {
    stopPolling();
    timer.current = setInterval(async () => {
      try {
        const data = await getJob(jobId);
        setJob(data);
        const stage = pick(data);
        if (stage.status === 'done' || stage.status === 'failed') {
          stopPolling();
          onDone(data, stage);
        }
      } catch (err) {
        stopPolling();
        setBusy(false);
        setError(err.message);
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
      setBusy(false);
      setPage('recipeProgress');
      poll(job.job_id, (j) => j.recipe_search, (data, stage) => {
        if (stage.status === 'done') setPage('recipeResult');
        // on failure the progress screen renders the error + retry
      });
    } catch (err) {
      setBusy(false);
      setError(err.message);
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

  async function applyRecipe() {
    setBusy(true);
    setError(null);
    try {
      await startApply(job.job_id);
      setPage('apply');
      poll(job.job_id, (j) => j.apply, (data, stg) => {
        setJob(data);
        if (stg.status === 'done') setPage('download');
      });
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
    setPage(target);
  }

  return (
    <>
      <Header showAvatar />
      {page === 'input' && <InputScreen initial={form} busy={busy} error={error} onAnalyze={analyze} onBack={() => window.location.assign('/')} />}
      {page === 'versions' && job && (
        <VersionsScreen job={job} error={error} onBack={() => backTo('input')} onChooseTarget={chooseTargets} />
      )}
      {page === 'targets' && job && (
        <TargetsScreen job={job} error={error} busy={busy} onBack={() => backTo('versions')} onRefresh={retryTargets} onFindRecipes={pickRecipes} />
      )}
      {page === 'recipeProgress' && job && (
        <RecipeProgressScreen job={job} onRetry={retrySearch} onBack={() => backTo('targets')} />
      )}
      {page === 'recipeResult' && job && (
        <RecipeResultScreen job={job} busy={busy} error={error} onBack={() => backTo('targets')} onViewRecipes={viewRecipes} />
      )}
      {page === 'recipes' && recipes && (
        <RecipesScreen recipes={recipes} job={job} busy={busy} onBack={() => backTo('recipeResult')} onApply={applyRecipe} />
      )}
      {page === 'apply' && job && (
        <ApplyBuildScreen job={job} onBack={() => backTo('recipes')} />
      )}
      {page === 'download' && job && (
        <DownloadScreen job={job} onBack={() => backTo('apply')} onRestart={() => { stopPolling(); window.location.reload(); }} />
      )}
    </>
  );
}
