import React, { useCallback, useEffect, useRef, useState } from 'react';
import App from './App.jsx';
import WelcomePage from './components/onboarding/WelcomePage.jsx';
import FeatureDiscovery from './components/onboarding/FeatureDiscovery.jsx';
import HowItWorks from './components/onboarding/HowItWorks.jsx';
import './styles/onboarding.css';

export const ONBOARDING_STEPS = {
  WELCOME: 'welcome',
  FEATURES: 'features',
  HOW_IT_WORKS: 'how-it-works',
  CHAT: 'chat',
};

const STEP_HASH = {
  [ONBOARDING_STEPS.WELCOME]: '#/welcome',
  [ONBOARDING_STEPS.FEATURES]: '#/features',
  [ONBOARDING_STEPS.HOW_IT_WORKS]: '#/how-it-works',
  [ONBOARDING_STEPS.CHAT]: '#/chat',
};

/**
 * Resolves an onboarding or chatbot step safely from window.location.hash.
 * Always falls back to the Welcome screen for empty or unrecognized routes.
 */
export function resolveStepFromHash(hashValue) {
  const normalized = String(hashValue || '')
    .trim()
    .toLowerCase()
    .replace(/^#\/?/, '');

  if (normalized === 'features') return ONBOARDING_STEPS.FEATURES;
  if (normalized === 'how-it-works') return ONBOARDING_STEPS.HOW_IT_WORKS;
  if (normalized === 'chat') return ONBOARDING_STEPS.CHAT;
  return ONBOARDING_STEPS.WELCOME;
}

/**
 * Root AUra user journey orchestrating:
 * Screen 1 (Welcome) -> Screen 2 (Feature Discovery) -> Screen 3 (How AUra Works)
 * -> Screen 4 (Existing AUra Chatbot <App />).
 */
export default function OnboardingApp({ initialStep, syncHash = true } = {}) {
  const [step, setStep] = useState(() => {
    if (initialStep && Object.values(ONBOARDING_STEPS).includes(initialStep)) {
      return initialStep;
    }
    if (typeof window !== 'undefined') {
      return resolveStepFromHash(window.location.hash);
    }
    return ONBOARDING_STEPS.WELCOME;
  });

  const [pendingQuestion, setPendingQuestion] = useState(null);
  const [pendingFeature, setPendingFeature] = useState(null);
  const actionIdRef = useRef(0);

  const navigateTo = useCallback(
    (nextStep) => {
      setStep(nextStep);
      if (syncHash && typeof window !== 'undefined') {
        const targetHash = STEP_HASH[nextStep] || STEP_HASH[ONBOARDING_STEPS.WELCOME];
        if (window.location.hash !== targetHash) {
          window.location.hash = targetHash;
        }
      }
      if (typeof window !== 'undefined' && typeof window.scrollTo === 'function') {
        window.scrollTo(0, 0);
      }
    },
    [syncHash]
  );

  useEffect(() => {
    if (!syncHash || typeof window === 'undefined') return undefined;

    const handleHashChange = () => {
      setStep(resolveStepFromHash(window.location.hash));
    };

    window.addEventListener('hashchange', handleHashChange);
    return () => window.removeEventListener('hashchange', handleHashChange);
  }, [syncHash]);

  const handleReturnToWelcome = useCallback(() => {
    setPendingQuestion(null);
    setPendingFeature(null);
    navigateTo(ONBOARDING_STEPS.WELCOME);
  }, [navigateTo]);

  const handleSelectExampleQuestion = useCallback(
    (questionText) => {
      const cleaned = String(questionText || '').trim();
      if (!cleaned) return;
      actionIdRef.current += 1;
      setPendingFeature(null);
      setPendingQuestion({ id: actionIdRef.current, text: cleaned });
      navigateTo(ONBOARDING_STEPS.CHAT);
    },
    [navigateTo]
  );

  const handleSelectFeature = useCallback(
    (featureKey) => {
      if (!featureKey) return;
      actionIdRef.current += 1;
      setPendingQuestion(null);
      setPendingFeature({ id: actionIdRef.current, feature: featureKey });
      navigateTo(ONBOARDING_STEPS.CHAT);
    },
    [navigateTo]
  );

  const handleInitialQuestionHandled = useCallback((handledId) => {
    setPendingQuestion((prev) => (prev && prev.id === handledId ? null : prev));
  }, []);

  const handleInitialFeatureHandled = useCallback((handledId) => {
    setPendingFeature((prev) => (prev && prev.id === handledId ? null : prev));
  }, []);

  if (step === ONBOARDING_STEPS.FEATURES) {
    return (
      <FeatureDiscovery
        onLogoClick={handleReturnToWelcome}
        onNavigate={navigateTo}
        onBack={() => navigateTo(ONBOARDING_STEPS.WELCOME)}
        onNext={() => navigateTo(ONBOARDING_STEPS.HOW_IT_WORKS)}
        onAskQuestion={handleSelectExampleQuestion}
        onSelectFeature={handleSelectFeature}
      />
    );
  }

  if (step === ONBOARDING_STEPS.HOW_IT_WORKS) {
    return (
      <HowItWorks
        onLogoClick={handleReturnToWelcome}
        onNavigate={navigateTo}
        onBack={() => navigateTo(ONBOARDING_STEPS.FEATURES)}
        onNext={() => navigateTo(ONBOARDING_STEPS.CHAT)}
        onSelectExampleQuestion={handleSelectExampleQuestion}
      />
    );
  }

  if (step === ONBOARDING_STEPS.CHAT) {
    return (
      <App
        initialQuestion={pendingQuestion}
        onInitialQuestionHandled={handleInitialQuestionHandled}
        initialFeature={pendingFeature}
        onInitialFeatureHandled={handleInitialFeatureHandled}
        onReturnToWelcome={handleReturnToWelcome}
      />
    );
  }

  return (
    <WelcomePage onGetStarted={() => navigateTo(ONBOARDING_STEPS.FEATURES)} />
  );
}
