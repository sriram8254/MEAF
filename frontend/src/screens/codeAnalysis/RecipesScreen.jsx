import React from 'react';

function Name({ name }) {
  const i = name.lastIndexOf('.');
  return (
    <span className="mono">
      <span className="ca-dim">{name.slice(0, i + 1)}</span>
      <strong>{name.slice(i + 1)}</strong>
    </span>
  );
}

const repoOf = (link) => (link || '').match(/github\.com\/[^/]+\/([^/]+)\/blob/)?.[1] || 'OpenRewrite';

export default function RecipesScreen({ recipes, busy, error, onBack, onApply }) {
  const groups = recipes.groups || [];
  const total = groups.reduce((n, g) => n + g.recipes.length, 0);
  let counter = 0;

  return (
    <main className="ca-screen">
      <button type="button" className="back-link page-back" onClick={onBack}>← Back to result</button>
      <p className="eyebrow">Recipes</p>
      <h1>{total} recipes across {groups.length} {groups.length === 1 ? 'artifact' : 'artifacts'}</h1>
      <p className="intro">Applied one at a time in the order shown (runtime first, then frameworks) inside a Docker container, after a baseline build of the original code. A recipe that appears in more than one artifact runs only once. If a recipe fails, the run stops there.</p>

      {groups.map((g) => (
        <section key={`${g.artifact.artifact_link}-${g.name}`} className="ca-recipe-group">
          <div className="ca-hero stack">
            <span className="ca-hero-chip">{g.target_labels.join(' + ').toUpperCase()}</span>
            <strong className="mono">{g.name || g.artifact.recipe_id}</strong>
            <span className="mono ca-hero-sub">{repoOf(g.artifact.artifact_link)} · {g.artifact.artifact_path}</span>
            <span className="ca-hero-count">{g.recipes.length} RECIPES</span>
          </div>
          <ol className="ca-recipes">
            {g.recipes.map((r, i) => {
              counter += 1;
              return (
                <li key={`${r.name}-${i}`}>
                  <span className="ca-num">{counter}</span>
                  <Name name={r.name} />
                  {r.options && <code className="ca-opts">{JSON.stringify(r.options)}</code>}
                  <span className="ca-pill">RECIPE</span>
                </li>
              );
            })}
          </ol>
        </section>
      ))}

      {error && <p className="ca-error">{error}</p>}
      <div className="ca-footer">
        <button type="button" className="back-link" onClick={onBack} disabled={busy}>← Back to result</button>
        <button type="button" className="btn-continue" onClick={onApply} disabled={busy}>
          {busy ? 'Starting…' : 'Apply recipes'}
        </button>
      </div>
    </main>
  );
}
