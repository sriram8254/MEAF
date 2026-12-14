import React from 'react';
import ProgressBar from '../components/ProgressBar.jsx';
import { QUESTIONS, TOTAL_QUESTIONS, previewTrack } from '../data/questions.js';

export default function InterviewScreen({ questionKey, answers, onAnswer, onBack, onContinue, loading, error }) {
  const question = QUESTIONS[questionKey];
  const preview = previewTrack(answers);

  return (
    <main className="interview">
      <button type="button" className="back-link page-back" onClick={onBack}>
        &larr; Back
      </button>
      <ProgressBar current={question.order} total={TOTAL_QUESTIONS} stepLabel={question.stepLabel} />

      <section className="question-card">
        <p className="eyebrow">{question.eyebrow}</p>
        <h1>{question.title}</h1>
        <p className="question-help">{question.help}</p>

        <div className="option-list">
          {question.options.map(([value, label, description]) => {
            const selected = answers[questionKey] === value;
            return (
              <button
                key={label}
                type="button"
                className={`option-btn ${selected ? 'selected' : ''}`}
                onClick={() => onAnswer(questionKey, value)}
              >
                <i aria-hidden="true" className="radio" />
                <span className="option-body">
                  <b>{label}</b>
                  {description && <span>{description}</span>}
                </span>
              </button>
            );
          })}
        </div>

        {preview && (
          <p className="likely-path">
            Likely path so far: <strong>{preview}</strong> &mdash; confirmed once you finish the assessment.
          </p>
        )}

        {error && <p className="form-error">{error}</p>}

        <hr className="divider" />

        <footer className="question-footer">
          <button
            type="button"
            className="btn-continue"
            disabled={answers[questionKey] === undefined || loading}
            onClick={onContinue}
          >
            {loading ? 'Building…' : 'Continue'}
          </button>
        </footer>
      </section>
    </main>
  );
}
