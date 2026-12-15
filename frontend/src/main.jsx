import React from 'react';
import { createRoot } from 'react-dom/client';
import OnboardingApp from './OnboardingApp.jsx';
import './styles/global.css';
import './styles/layout.css';
import './styles/chatbot.css';
import './styles/voice.css';

const rootEl = document.getElementById('root');
if (rootEl) {
  createRoot(rootEl).render(
    <React.StrictMode>
      <OnboardingApp />
    </React.StrictMode>
  );
}
