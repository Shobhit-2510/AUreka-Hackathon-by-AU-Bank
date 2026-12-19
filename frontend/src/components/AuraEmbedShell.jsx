import React, { useCallback, useEffect, useRef, useState } from 'react';
import App from '../App.jsx';
import WidgetLauncher from './WidgetLauncher.jsx';
import { validateWidgetConfig } from '../config/widgetConfig.js';
import { getCopy } from '../utils/i18n.js';

/**
 * Reusable embeddable wrapper around App.jsx supporting:
 * - Floating widget mode (closed purple launcher by default -> lazy-mounted panel -> conversation preserved)
 * - Legacy inline embedding mode (preserves backward compatibility)
 */
export default function AuraEmbedShell({
  apiUrl,
  chatEndpoint,
  sessionEndpoint,
  feedbackEndpoint,
  timeoutMs,
  mode = 'floating',
  position = 'bottom-right',
  primaryColor = '#713B8E',
  brandTitle = 'AUra Assistant',
  logoUrl,
  theme = 'light',
  language = 'English',
  defaultOpen = false,
  launcherLabel,
  widgetId,
  placeholder,
  initialView = 'services',
  showServiceGrid,
  enabledServices,
  servicesConfig,
  showNavbar,
  controlCommand,
  onLanguageChange,
  onOpenChange,
  onSessionChange,
  onReset,
}) {
  const normalized = validateWidgetConfig(
    {
      apiUrl,
      chatEndpoint,
      sessionEndpoint,
      feedbackEndpoint,
      timeoutMs,
      mode,
      position,
      primaryColor,
      brandTitle,
      logoUrl,
      theme,
      language,
      defaultOpen,
      launcherLabel,
      widgetId,
      placeholder,
      initialView,
      showServiceGrid,
      enabledServices,
      servicesConfig,
      showNavbar,
    },
    { defaultMode: mode }
  );

  const [isOpen, setIsOpen] = useState(
    normalized.mode === 'inline' ? true : normalized.defaultOpen
  );
  const [hasOpened, setHasOpened] = useState(
    normalized.mode === 'inline' ? true : normalized.defaultOpen
  );
  const [resetSignal, setResetSignal] = useState(0);
  const [activeLanguage, setActiveLanguage] = useState(normalized.language);

  useEffect(() => {
    setActiveLanguage(normalized.language);
  }, [normalized.language]);

  const launcherRef = useRef(null);
  const panelRef = useRef(null);
  const prevOpenRef = useRef(isOpen);
  const lastCommandIdRef = useRef(null);

  const openWidget = useCallback(() => {
    setHasOpened(true);
    setIsOpen(true);
  }, []);

  const closeWidget = useCallback((restoreFocus = true) => {
    setIsOpen(false);
    if (restoreFocus) {
      setTimeout(() => {
        launcherRef.current?.focus?.();
      }, 0);
    }
  }, []);

  const toggleWidget = useCallback(() => {
    setIsOpen((prev) => {
      const next = !prev;
      if (next) {
        setHasOpened(true);
      } else {
        setTimeout(() => {
          launcherRef.current?.focus?.();
        }, 0);
      }
      return next;
    });
  }, []);

  const resetWidgetChat = useCallback(() => {
    setResetSignal((prev) => prev + 1);
    onReset?.();
  }, [onReset]);

  useEffect(() => {
    if (!controlCommand || controlCommand.id === lastCommandIdRef.current) return;
    lastCommandIdRef.current = controlCommand.id;
    switch (controlCommand.type) {
      case 'open':
        openWidget();
        break;
      case 'close':
        closeWidget(controlCommand.restoreFocus !== false);
        break;
      case 'toggle':
        toggleWidget();
        break;
      case 'reset':
        resetWidgetChat();
        break;
      default:
        break;
    }
  }, [closeWidget, controlCommand, openWidget, resetWidgetChat, toggleWidget]);

  useEffect(() => {
    if (prevOpenRef.current !== isOpen) {
      prevOpenRef.current = isOpen;
      onOpenChange?.(isOpen);
    }
  }, [isOpen, onOpenChange]);

  const handlePanelKeyDown = (event) => {
    if (event.key === 'Escape' && normalized.mode === 'floating' && isOpen) {
      event.preventDefault();
      event.stopPropagation();
      closeWidget(true);
    }
  };

  const handleInnerLanguageChange = useCallback(
    (nextLang) => {
      setActiveLanguage(nextLang);
      onLanguageChange?.(nextLang);
    },
    [onLanguageChange]
  );

  const copy = getCopy(activeLanguage);
  const effectiveLauncherLabel =
    launcherLabel && launcherLabel !== 'Chat with AUra'
      ? launcherLabel
      : copy.launcherLabel || normalized.launcherLabel;

  // Legacy inline embed mode: preserve original full-inline layout unless service grid enabled
  if (normalized.mode === 'inline') {
    if (normalized.configError) {
      return (
        <div
          className="aura-shell aura-shell--embedded"
          data-theme={normalized.theme}
          style={{ '--aura-brand-primary': normalized.primaryColor }}
        >
          <div className="aura-widget-config-error" role="alert">
            <strong>AUra Configuration Error</strong>
            <p>{normalized.configError}</p>
            <p className="aura-widget-config-error__hint">
              Example: <code>&lt;aura-assistant api-url=&quot;https://your-backend.example.com&quot;&gt;</code>
            </p>
          </div>
        </div>
      );
    }

    return (
      <App
        apiUrl={normalized.apiUrl ?? normalized.apiUrlRaw}
        chatEndpoint={normalized.chatEndpoint}
        sessionEndpoint={normalized.sessionEndpoint}
        feedbackEndpoint={normalized.feedbackEndpoint}
        timeoutMs={normalized.timeoutMs}
        language={language}
        theme={normalized.theme}
        brandTitle={normalized.brandTitle}
        logoUrl={normalized.logoUrl}
        primaryColor={normalized.primaryColor}
        placeholder={normalized.placeholder}
        embedded={true}
        isWidget={Boolean(normalized.showServiceGrid)}
        showNavbar={normalized.showNavbar !== undefined ? normalized.showNavbar : true}
        showServiceGrid={normalized.showServiceGrid}
        initialView={normalized.initialView}
        enabledServices={normalized.enabledServices}
        servicesConfig={normalized.servicesConfig}
        widgetId={normalized.widgetId}
        resetSignal={resetSignal}
        onLanguageChange={onLanguageChange}
        onSessionChange={onSessionChange}
      />
    );
  }

  return (
    <div
      className={`aura-widget-root aura-widget-root--${normalized.position}`}
      style={{ '--aura-brand-primary': normalized.primaryColor }}
    >
      {hasOpened && (
        <div
          ref={panelRef}
          className={`aura-widget-panel aura-widget-panel--${normalized.position} ${
            isOpen ? 'aura-widget-panel--open' : 'aura-widget-panel--hidden'
          }`}
          role="dialog"
          aria-label={normalized.brandTitle}
          aria-modal="false"
          aria-hidden={!isOpen}
          hidden={!isOpen}
          onKeyDown={handlePanelKeyDown}
        >
          {normalized.configError ? (
            <div className="aura-shell aura-shell--embedded aura-shell--compact" data-theme={normalized.theme}>
              <div className="aura-widget-config-error" role="alert">
                <div className="aura-widget-config-error__head">
                  <strong>AUra Configuration Error</strong>
                  <button
                    type="button"
                    className="aura-widget-config-error__close"
                    onClick={() => closeWidget(true)}
                    aria-label={copy.closeAria || 'Close assistant'}
                  >
                    ×
                  </button>
                </div>
                <p>{normalized.configError}</p>
                <p className="aura-widget-config-error__hint">
                  Pass <code>apiUrl: &quot;https://your-backend-url&quot;</code> (or{' '}
                  <code>&quot;http://localhost:&lt;port&gt;&quot;</code> for local development).
                </p>
              </div>
            </div>
          ) : (
            <App
              apiUrl={normalized.apiUrl ?? normalized.apiUrlRaw}
              chatEndpoint={normalized.chatEndpoint}
              sessionEndpoint={normalized.sessionEndpoint}
              feedbackEndpoint={normalized.feedbackEndpoint}
              timeoutMs={normalized.timeoutMs}
              language={normalized.language}
              theme={normalized.theme}
              brandTitle={normalized.brandTitle}
              logoUrl={normalized.logoUrl}
              primaryColor={normalized.primaryColor}
              placeholder={normalized.placeholder}
              embedded={true}
              isWidget={true}
              showNavbar={false}
              showServiceGrid={normalized.showServiceGrid}
              initialView={normalized.initialView}
              enabledServices={normalized.enabledServices}
              servicesConfig={normalized.servicesConfig}
              widgetId={normalized.widgetId}
              resetSignal={resetSignal}
              onMinimize={() => closeWidget(true)}
              onClose={() => closeWidget(true)}
              onLanguageChange={handleInnerLanguageChange}
              onSessionChange={onSessionChange}
            />
          )}
        </div>
      )}

      <WidgetLauncher
        ref={launcherRef}
        isOpen={isOpen}
        onToggle={toggleWidget}
        launcherLabel={effectiveLauncherLabel}
        position={normalized.position}
        primaryColor={normalized.primaryColor}
      />
    </div>
  );
}
