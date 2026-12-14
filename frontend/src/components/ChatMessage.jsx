import React, { useState } from 'react';
import {
  AlertCircle,
  CheckCheck,
  Copy,
  Paperclip,
  RotateCcw,
  Share2,
  ThumbsDown,
  ThumbsUp,
  User,
} from 'lucide-react';
import RichTextRenderer from './RichTextRenderer.jsx';
import SourceCitations from './SourceCitations.jsx';
import FollowUpQuestions from './FollowUpQuestions.jsx';

/**
 * Formats a Date or ISO timestamp into a clean HH:MM AM/PM string.
 */
function formatTime(timestamp) {
  if (!timestamp) return '';
  try {
    const date = timestamp instanceof Date ? timestamp : new Date(timestamp);
    return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  } catch {
    return '';
  }
}

/**
 * Renders an individual user message, AUra response, or API connection error card.
 */
export default function ChatMessage({
  message,
  copy,
  onFeedback,
  onSelectFollowUp,
  onRetry,
  isLoading,
}) {
  const [actionStatus, setActionStatus] = useState('');

  if (message.role === 'user') {
    return (
      <div className="aura-msg-row aura-msg-row--user">
        <div className="aura-user-bubble">
          <div className="aura-user-bubble__content">
            <User size={16} className="aura-user-bubble__icon" aria-hidden="true" />
            <span>{message.content}</span>
          </div>

          {message.attachment?.name && (
            <div className="aura-user-bubble__attachment">
              <Paperclip size={11} />
              <span>{message.attachment.name}</span>
            </div>
          )}

          <div className="aura-user-bubble__meta">
            <span>{formatTime(message.timestamp)}</span>
            <span className="aura-user-bubble__ticks" aria-label="Sent">
              <CheckCheck size={14} strokeWidth={2.2} />
            </span>
          </div>
        </div>
      </div>
    );
  }

  // Error card when backend is unavailable or request fails
  if (message.isError) {
    return (
      <div className="aura-msg-row aura-msg-row--assistant" role="alert">
        <span className="aura-au-badge aura-au-badge--sm" aria-hidden="true">
          AU
        </span>

        <div className="aura-assistant-col">
          <div className="aura-assistant-card aura-assistant-card--error">
            <div className="aura-error-box">
              <div className="aura-error-box__header">
                <AlertCircle size={18} />
                <span>{message.content || copy.apiUnavailableError}</span>
              </div>

              <div className="aura-error-box__actions">
                {message.retryQuestion && (
                  <button
                    type="button"
                    className="aura-retry-btn"
                    onClick={() => onRetry(message.id, message.retryQuestion)}
                    disabled={isLoading}
                  >
                    <RotateCcw size={14} />
                    <span>{copy.retry}</span>
                  </button>
                )}
                {message.technicalDetail && (
                  <span className="aura-error-box__hint">
                    ({message.technicalDetail})
                  </span>
                )}
              </div>
            </div>

            <div className="aura-assistant-card__footer">
              <span>{formatTime(message.timestamp)}</span>
            </div>
          </div>
        </div>
      </div>
    );
  }

  const handleCopy = async () => {
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(message.content || '');
      }
      setActionStatus(copy.copied);
      setTimeout(() => setActionStatus(''), 2000);
    } catch {
      setActionStatus(copy.copied);
      setTimeout(() => setActionStatus(''), 2000);
    }
  };

  const handleShare = async () => {
    try {
      if (navigator.share) {
        await navigator.share({
          title: 'AUra Assistant Response',
          text: message.content || '',
        });
      } else if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(message.content || '');
      }
      setActionStatus(copy.shared);
      setTimeout(() => setActionStatus(''), 2000);
    } catch {
      // User dismissed share sheet
    }
  };

  return (
    <div className="aura-msg-row aura-msg-row--assistant">
      <span className="aura-au-badge aura-au-badge--sm" aria-hidden="true">
        AU
      </span>

      <div className="aura-assistant-col">
        <div className="aura-assistant-card">
          <RichTextRenderer content={message.content} />

          <SourceCitations
            sources={message.sources}
            label={copy.sourcesLabel}
          />

          <div className="aura-assistant-card__footer">
            <span>{formatTime(message.timestamp)}</span>
          </div>
        </div>

        <div className="aura-feedback-row" aria-label="Response feedback actions">
          <button
            type="button"
            className={`aura-feedback-btn ${
              message.feedback === 'like' ? 'aura-feedback-btn--active' : ''
            }`}
            onClick={() => onFeedback(message.id, 'like')}
            aria-label="Like response"
            aria-pressed={message.feedback === 'like'}
            title="Helpful"
          >
            <ThumbsUp size={15} />
          </button>

          <button
            type="button"
            className={`aura-feedback-btn ${
              message.feedback === 'dislike' ? 'aura-feedback-btn--active' : ''
            }`}
            onClick={() => onFeedback(message.id, 'dislike')}
            aria-label="Dislike response"
            aria-pressed={message.feedback === 'dislike'}
            title="Not helpful"
          >
            <ThumbsDown size={15} />
          </button>

          <button
            type="button"
            className="aura-feedback-btn"
            onClick={handleCopy}
            aria-label="Copy response"
            title="Copy response"
          >
            <Copy size={15} />
          </button>

          <button
            type="button"
            className="aura-feedback-btn"
            onClick={handleShare}
            aria-label="Share response"
            title="Share response"
          >
            <Share2 size={15} />
          </button>

          {actionStatus && (
            <span className="aura-feedback-status" role="status">
              {actionStatus}
            </span>
          )}
        </div>

        <FollowUpQuestions
          questions={message.suggestedQuestions}
          onSelect={onSelectFollowUp}
          disabled={isLoading}
        />
      </div>
    </div>
  );
}
