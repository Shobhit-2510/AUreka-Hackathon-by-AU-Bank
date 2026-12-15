import React from 'react';
import {
  ArrowUpRight,
  Languages,
  MessageSquare,
  Mic,
  RefreshCw,
  Search,
  ShieldCheck,
} from 'lucide-react';
import OnboardingLayout from './OnboardingLayout.jsx';

const FEATURES = [
  {
    id: 'search',
    title: 'Smart Banking Search',
    description: 'Find banking products, offers, and services quickly.',
    Icon: Search,
  },
  {
    id: 'ask',
    title: 'Ask Questions',
    description: 'Get clear and accurate answers in natural language.',
    Icon: MessageSquare,
  },
  {
    id: 'voice',
    title: 'Voice Input',
    description: 'Ask your questions using your voice.',
    Icon: Mic,
  },
  {
    id: 'language',
    title: 'Multilingual Support',
    description: 'Chat in English, Hindi, and Hinglish.',
    Icon: Languages,
  },
  {
    id: 'verified',
    title: 'Verified Information',
    description: 'Get trusted answers with source references.',
    Icon: ShieldCheck,
  },
  {
    id: 'followup',
    title: 'Follow-up Questions',
    description: 'Continue the conversation naturally for deeper insights.',
    Icon: RefreshCw,
  },
];

/**
 * Screen 2: Feature Discovery.
 * Each of the six feature cards connects directly to the corresponding capability
 * in the existing AUra chatbot without duplicating the chatbot.
 */
export default function FeatureDiscovery({
  onLogoClick,
  onNavigate,
  onBack,
  onNext,
  onAskQuestion,
  onSelectFeature,
}) {
  return (
    <OnboardingLayout
      activeNav="features"
      currentStep={2}
      onLogoClick={onLogoClick}
      onNavigate={onNavigate}
      onBack={onBack}
      onNext={onNext}
      onAskQuestion={onAskQuestion}
    >
      <div className="aura-onboarding__hero-head">
        <h1 className="aura-onboarding__title">Explore What AUra Can Do</h1>
        <p className="aura-onboarding__subtitle">
          Powerful features to make your banking journey simpler and faster.
        </p>
      </div>

      <div className="aura-features-grid">
        {FEATURES.map(({ id, title, description, Icon }) => (
          <button
            key={id}
            type="button"
            className="aura-feature-card"
            onClick={() => onSelectFeature?.(id)}
          >
            <div className="aura-feature-card__top">
              <div className="aura-feature-card__icon" aria-hidden="true">
                <Icon size={20} strokeWidth={2} />
              </div>
              <ArrowUpRight
                size={16}
                className="aura-feature-card__arrow"
                aria-hidden="true"
              />
            </div>
            <span className="aura-feature-card__title">{title}</span>
            <span className="aura-feature-card__desc">{description}</span>
          </button>
        ))}
      </div>
    </OnboardingLayout>
  );
}
