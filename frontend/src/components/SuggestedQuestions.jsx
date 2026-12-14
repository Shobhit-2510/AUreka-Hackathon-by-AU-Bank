import React from 'react';
import { ChevronRight, Sparkles } from 'lucide-react';

/**
 * Suggested Questions card buttons inside the left sidebar.
 */
export default function SuggestedQuestions({ title, questions, onSelectQuestion, disabled }) {
  return (
    <section className="aura-sidebar-section" aria-label={title}>
      <div className="aura-sidebar-section__header">
        <Sparkles size={15} strokeWidth={2.2} />
        <span>{title}</span>
      </div>

      <div className="aura-suggested-list">
        {questions.map((question, index) => (
          <button
            key={`${question}-${index}`}
            type="button"
            className="aura-suggested-item"
            onClick={() => onSelectQuestion(question)}
            disabled={disabled}
          >
            <span>{question}</span>
            <ChevronRight size={15} strokeWidth={2} />
          </button>
        ))}
      </div>
    </section>
  );
}
