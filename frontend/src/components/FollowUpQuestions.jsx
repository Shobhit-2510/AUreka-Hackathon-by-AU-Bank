import React from 'react';

/**
 * Contextual follow-up pills displayed beneath AUra responses.
 */
export default function FollowUpQuestions({ questions, onSelect, disabled }) {
  if (!Array.isArray(questions) || questions.length === 0) {
    return null;
  }

  return (
    <div className="aura-followups" role="group" aria-label="Follow-up questions">
      {questions.map((question, index) => (
        <button
          key={`${question}-${index}`}
          type="button"
          className="aura-followup-pill"
          onClick={() => onSelect(question)}
          disabled={disabled}
        >
          {question}
        </button>
      ))}
    </div>
  );
}
