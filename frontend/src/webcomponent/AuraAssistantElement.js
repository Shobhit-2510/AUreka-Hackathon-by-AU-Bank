import React from 'react';
import { createRoot } from 'react-dom/client';
import App from '../App.jsx';
import globalCss from '../styles/global.css?inline';
import layoutCss from '../styles/layout.css?inline';
import chatbotCss from '../styles/chatbot.css?inline';
import voiceCss from '../styles/voice.css?inline';

const OBSERVED_ATTRS = [
  'api-url',
  'voice-url',
  'voice-protocol',
  'language',
  'theme',
  'brand-title',
];

const COMBINED_STYLES = `${globalCss}\n${layoutCss}\n${chatbotCss}\n${voiceCss}`;

const BaseElement =
  typeof HTMLElement !== 'undefined' ? HTMLElement : class {};

/**
 * <aura-assistant> Custom Web Component wrapping the AUra React application
 * inside an isolated Shadow DOM root.
 */
export class AuraAssistantElement extends BaseElement {
  static get observedAttributes() {
    return OBSERVED_ATTRS;
  }

  constructor() {
    super();
    this._reactRoot = null;
    this._mountNode = null;
    this._props = {
      apiUrl: undefined,
      voiceUrl: undefined,
      voiceProtocol: undefined,
      language: undefined,
      theme: 'light',
      brandTitle: undefined,
    };
  }

  // Property getters & setters for JS programmatic configuration
  get apiUrl() {
    return this._props.apiUrl ?? this.getAttribute('api-url') ?? undefined;
  }
  set apiUrl(value) {
    this._props.apiUrl = value;
    this._render();
  }

  get voiceUrl() {
    return this._props.voiceUrl ?? this.getAttribute('voice-url') ?? undefined;
  }
  set voiceUrl(value) {
    this._props.voiceUrl = value;
    this._render();
  }

  get voiceProtocol() {
    return this._props.voiceProtocol ?? this.getAttribute('voice-protocol') ?? undefined;
  }
  set voiceProtocol(value) {
    this._props.voiceProtocol = value;
    this._render();
  }

  get language() {
    return this._props.language ?? this.getAttribute('language') ?? undefined;
  }
  set language(value) {
    this._props.language = value;
    this._render();
  }

  get theme() {
    return this._props.theme || this.getAttribute('theme') || 'light';
  }
  set theme(value) {
    this._props.theme = value || 'light';
    this._render();
  }

  get brandTitle() {
    return this._props.brandTitle ?? this.getAttribute('brand-title') ?? undefined;
  }
  set brandTitle(value) {
    this._props.brandTitle = value;
    this._render();
  }

  connectedCallback() {
    if (!this.shadowRoot) {
      const shadow = this.attachShadow({ mode: 'open' });

      const styleEl = document.createElement('style');
      styleEl.textContent = COMBINED_STYLES;
      shadow.appendChild(styleEl);

      this._mountNode = document.createElement('div');
      this._mountNode.style.width = '100%';
      this._mountNode.style.height = '100%';
      shadow.appendChild(this._mountNode);
    }

    if (!this._reactRoot && this._mountNode) {
      this._reactRoot = createRoot(this._mountNode);
    }

    this._render();
  }

  attributeChangedCallback(name, oldValue, newValue) {
    if (oldValue === newValue) return;
    if (name === 'api-url') this._props.apiUrl = newValue || undefined;
    if (name === 'voice-url') this._props.voiceUrl = newValue || undefined;
    if (name === 'voice-protocol') this._props.voiceProtocol = newValue || undefined;
    if (name === 'language') this._props.language = newValue || undefined;
    if (name === 'theme') this._props.theme = newValue || 'light';
    if (name === 'brand-title') this._props.brandTitle = newValue || undefined;

    this._render();
  }

  disconnectedCallback() {
    if (this._reactRoot) {
      this._reactRoot.unmount();
      this._reactRoot = null;
    }
  }

  _render() {
    if (!this._reactRoot) return;

    this._reactRoot.render(
      React.createElement(App, {
        apiUrl: this.apiUrl,
        voiceUrl: this.voiceUrl,
        voiceProtocol: this.voiceProtocol,
        language: this.language,
        theme: this.theme,
        brandTitle: this.brandTitle,
        embedded: true,
        onLanguageChange: (nextLang) => {
          this.dispatchEvent(
            new CustomEvent('aura-language-change', {
              detail: { language: nextLang },
              bubbles: true,
              composed: true,
            })
          );
        },
      })
    );
  }
}

export function registerAuraAssistant(tagName = 'aura-assistant') {
  if (typeof window !== 'undefined' && window.customElements) {
    if (!window.customElements.get(tagName)) {
      window.customElements.define(tagName, AuraAssistantElement);
    }
  }
  return AuraAssistantElement;
}
