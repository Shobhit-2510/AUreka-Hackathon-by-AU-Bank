import React from 'react';
import {
  ArrowRight,
  CheckCircle2,
  Layers,
  MessageSquare,
  Sparkles,
} from 'lucide-react';
import OnboardingLayout from './OnboardingLayout.jsx';

const STEPS = [
  {
    number: 1,
    title: 'Ask Your Question',
    description: 'Type or speak your banking query.',
    Icon: MessageSquare,
  },
  {
    number: 2,
    title: 'AUra Searches',
    description:
      'AI finds the most relevant and updated information from AU Bank resources.',
    Icon: Layers,
  },
  {
    number: 3,
    title: 'Get a Clear Answer',
    description:
      'Receive a simple, accurate response with source links and next steps.',
    Icon: CheckCircle2,
  },
];

const EXAMPLE_QUESTIONS = [
  'What savings accounts are available?',
  'What are the benefits of a fixed deposit?',
  'How can I apply for a personal loan?',
  'What documents are required to open an account?',
];

/**
 * Screen 3: How AUra Works + Example Questions.
 * Explains the 3-step workflow and offers clickable example question chips
 * that open the existing AUra chatbot with that question.
 */
export default function HowItWorks({
  onLogoClick,
  onNavigate,
  onBack,
  onNext,
  onSelectExampleQuestion,
}) {
  return (
    <OnboardingLayout
      activeNav="how-it-works"
      currentStep={3}
      onLogoClick={onLogoClick}
      onNavigate={onNavigate}
      onBack={onBack}
      onNext={onNext}
      onAskQuestion={onSelectExampleQuestion}
    >
      <div className="aura-onboarding__hero-head">
        <h1 className="aura-onboarding__title">How AUra Works</h1>
        <p className="aura-onboarding__subtitle">
          Get the information you need in just three simple steps.
        </p>
      </div>

      <div className="aura-steps-flow">
        {STEPS.map((step, index) => {
          const Icon = step.Icon;
          return (
            <React.Fragment key={step.number}>
              <article className="aura-step-card">
                <div className="aura-step-card__icon" aria-hidden="true">
                  <Icon size={22} strokeWidth={2} />
                </div>
                <div className="aura-step-card__title-row">
                  <span className="aura-step-card__num" aria-hidden="true">
                    {step.number}
                  </span>
                  <h2 className="aura-step-card__title">{step.title}</h2>
                </div>
                <p className="aura-step-card__desc">{step.description}</p>
              </article>

              {index < STEPS.length - 1 && (
                <div className="aura-steps-connector" aria-hidden="true">
                  <ArrowRight size={20} strokeWidth={2} />
                </div>
              )}
            </React.Fragment>
          );
        })}
      </div>

      <section
        id="aura-example-questions"
        className="aura-examples"
        aria-labelledby="aura-examples-title"
      >
        <h2 id="aura-examples-title" className="aura-examples__heading">
          <Sparkles size={17} strokeWidth={2.2} aria-hidden="true" />
          <span>Try These Example Questions</span>
        </h2>

        <div className="aura-examples__grid">
          {EXAMPLE_QUESTIONS.map((question) => (
            <button
              key={question}
              type="button"
              className="aura-onboarding__chip"
              onClick={() => onSelectExampleQuestion(question)}
            >
              {question}
            </button>
          ))}
        </div>
      </section>
    </OnboardingLayout>
  );
}
