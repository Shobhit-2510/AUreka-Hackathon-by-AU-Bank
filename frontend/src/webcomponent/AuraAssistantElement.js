import React from 'react';
import { createRoot } from 'react-dom/client';
import AuraEmbedShell from '../components/AuraEmbedShell.jsx';
import { validateWidgetConfig } from '../config/widgetConfig.js';
import globalCss from '../styles/global.css?inline';
import layoutCss from '../styles/layout.css?inline';
import chatbotCss from '../styles/chatbot.css?inline';
import bankingServicesCss from '../styles/bankingServices.css?inline';
import widgetCss from '../styles/widget.css?inline';

const OBSERVED_ATTRS = [
  'api-url',
  'chat-endpoint',
  'session-endpoint',
  'feedback-endpoint',
  'timeout-ms',
  'mode',
  'position',
  'primary-color',
  'brand-title',
  'logo-url',
  'theme',
  'language',
  'default-open',
  'launcher-label',
  'widget-id',
  'placeholder',
  'initial-view',
  'show-service-grid',
  'enabled-services',
  'show-navbar',
  'voice-url',
  'voice-protocol',
];

const COMBINED_STYLES = `${globalCss}\n${layoutCss}\n${chatbotCss}\n${bankingServicesCss}\n${widgetCss}`;

const BaseElement = typeof HTMLElement !== 'undefined' ? HTMLElement : class {};

let autoInstanceCounter = 0;

function injectShadowStyles(shadow, nonce) {
  const isJsdom =
    typeof navigator !== 'undefined' && /jsdom/i.test(navigator.userAgent || '');

  if (
    !isJsdom &&
    typeof CSSStyleSheet !== 'undefined' &&
    typeof CSSStyleSheet.prototype?.replaceSync === 'function' &&
    'adoptedStyleSheets' in shadow
  ) {
    try {
      const sheet = new CSSStyleSheet();
      sheet.replaceSync(COMBINED_STYLES);
      shadow.adoptedStyleSheets = [sheet];
      return;
    } catch {
      // Fall back to <style> injection when constructable stylesheets fail
    }
  }

  const styleEl = document.createElement('style');
  if (nonce) {
    styleEl.setAttribute('nonce', nonce);
  }
  styleEl.textContent = COMBINED_STYLES;
  shadow.appendChild(styleEl);
}

/**
 * <aura-assistant> Custom Web Component wrapping the AUra Embed Shell + React App
 * inside an isolated open Shadow DOM root.
 * Preserves legacy inline rendering unless mode="floating" is specified.
 */
export class AuraAssistantElement extends BaseElement {
  static get observedAttributes() {
    return OBSERVED_ATTRS;
  }

  constructor() {
    super();
    autoInstanceCounter += 1;
    this._fallbackWidgetId = `aura_el_${autoInstanceCounter}`;
    this._reactRoot = null;
    this._mountNode = null;
    this._commandSeq = 0;
    this._lastCommand = null;
    this._props = {
      apiUrl: undefined,
      chatEndpoint: undefined,
      sessionEndpoint: undefined,
      feedbackEndpoint: undefined,
      timeoutMs: undefined,
      mode: undefined,
      position: undefined,
      primaryColor: undefined,
      brandTitle: undefined,
      logoUrl: undefined,
      theme: 'light',
      language: undefined,
      defaultOpen: undefined,
      launcherLabel: undefined,
      widgetId: undefined,
      placeholder: undefined,
      initialView: undefined,
      showServiceGrid: undefined,
      enabledServices: undefined,
      servicesConfig: undefined,
      showNavbar: undefined,
      voiceUrl: undefined,
      voiceProtocol: undefined,
    };
  }

  get apiUrl() {
    return this._props.apiUrl ?? this.getAttribute('api-url') ?? undefined;
  }
  set apiUrl(value) {
    this._props.apiUrl = value;
    this._render();
  }

  get chatEndpoint() {
    return this._props.chatEndpoint ?? this.getAttribute('chat-endpoint') ?? undefined;
  }
  set chatEndpoint(value) {
    this._props.chatEndpoint = value;
    this._render();
  }

  get sessionEndpoint() {
    return this._props.sessionEndpoint ?? this.getAttribute('session-endpoint') ?? undefined;
  }
  set sessionEndpoint(value) {
    this._props.sessionEndpoint = value;
    this._render();
  }

