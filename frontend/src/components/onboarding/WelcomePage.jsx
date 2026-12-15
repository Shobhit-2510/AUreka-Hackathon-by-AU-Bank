import React from 'react';
import welcomeHeroBg from '../../assets/welcome-hero-bg.jpg';

/**
 * Screen 1: Dark Cinematic Welcome / Landing Page.
 * Closely recreates the approved dark cinematic composition with a realistic
 * person using a laptop, glowing blue holographic AUra robot with circular HUD
 * effects, neon speech bubble, and glowing Get Started CTA.
 */
export default function WelcomePage({ onGetStarted }) {
  return (
    <section className="aura-welcome" aria-label="Welcome to AUra">
      <div className="aura-welcome__canvas">
        <div className="aura-welcome__media">
          <img
            src={welcomeHeroBg}
            alt="Person typing on a laptop with a glowing blue holographic AUra AI robot and futuristic HUD rings"
            className="aura-welcome__hero-img"
          />
          <div className="aura-welcome__scrim" aria-hidden="true" />
          <div className="aura-welcome__bubble" role="note">
            Welcome to
            <br />
            AUra Bot
          </div>
        </div>

        <div className="aura-welcome__overlay">
          <div className="aura-welcome__content">
            <h1 className="aura-welcome__heading">
              Hello! I&apos;m <span className="aura-welcome__name">AUra</span>{' '}
              <span className="aura-welcome__wave" aria-hidden="true">
                👋
              </span>
            </h1>

            <p className="aura-welcome__subtitle">Your Banking Companion.</p>

            <div className="aura-welcome__accent-line" aria-hidden="true" />

            <p className="aura-welcome__description">
              Your friendly guide for all banking products, services, and information.
            </p>

            <button
              type="button"
              className="aura-welcome__cta"
              onClick={onGetStarted}
            >
              <span>Get Started</span>
              <span className="aura-welcome__cta-arrow" aria-hidden="true">
                →
              </span>
            </button>
          </div>
        </div>
      </div>
    </section>
  );
}
