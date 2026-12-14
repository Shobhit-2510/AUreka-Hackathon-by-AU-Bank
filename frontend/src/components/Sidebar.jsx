import React from 'react';
import { MessageSquarePlus } from 'lucide-react';
import RecentQuestions from './RecentQuestions.jsx';
import SuggestedQuestions from './SuggestedQuestions.jsx';

/**
 * Left Sidebar featuring New Chat, Recent Questions, and Suggested Questions.
 */
export default function Sidebar({
  copy,
  isOpen,
  onClose,
  onNewChat,
  recentQuestions,
  suggestedQuestions,
  onSelectQuestion,
  isLoading,
}) {
  const handleSelect = (q) => {
    onSelectQuestion(q);
    onClose();
  };

  return (
    <>
      <div
        className={`aura-sidebar-backdrop ${
          isOpen ? 'aura-sidebar-backdrop--visible' : ''
        }`}
        onClick={onClose}
        aria-hidden="true"
      />

      <aside
        className={`aura-sidebar aura-scroll ${isOpen ? 'aura-sidebar--open' : ''}`}
        aria-label="Conversation navigation"
      >
        <button
          type="button"
          className="aura-sidebar__new-chat"
          onClick={() => {
            onNewChat();
            onClose();
          }}
        >
          <MessageSquarePlus size={17} strokeWidth={2.2} />
          <span>{copy.newChat}</span>
        </button>

        <RecentQuestions
          title={copy.recentQuestions}
          questions={recentQuestions}
          onSelectQuestion={handleSelect}
          disabled={isLoading}
        />

        <SuggestedQuestions
          title={copy.suggestedQuestions}
          questions={suggestedQuestions}
          onSelectQuestion={handleSelect}
          disabled={isLoading}
        />
      </aside>
    </>
  );
}
