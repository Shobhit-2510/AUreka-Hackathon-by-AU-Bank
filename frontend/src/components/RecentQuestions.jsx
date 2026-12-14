import React from 'react';
import { Clock, MessageSquare } from 'lucide-react';

/**
 * Recent Questions list inside the left sidebar.
 */
export default function RecentQuestions({ title, questions, onSelectQuestion, disabled }) {
  return (
    <section className="aura-sidebar-section" aria-label={title}>
      <div className="aura-sidebar-section__header">
        <Clock size={15} strokeWidth={2.2} />
        <span>{title}</span>
      </div>

      <ul className="aura-recent-list">
        {questions.map((question, index) => (
          <li key={`${question}-${index}`}>
            <button
              type="button"
              className="aura-recent-item"
              onClick={() => onSelectQuestion(question)}
              disabled={disabled}
            >
              <MessageSquare size={14} strokeWidth={2} />
              <span>{question}</span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
