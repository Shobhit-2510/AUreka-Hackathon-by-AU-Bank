import App from '../src/App.jsx';
import AuraEmbedShell from '../src/components/AuraEmbedShell.jsx';
import BankingServicesDashboard from '../src/components/BankingServicesDashboard.jsx';
import GuidedJourney from '../src/components/GuidedJourney.jsx';
import {
  DEFAULT_BANKING_SERVICES,
  VALID_SERVICE_IDS,
  resolveBankingServices,
} from '../src/config/bankingServices.js';
import { validateWidgetConfig } from '../src/config/widgetConfig.js';
import { DEFAULT_PRODUCTION_BACKEND_URL } from '../src/services/api.js';
import {
  AuraAssistantElement,
  registerAuraAssistant,
} from '../src/webcomponent/AuraAssistantElement.js';

// Automatically register <aura-assistant> safely when imported via npm or <script src="aura-widget.js">
registerAuraAssistant('aura-assistant');

const ACTIVE_WIDGETS = new Map();

function buildController(widgetId, element) {
  return {
    id: widgetId,
    element,
    open: () => element.open(),
    close: (restoreFocus = true) => element.close(restoreFocus),
    toggle: () => element.toggle(),
    resetChat: () => element.resetChat(),
    setLanguage: (lang) => element.configure({ language: lang }),
    updateConfig: (partial = {}) => element.configure(partial),
    destroy: () => {
      ACTIVE_WIDGETS.delete(widgetId);
      if (element.parentNode) {
        element.parentNode.removeChild(element);
      }
    },
  };
}

/**
 * Programmatic npm and script snippet initializer for AUra Floating Widget.
 * Creates an isolated <aura-assistant> Shadow DOM widget without requiring host React setup.
 */
export function initAuraWidget(options = {}) {
  if (typeof document === 'undefined') {
    return null;
  }

  registerAuraAssistant('aura-assistant');

  const config = validateWidgetConfig(options, { defaultMode: 'floating' });
  const widgetId = config.widgetId || 'aura-default-widget';

  const existing = ACTIVE_WIDGETS.get(widgetId);
  if (existing && existing.element?.isConnected) {
    existing.element.configure({
      ...options,
      mode: config.mode,
      widgetId,
    });
    return existing;
  }

  const element = document.createElement('aura-assistant');
  element.setAttribute('mode', config.mode);
  element.setAttribute('widget-id', widgetId);
  if (config.apiUrl) element.setAttribute('api-url', config.apiUrl);
  else if (typeof options.apiUrl === 'string' && options.apiUrl.trim()) {
    element.setAttribute('api-url', options.apiUrl.trim());
  }
  element.setAttribute('position', config.position);
  element.setAttribute('primary-color', config.primaryColor);
  element.setAttribute('brand-title', config.brandTitle);
  element.setAttribute('theme', config.theme);
  element.setAttribute('language', config.language);
  element.configure({
    ...options,
    mode: config.mode,
    widgetId,
  });

  const mountTarget =
    options.container ||
    options.target ||
    (config.mode === 'inline' ? document.body : document.body);

  if (mountTarget && typeof mountTarget.appendChild === 'function') {
    mountTarget.appendChild(element);
  }

  const controller = buildController(widgetId, element);
  ACTIVE_WIDGETS.set(widgetId, controller);
  return controller;
}

export function getAuraWidget(widgetId = 'aura-default-widget') {
  return ACTIVE_WIDGETS.get(widgetId) || null;
}

export function destroyAllAuraWidgets() {
  Array.from(ACTIVE_WIDGETS.values()).forEach((ctrl) => ctrl.destroy());
  ACTIVE_WIDGETS.clear();
}

function readScriptDatasetOptions(scriptEl) {
  if (!scriptEl?.dataset) return {};
  const d = scriptEl.dataset;
  return {
    apiUrl: d.apiUrl,
    chatEndpoint: d.chatEndpoint,
    sessionEndpoint: d.sessionEndpoint,
    feedbackEndpoint: d.feedbackEndpoint,
    timeoutMs: d.timeoutMs,
    mode: d.mode || 'floating',
    position: d.position,
    primaryColor: d.primaryColor,
    brandTitle: d.brandTitle,
    logoUrl: d.logoUrl,
    theme: d.theme,
    language: d.language,
    defaultOpen: d.defaultOpen,
    launcherLabel: d.launcherLabel,
    widgetId: d.widgetId,
    placeholder: d.placeholder,
    initialView: d.initialView,
    showServiceGrid: d.showServiceGrid,
    enabledServices: d.enabledServices,
  };
}

function autoInitFromScriptTags() {
  if (typeof document === 'undefined') return;
  const scripts = document.querySelectorAll(
    'script[data-aura-auto-init], script[data-aura-widget]'
  );
  scripts.forEach((scriptEl) => {
    if (scriptEl.__auraInitialized) return;
    scriptEl.__auraInitialized = true;
    initAuraWidget(readScriptDatasetOptions(scriptEl));
  });
}

if (typeof document !== 'undefined') {
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', autoInitFromScriptTags, { once: true });
  } else {
    autoInitFromScriptTags();
  }
}

export {
  App,
  AuraEmbedShell,
  BankingServicesDashboard,
  GuidedJourney,
  AuraAssistantElement,
  registerAuraAssistant,
  validateWidgetConfig,
  DEFAULT_PRODUCTION_BACKEND_URL,
  DEFAULT_BANKING_SERVICES,
  VALID_SERVICE_IDS,
  resolveBankingServices,
};
export default AuraAssistantElement;
