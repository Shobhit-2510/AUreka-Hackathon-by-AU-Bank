import React, { useEffect, useState } from 'react';
import { ArrowLeft, ArrowRight, X } from 'lucide-react';

const FAQ_QUICK_ITEMS = [
  {
    question: 'What savings accounts are available?',
    summary: 'Explore AU Value, Royale, Digital Savings, and BSBDA variants.',
  },
  {
    question: 'What are the benefits of a fixed deposit?',
    summary: 'Compare interest rates, tenure flexibility, and payout options.',
  },
  {
    question: 'How can I apply for a personal loan?',
    summary: 'Check eligibility criteria, required documents, and application steps.',
  },
  {
    question: 'What documents are required to open an account?',
    summary: 'Review Aadhaar, PAN, and KYC verification requirements.',
  },
];

/**
 * Shared monochrome shell (White / Light Grey / Black) for onboarding screens 2 & 3.
 * Matches Panels 2 & 3 of the reference journey with logo home navigation,
 * step navigation links, bottom Back/Next controls, and 4-dot progress indicator.
 */
export default function OnboardingLayout({
  activeNav,
  currentStep,
  onLogoClick,
  onNavigate,
  onBack,
  onNext,
  onAskQuestion,
  children,
}) {
  const [faqOpen, setFaqOpen] = useState(false);

  useEffect(() => {
    if (!faqOpen) return undefined;
    const handleEscape = (event) => {
      if (event.key === 'Escape') {
        setFaqOpen(false);
      }
    };
    document.addEventListener('keydown', handleEscape);
    return () => document.removeEventListener('keydown', handleEscape);
  }, [faqOpen]);

  return (
    <div className="aura-onboarding">
      <header className="aura-onboarding__header">
        <button
          type="button"
          className="aura-onboarding__logo"
          onClick={onLogoClick}
          aria-label="AU Small Finance Bank Home"
        >
          <span className="aura-onboarding__logo-badge" aria-hidden="true">
            AU
          </span>
          <span className="aura-onboarding__logo-text">
            <span>AU Small</span>
            <span className="aura-onboarding__logo-sub">Finance Bank</span>
          </span>
        </button>

        <nav className="aura-onboarding__nav" aria-label="Onboarding navigation">
          <button
            type="button"
            className="aura-onboarding__nav-link"
            onClick={() => onNavigate('welcome')}
          >
            Home
          </button>
          <button
            type="button"
            className={`aura-onboarding__nav-link ${
              activeNav === 'features' ? 'aura-onboarding__nav-link--active' : ''
            }`}
            aria-current={activeNav === 'features' ? 'page' : undefined}
            onClick={() => onNavigate('features')}
          >
            Features
          </button>
          <button
            type="button"
            className={`aura-onboarding__nav-link ${
              activeNav === 'how-it-works' ? 'aura-onboarding__nav-link--active' : ''
            }`}
            aria-current={activeNav === 'how-it-works' ? 'page' : undefined}
            onClick={() => onNavigate('how-it-works')}
          >
            How it Works
          </button>
          <button
            type="button"
            className={`aura-onboarding__nav-link ${
              faqOpen ? 'aura-onboarding__nav-link--active' : ''
            }`}
            aria-expanded={faqOpen}
            onClick={() => setFaqOpen(true)}
          >
            FAQs
          </button>
        </nav>
      </header>

      <main className="aura-onboarding__main">{children}</main>

      <footer className="aura-onboarding__footer">
        <button
          type="button"
          className="aura-onboarding__nav-btn aura-onboarding__nav-btn--back"
          onClick={onBack}
        >
          <ArrowLeft size={16} aria-hidden="true" />
          <span>Back</span>
        </button>

        <div
          className="aura-onboarding__dots"
          role="progressbar"
          aria-label="Onboarding progress"
          aria-valuemin={1}
          aria-valuemax={4}
          aria-valuenow={currentStep}
        >
          {[1, 2, 3, 4].map((dot) => (
            <span
              key={dot}
              className={`aura-onboarding__dot ${
                dot === currentStep ? 'aura-onboarding__dot--active' : ''
              }`}
            />
          ))}
        </div>

        <button
          type="button"
          className="aura-onboarding__nav-btn aura-onboarding__nav-btn--next"
          onClick={onNext}
        >
          <span>Next</span>
          <ArrowRight size={16} aria-hidden="true" />
        </button>
      </footer>

      {faqOpen && (
        <div
          className="aura-faq-backdrop"
          role="dialog"
          aria-modal="true"
          aria-labelledby="aura-faq-heading"
          onClick={() => setFaqOpen(false)}
        >
          <div className="aura-faq-modal" onClick={(e) => e.stopPropagation()}>
            <div className="aura-faq-modal__header">
              <h2 id="aura-faq-heading" className="aura-faq-modal__title">
                Frequently Asked Questions
              </h2>
              <button
                type="button"
                className="aura-faq-modal__close"
                onClick={() => setFaqOpen(false)}
                aria-label="Close FAQs"
              >
                <X size={16} />
              </button>
            </div>

            <div className="aura-faq-list">
              {FAQ_QUICK_ITEMS.map((item) => (
                <button
                  key={item.question}
                  type="button"
                  className="aura-faq-item"
                  onClick={() => {
                    setFaqOpen(false);
                    onAskQuestion?.(item.question);
                  }}
                >
                  <span className="aura-faq-item__q">{item.question}</span>
                  <span className="aura-faq-item__a">{item.summary}</span>
                </button>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