  get feedbackEndpoint() {
    return this._props.feedbackEndpoint ?? this.getAttribute('feedback-endpoint') ?? undefined;
  }
  set feedbackEndpoint(value) {
    this._props.feedbackEndpoint = value;
    this._render();
  }

  get timeoutMs() {
    return this._props.timeoutMs ?? this.getAttribute('timeout-ms') ?? undefined;
  }
  set timeoutMs(value) {
    this._props.timeoutMs = value;
    this._render();
  }

  get mode() {
    return this._props.mode ?? this.getAttribute('mode') ?? 'inline';
  }
  set mode(value) {
    this._props.mode = value;
    this._syncModeAttr(value);
    this._render();
  }

  get position() {
    return this._props.position ?? this.getAttribute('position') ?? 'bottom-right';
  }
  set position(value) {
    this._props.position = value;
    this._render();
  }

  get primaryColor() {
    return this._props.primaryColor ?? this.getAttribute('primary-color') ?? '#713B8E';
  }
  set primaryColor(value) {
    this._props.primaryColor = value;
    this._render();
  }

  get brandTitle() {
    return this._props.brandTitle ?? this.getAttribute('brand-title') ?? undefined;
  }
  set brandTitle(value) {
    this._props.brandTitle = value;
    this._render();
  }

  get logoUrl() {
    return this._props.logoUrl ?? this.getAttribute('logo-url') ?? undefined;
  }
  set logoUrl(value) {
    this._props.logoUrl = value;
    this._render();
  }

  get theme() {
    return this._props.theme || this.getAttribute('theme') || 'light';
  }
  set theme(value) {
    this._props.theme = value || 'light';
    this._render();
  }

  get language() {
    return this._props.language ?? this.getAttribute('language') ?? undefined;
  }
  set language(value) {
    this._props.language = value;
    this._render();
  }

  get defaultOpen() {
    return this._props.defaultOpen ?? this.getAttribute('default-open') ?? false;
  }
  set defaultOpen(value) {
    this._props.defaultOpen = value;
    this._render();
  }

  get launcherLabel() {
    return this._props.launcherLabel ?? this.getAttribute('launcher-label') ?? undefined;
  }
  set launcherLabel(value) {
    this._props.launcherLabel = value;
    this._render();
  }

  get widgetId() {
    return this._props.widgetId ?? this.getAttribute('widget-id') ?? this._fallbackWidgetId;
  }
  set widgetId(value) {
    this._props.widgetId = value;
    this._render();
  }

  get placeholder() {
    return this._props.placeholder ?? this.getAttribute('placeholder') ?? undefined;
  }
  set placeholder(value) {
    this._props.placeholder = value;
    this._render();
  }

  get initialView() {
    return this._props.initialView ?? this.getAttribute('initial-view') ?? undefined;
  }
  set initialView(value) {
    this._props.initialView = value;
    this._render();
  }

  get showServiceGrid() {
    return this._props.showServiceGrid ?? this.getAttribute('show-service-grid') ?? undefined;
  }
  set showServiceGrid(value) {
    this._props.showServiceGrid = value;
    this._render();
  }

  get enabledServices() {
    return this._props.enabledServices ?? this.getAttribute('enabled-services') ?? undefined;
  }
  set enabledServices(value) {
    this._props.enabledServices = value;
    this._render();
  }

  get servicesConfig() {
    return this._props.servicesConfig;
  }
  set servicesConfig(value) {
    this._props.servicesConfig = value;
    this._render();
  }

