import React, { useEffect, useRef } from 'react';
import ChatMessage from './ChatMessage.jsx';

/**
 * Scrollable full-page conversation area displaying the AUra welcome card,
 * user/AI messages, typing indicator, and API connection error/retry cards.
 */
export default function ChatWindow({
  messages,
  isLoading,
  copy,
  suggestedQuestions,
  onSelectQuestion,
  onFeedback,
  onRetry,
}) {
  const bottomRef = useRef(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView?.({ behavior: 'smooth', block: 'end' });
  }, [messages, isLoading]);

  return (
    <div
      className="aura-chat-scroll aura-scroll"
      role="log"
      aria-live="polite"
      aria-label="Conversation history"
    >
      {messages.length === 0 && (
        <div className="aura-welcome-card">
          <span className="aura-au-badge aura-au-badge--sm" aria-hidden="true">
            AU
          </span>
          <div className="aura-welcome-bubble">
            <h2 className="aura-welcome-bubble__title">{copy.welcomeTitle}</h2>
            <p className="aura-welcome-bubble__text">{copy.welcomeBody}</p>
            <div className="aura-welcome-chips">
              {suggestedQuestions.map((question) => (
                <button
                  key={question}
                  type="button"
                  className="aura-followup-pill"
                  onClick={() => onSelectQuestion(question)}
                  disabled={isLoading}
                >
                  {question}
                </button>
              ))}
            </div>
          </div>
        </div>
      )}

      {messages.map((message) => (
        <ChatMessage
          key={message.id}
          message={message}
          copy={copy}
          onFeedback={onFeedback}
          onSelectFollowUp={onSelectQuestion}
          onRetry={onRetry}
          isLoading={isLoading}
        />
      ))}

      {isLoading && (
        <div className="aura-msg-row aura-msg-row--assistant" aria-label="AUra is thinking">
          <span className="aura-au-badge aura-au-badge--sm" aria-hidden="true">
            AU
          </span>
          <div className="aura-assistant-card" style={{ padding: '12px 18px' }}>
            <div className="aura-typing-dots">
              <span />
              <span />
              <span />
            </div>
          </div>
        </div>
      )}

      <div ref={bottomRef} />
    </div>
  );
}
