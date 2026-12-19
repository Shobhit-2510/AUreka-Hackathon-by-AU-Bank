import React from 'react';
import {
  ArrowLeft,
  ArrowLeftRight,
  BadgePercent,
  CalendarClock,
  ChartNoAxesCombined,
  ChevronRight,
  ClipboardCheck,
  CreditCard,
  FilePenLine,
  HandCoins,
  Headset,
  Landmark,
  MessageSquare,
  PiggyBank,
  ShieldCheck,
  Smartphone,
  Wallet,
} from 'lucide-react';

const JOURNEY_ICON_MAP = {
  Landmark,
  PiggyBank,
  CalendarClock,
  Wallet,
  ClipboardCheck,
  HandCoins,
  CreditCard,
  ChartNoAxesCombined,
  Smartphone,
  ShieldCheck,
  ArrowLeftRight,
  Headset,
  FilePenLine,
  BadgePercent,
};

/**
 * Category-specific guided discovery journey view.
 * Clicking any prompt navigates to CHAT view and submits via useChat -> FastAPI POST /api/chat.
 */
export default function GuidedJourney({
  service,
  copy,
  onBack,
  onSelectQuestion,
  isLoading,
  messagesCount = 0,
  onResumeChat,
}) {
  if (!service) return null;
  const IconComponent = JOURNEY_ICON_MAP[service.icon] || Landmark;

  return (
    <div
      className="aura-services-view aura-scroll"
      role="region"
      aria-label={service.displayTitle}
    >
      <div className="aura-journey-topbar">
        <button
          type="button"
          className="aura-journey-back-btn"
          onClick={onBack}
        >
          <ArrowLeft size={15} aria-hidden="true" />
          <span>{copy.backToServices}</span>
        </button>

        {messagesCount > 0 && onResumeChat && (
          <button
            type="button"
            className="aura-resume-btn"
            onClick={onResumeChat}
          >
            <MessageSquare size={13} aria-hidden="true" />
            <span>
              {copy.resumeConversation} ({messagesCount})
            </span>
          </button>
        )}
      </div>

      <div className="aura-journey-header">
        <span className="aura-journey-header__icon" aria-hidden="true">
          <IconComponent size={20} strokeWidth={2} />
        </span>
        <div>
          <h2 className="aura-journey-header__title">{service.displayTitle}</h2>
          <p className="aura-journey-header__desc">{service.displayDescription}</p>
        </div>
      </div>

      <p className="aura-journey-prompt-label">{copy.guidedPromptNote}</p>

      <div className="aura-journey-questions">
        {service.displayQuestions.map((question, idx) => (
          <button
            key={`${service.id}-${idx}`}
            type="button"
            className="aura-journey-q-btn"
            disabled={isLoading}
            onClick={() => onSelectQuestion(question)}
          >
            <span>{question}</span>
            <ChevronRight size={15} aria-hidden="true" />
          </button>
        ))}
      </div>
    </div>
  );
}
