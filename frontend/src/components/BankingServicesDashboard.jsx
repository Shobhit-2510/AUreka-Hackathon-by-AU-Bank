import React from 'react';
import { MessageSquare, ShieldCheck } from 'lucide-react';
import BankingServiceCard from './BankingServiceCard.jsx';

/**
 * Screen shown initially inside the floating/embedded widget:
 * AUra welcome prompt + 3-column Banking Services Grid + Resume Conversation control.
 */
export default function BankingServicesDashboard({
  copy,
  services,
  onSelectService,
  messagesCount = 0,
  onResumeChat,
}) {
  return (
    <div
      className="aura-services-view aura-scroll"
      role="region"
      aria-label={copy.servicesSectionLabel}
    >
      <div className="aura-services-hero">
        <div className="aura-services-hero__badge-row">
          <span className="aura-au-badge aura-au-badge--sm" aria-hidden="true">
            AU
          </span>
          <div className="aura-services-hero__copy">
            <h2 className="aura-services-hero__title">{copy.dashboardWelcome}</h2>
            <p className="aura-services-hero__subtitle">{copy.dashboardPrompt}</p>
          </div>
        </div>

        <div className="aura-services-hero__meta">
          <span className="aura-services-grounded">
            <ShieldCheck size={13} aria-hidden="true" />
            <span>{copy.sourceGrounded}</span>
          </span>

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
      </div>

      <div
        className="aura-services-grid"
        role="group"
        aria-label={copy.servicesSectionLabel}
      >
        {services.map((service) => (
          <BankingServiceCard
            key={service.id}
            service={service}
            onSelect={onSelectService}
          />
        ))}
      </div>
    </div>
  );
}
