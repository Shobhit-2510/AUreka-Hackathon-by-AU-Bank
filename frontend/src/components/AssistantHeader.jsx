import React from 'react';
import { Home, Minus, RotateCcw, ShieldCheck, X } from 'lucide-react';
import LanguageSelector from './LanguageSelector.jsx';

/**
 * Full-width AUra Assistant Header with AU emblem/custom logo,
 * Source-Grounded status indicator, Language dropdown, and optional widget controls.
 */
export default function AssistantHeader({
  copy,
  brandTitle,
  logoUrl,
  language,
  onLanguageChange,
  languageOpenSignal = 0,
  languageHighlighted = false,
  showHomeButton = false,
  onHomeClick,
  showResetButton = false,
  onResetChat,
  showMinimizeButton = false,
  onMinimize,
  showCloseButton = false,
  onClose,
}) {
  return (
    <div className="aura-assistant-header">
      <div className="aura-assistant-header__waves" aria-hidden="true">
        <svg viewBox="0 0 600 140" fill="none" preserveAspectRatio="none">
          <path
            d="M40 140C150 40 280 20 420 75C510 110 560 40 600 10V140H40Z"
            fill="url(#auraWaveGrad1)"
          />
          <path
            d="M120 140C240 60 360 95 490 35C540 12 575 22 600 45V140H120Z"
            fill="url(#auraWaveGrad2)"
          />
          <defs>
            <linearGradient id="auraWaveGrad1" x1="40" y1="20" x2="600" y2="140" gradientUnits="userSpaceOnUse">
              <stop stopColor="#FFFFFF" stopOpacity="0.1" />
              <stop offset="1" stopColor="#FFFFFF" stopOpacity="0.02" />
            </linearGradient>
            <linearGradient id="auraWaveGrad2" x1="120" y1="12" x2="600" y2="140" gradientUnits="userSpaceOnUse">
              <stop stopColor="#FFFFFF" stopOpacity="0.08" />
              <stop offset="1" stopColor="#FFFFFF" stopOpacity="0.01" />
            </linearGradient>
          </defs>
        </svg>
      </div>

      <div className="aura-assistant-header__left">
        {logoUrl ? (
          <img
            src={logoUrl}
            alt=""
            className="aura-au-badge aura-au-badge--lg aura-au-badge--logo"
          />
        ) : (
          <span className="aura-au-badge aura-au-badge--lg" aria-hidden="true">
            AU
          </span>
        )}
        <div className="aura-assistant-header__titles">
          <h1 className="aura-assistant-header__title">
            {brandTitle || copy.assistantTitle}
          </h1>
          <p className="aura-assistant-header__subtitle">{copy.assistantSubtitle}</p>
        </div>
      </div>

      <div className="aura-assistant-header__right">
        <div
          className="aura-status-badge"
          title="Answers are grounded in official AU Bank sources from the backend RAG service"
        >
          <ShieldCheck size={16} strokeWidth={2} />
          <span>{copy.sourceGrounded}</span>
        </div>

        <LanguageSelector
          language={language}
          onChange={onLanguageChange}
          openSignal={languageOpenSignal}
          highlighted={languageHighlighted}
        />

        {showHomeButton && onHomeClick && (
          <button
            type="button"
            className="aura-header-icon-btn"
            onClick={onHomeClick}
            aria-label={copy.homeAria}
            title={copy.homeAria}
          >
            <Home size={15} />
          </button>
        )}

        {showResetButton && onResetChat && (
          <button
            type="button"
            className="aura-header-icon-btn"
            onClick={onResetChat}
            aria-label={copy.resetChat}
            title={copy.resetChat}
          >
            <RotateCcw size={14} />
          </button>
        )}

        {showMinimizeButton && onMinimize && (
          <button
            type="button"
            className="aura-header-icon-btn"
            onClick={onMinimize}
            aria-label={copy.minimizeWidget}
            title={copy.minimizeWidget}
          >
            <Minus size={15} />
          </button>
        )}

        {showCloseButton && onClose && (
          <button
            type="button"
            className="aura-header-icon-btn"
            onClick={onClose}
            aria-label={copy.closeWidget}
            title={copy.closeWidget}
          >
            <X size={15} />
          </button>
        )}
      </div>
    </div>
  );
}