  get showNavbar() {
    return this._props.showNavbar ?? this.getAttribute('show-navbar') ?? undefined;
  }
  set showNavbar(value) {
    this._props.showNavbar = value;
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

  configure(partialOptions = {}) {
    if (!partialOptions || typeof partialOptions !== 'object') return;
    Object.assign(this._props, partialOptions);
    if (partialOptions.mode) {
      this._syncModeAttr(partialOptions.mode);
    }
    this._render();
  }

  open() {
    this._dispatchCommand({ type: 'open' });
  }

  close(restoreFocus = true) {
    this._dispatchCommand({ type: 'close', restoreFocus });
  }

  toggle() {
    this._dispatchCommand({ type: 'toggle' });
  }

  resetChat() {
    this._dispatchCommand({ type: 'reset' });
  }

  _dispatchCommand(cmd) {
    this._commandSeq += 1;
    this._lastCommand = { id: this._commandSeq, ...cmd };
    this._render();
  }

  _syncModeAttr(rawMode) {
    const resolved = String(rawMode || '').trim().toLowerCase() === 'floating'
      ? 'floating'
      : 'inline';
    if (this.getAttribute('mode') !== resolved && this.isConnected) {
      this.setAttribute('mode', resolved);
    }
  }

  connectedCallback() {
    if (!this.shadowRoot) {
      const shadow = this.attachShadow({ mode: 'open' });
      const nonce = this.getAttribute('nonce') || undefined;
      injectShadowStyles(shadow, nonce);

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
    const val = newValue || undefined;
    switch (name) {
      case 'api-url':
        this._props.apiUrl = val;
        break;
      case 'chat-endpoint':
        this._props.chatEndpoint = val;
        break;
      case 'session-endpoint':
        this._props.sessionEndpoint = val;
        break;
      case 'feedback-endpoint':
        this._props.feedbackEndpoint = val;
        break;
      case 'timeout-ms':
        this._props.timeoutMs = val;
        break;
      case 'mode':
        this._props.mode = val;
        break;
      case 'position':
        this._props.position = val;
        break;
      case 'primary-color':
        this._props.primaryColor = val;
        break;
      case 'brand-title':
        this._props.brandTitle = val;
        break;
      case 'logo-url':
        this._props.logoUrl = val;
        break;
      case 'theme':
        this._props.theme = val || 'light';
        break;
      case 'language':
        this._props.language = val;
        break;
      case 'default-open':
        this._props.defaultOpen = val;
        break;
      case 'launcher-label':
        this._props.launcherLabel = val;
        break;
      case 'widget-id':
        this._props.widgetId = val;
        break;
      case 'placeholder':
        this._props.placeholder = val;
        break;
      case 'initial-view':
        this._props.initialView = val;
        break;
      case 'show-service-grid':
        this._props.showServiceGrid = val;
        break;
      case 'enabled-services':
        this._props.enabledServices = val;
        break;
      case 'show-navbar':
        this._props.showNavbar = val;
        break;
      case 'voice-url':
        this._props.voiceUrl = val;
        break;
      case 'voice-protocol':
        this._props.voiceProtocol = val;
        break;
      default:
        break;
    }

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

    const effectiveConfig = validateWidgetConfig(
      {
        apiUrl: this.apiUrl,
        chatEndpoint: this.chatEndpoint,
        sessionEndpoint: this.sessionEndpoint,
        feedbackEndpoint: this.feedbackEndpoint,
        timeoutMs: this.timeoutMs,
        mode: this.mode,
        position: this.position,
        primaryColor: this.primaryColor,
        brandTitle: this.brandTitle,
        logoUrl: this.logoUrl,
        theme: this.theme,
        language: this.language,
        defaultOpen: this.defaultOpen,
        launcherLabel: this.launcherLabel,
        widgetId: this.widgetId,
        placeholder: this.placeholder,
        initialView: this.initialView,
        showServiceGrid: this.showServiceGrid,
        enabledServices: this.enabledServices,
        servicesConfig: this.servicesConfig,
        showNavbar: this.showNavbar,
      },
      { defaultMode: 'inline' }
    );

    this._reactRoot.render(
      React.createElement(AuraEmbedShell, {
        ...effectiveConfig,
        apiUrl: effectiveConfig.apiUrl ?? this.apiUrl,
        controlCommand: this._lastCommand,
        onLanguageChange: (nextLang) => {
          this.dispatchEvent(
            new CustomEvent('aura-language-change', {
              detail: { language: nextLang, widgetId: effectiveConfig.widgetId },
              bubbles: true,
              composed: true,
            })
          );
        },
        onOpenChange: (isOpen) => {
          this.dispatchEvent(
            new CustomEvent(isOpen ? 'aura-open' : 'aura-close', {
              detail: { isOpen, widgetId: effectiveConfig.widgetId },
              bubbles: true,
              composed: true,
            })
          );
        },
        onSessionChange: (sessionId) => {
          this.dispatchEvent(
            new CustomEvent('aura-session-change', {
              detail: { sessionId, widgetId: effectiveConfig.widgetId },
              bubbles: true,
              composed: true,
            })
          );
        },
        onReset: () => {
          this.dispatchEvent(
            new CustomEvent('aura-reset', {
              detail: { widgetId: effectiveConfig.widgetId },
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
