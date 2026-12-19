import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { X } from 'lucide-react';
import Navbar from './components/Navbar.jsx';
import AssistantHeader from './components/AssistantHeader.jsx';
import Sidebar from './components/Sidebar.jsx';
import ChatWindow from './components/ChatWindow.jsx';
import MessageInput from './components/MessageInput.jsx';
import ActionModal from './components/ActionModal.jsx';
import BankingServicesDashboard from './components/BankingServicesDashboard.jsx';
import GuidedJourney from './components/GuidedJourney.jsx';
import { resolveBankingServices } from './config/bankingServices.js';
import { useChat } from './hooks/useChat.js';
import { getCopy, getSuggestedQuestions } from './utils/i18n.js';

function hexToRgba(hex, alpha) {
  const cleaned = String(hex || '').trim().replace(/^#/, '');
  if (!/^[0-9a-fA-F]{6}$/.test(cleaned)) return null;
  const r = parseInt(cleaned.slice(0, 2), 16);
  const g = parseInt(cleaned.slice(2, 4), 16);
  const b = parseInt(cleaned.slice(4, 6), 16);
  return `rgba(${r}, ${g}, ${b}, ${alpha})`;
}

/**
 * Core AUra Banking Discovery Assistant component.
 * Supports full-viewport standalone desktop/tablet/mobile rendering, inline Shadow DOM embedding,
 * and floating widget mode with Banking Services Dashboard and Guided Journeys.
 */
export default function App({
  apiUrl,
  chatEndpoint,
  sessionEndpoint,
  feedbackEndpoint,
  timeoutMs,
  language: initialLanguage,
  theme = 'light',
  brandTitle,
  logoUrl,
  primaryColor,
  placeholder,
  embedded = false,
  isWidget = false,
  showNavbar,
  showServiceGrid = false,
  initialView,
  enabledServices,
  servicesConfig,
  widgetId,
  resetSignal = 0,
  onMinimize,
  onClose,
  onLanguageChange,
  onSessionChange,
  initialQuestion,
  onInitialQuestionHandled,
  initialFeature,
  onInitialFeatureHandled,
  onReturnToWelcome,
}) {
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [modalType, setModalType] = useState(null);
  const [noticeText, setNoticeText] = useState('');
  const [demoUser, setDemoUser] = useState(null);
  const [languageOpenSignal, setLanguageOpenSignal] = useState(0);
  const [languageHighlighted, setLanguageHighlighted] = useState(false);

  const defaultView = showServiceGrid && initialView !== 'chat' ? 'HOME' : 'CHAT';
  const [activeView, setActiveView] = useState(defaultView);
  const [selectedCategoryId, setSelectedCategoryId] = useState(null);

  const shouldShowNavbar = showNavbar !== undefined ? showNavbar : !isWidget;

  const chat = useChat({
    apiUrl,
    chatEndpoint,
    sessionEndpoint,
    feedbackEndpoint,
    timeoutMs,
    useWidgetDefault: Boolean(isWidget),
    initialLanguage,
    storageNamespace: widgetId,
  });
  const { sendMessage, startNewChat } = chat;
  const messageInputRef = useRef(null);
  const handledQuestionKeyRef = useRef(null);
  const handledFeatureIdRef = useRef(null);
  const noticeTimerRef = useRef(null);
  const lastResetSignalRef = useRef(resetSignal);

  useEffect(() => {
    onSessionChange?.(chat.sessionId);
  }, [chat.sessionId, onSessionChange]);

  useEffect(() => {
    if (lastResetSignalRef.current === resetSignal) return;
    lastResetSignalRef.current = resetSignal;
    startNewChat();
    setSelectedCategoryId(null);
    setNoticeText('');
    setActiveView(showServiceGrid && initialView !== 'chat' ? 'HOME' : 'CHAT');
  }, [initialView, resetSignal, showServiceGrid, startNewChat]);

  const sendAndShowChat = useCallback(
    (rawText) => {
      const cleaned = String(rawText || '').trim();
      if (cleaned) {
        setActiveView('CHAT');
      }
      return sendMessage(rawText);
    },
    [sendMessage]
  );

  const showNotice = useCallback((msg, { autoHideMs = 0 } = {}) => {
    if (noticeTimerRef.current) {
      clearTimeout(noticeTimerRef.current);
      noticeTimerRef.current = null;
    }
    setNoticeText(msg);
    if (autoHideMs > 0) {
      noticeTimerRef.current = setTimeout(() => {
        setNoticeText('');
        noticeTimerRef.current = null;
      }, autoHideMs);
    }
  }, []);

  useEffect(() => {
    return () => {
      if (noticeTimerRef.current) {
        clearTimeout(noticeTimerRef.current);
      }
    };
  }, []);

  useEffect(() => {
    const questionText =
      typeof initialQuestion === 'string'
        ? initialQuestion
        : initialQuestion?.text;
    if (!questionText) return;

    const questionKey =
      typeof initialQuestion === 'string'
        ? `str:${initialQuestion}`
        : `id:${initialQuestion.id}`;
    if (handledQuestionKeyRef.current === questionKey) return;

    handledQuestionKeyRef.current = questionKey;
    sendAndShowChat(questionText);
    onInitialQuestionHandled?.(initialQuestion?.id);
  }, [initialQuestion, onInitialQuestionHandled, sendAndShowChat]);

  useEffect(() => {
    const featureKey = initialFeature?.feature;
    if (!featureKey) return undefined;
    if (handledFeatureIdRef.current === initialFeature.id) return undefined;

    if (featureKey === 'voice') {
      const featureId = initialFeature.id;
      const timerId = setTimeout(() => {
        if (handledFeatureIdRef.current === featureId) return;
        handledFeatureIdRef.current = featureId;
        setModalType(null);
        messageInputRef.current?.startDictation();
        onInitialFeatureHandled?.(featureId);
      }, 0);
      return () => clearTimeout(timerId);
    }

    handledFeatureIdRef.current = initialFeature.id;

    if (featureKey === 'search') {
      setModalType('search');
    } else if (featureKey === 'ask') {
      setModalType(null);
      messageInputRef.current?.focusInput();
    } else if (featureKey === 'language') {
      setModalType(null);
      setLanguageOpenSignal((prev) => prev + 1);
      setLanguageHighlighted(true);
      showNotice(
        'Multilingual Support: Select English, Hindi, or Hinglish from the language selector above.'
      );
    } else if (featureKey === 'verified') {
      setModalType(null);
      showNotice(
        'Verified Information: AUra provides source-grounded answers with official AU Bank citation links below responses. Ask a question to view source citations.'
      );
      messageInputRef.current?.focusInput();
    } else if (featureKey === 'followup') {
      setModalType(null);
      showNotice(
        'Follow-up Questions: Continue any conversation naturally by clicking related follow-up question pills shown below AUra responses.'
      );
      messageInputRef.current?.focusInput();
    }

    onInitialFeatureHandled?.(initialFeature.id);
    return undefined;
  }, [initialFeature, onInitialFeatureHandled, showNotice]);

  const copy = useMemo(() => getCopy(chat.language), [chat.language]);
  const suggestedQuestions = useMemo(
    () => getSuggestedQuestions(chat.language),
    [chat.language]
  );

  const services = useMemo(
    () =>
      resolveBankingServices({
        enabledServices,
        servicesConfig,
        language: chat.language,
      }),
    [chat.language, enabledServices, servicesConfig]
  );

  const selectedService = useMemo(
    () => services.find((svc) => svc.id === selectedCategoryId) || null,
    [selectedCategoryId, services]
  );

  const shellStyle = useMemo(() => {
    if (!primaryColor) return undefined;
    const tint = hexToRgba(primaryColor, 0.1);
    const borderTint = hexToRgba(primaryColor, 0.28);
    return {
      '--aura-brand-primary': primaryColor,
      '--aura-brand-primary-hover': primaryColor,
      ...(tint ? { '--aura-brand-tint': tint } : {}),
      ...(borderTint ? { '--aura-brand-border': borderTint } : {}),
    };
  }, [primaryColor]);

  const handleLanguageChange = (nextLang) => {
    chat.setLanguage(nextLang);
    setLanguageHighlighted(false);
    onLanguageChange?.(nextLang);
  };

  const handleNewChat = () => {
    chat.startNewChat();
    setSelectedCategoryId(null);
    setNoticeText('');
    setActiveView('CHAT');
  };

  const handleResetChat = () => {
    chat.startNewChat();
    setSelectedCategoryId(null);
    setNoticeText('');
    setActiveView(showServiceGrid && initialView !== 'chat' ? 'HOME' : 'CHAT');
  };

  const handleBrandClick = () => {
    if (onReturnToWelcome) {
      onReturnToWelcome();
    } else if (showServiceGrid) {
      setActiveView('HOME');
    } else {
      handleNewChat();
    }
  };

  const handleDictationError = useCallback(
    (msg) => {
      showNotice(msg, { autoHideMs: 6000 });
    },
    [showNotice]
  );

  const renderMainPanel = () => {
    if (showServiceGrid && activeView === 'HOME') {
      return (
        <BankingServicesDashboard
          copy={copy}
          services={services}
          messagesCount={chat.messages.length}
          onResumeChat={() => setActiveView('CHAT')}
          onSelectService={(service) => {
            setSelectedCategoryId(service.id);
            setActiveView('CATEGORY');
          }}
        />
      );
    }

    if (showServiceGrid && activeView === 'CATEGORY' && selectedService) {
      return (
        <GuidedJourney
          service={selectedService}
          copy={copy}
          isLoading={chat.isLoading}
          messagesCount={chat.messages.length}
          onResumeChat={() => setActiveView('CHAT')}
          onBack={() => setActiveView('HOME')}
          onSelectQuestion={(question) => sendAndShowChat(question)}
        />
      );
    }

    return (
      <ChatWindow
        messages={chat.messages}
        isLoading={chat.isLoading}
        copy={copy}
        suggestedQuestions={suggestedQuestions}
        onSelectQuestion={sendAndShowChat}
        onFeedback={chat.setFeedback}
        onRetry={chat.retryMessage}
      />
    );
  };

  return (
    <div
      className={`aura-shell ${embedded ? 'aura-shell--embedded' : ''} ${
        isWidget ? 'aura-shell--compact' : ''
      }`}
      data-theme={theme}
      style={shellStyle}
    >
      {shouldShowNavbar && (
        <Navbar
          copy={copy}
          onToggleSidebar={() => setSidebarOpen((prev) => !prev)}
          onOpenSearch={() => setModalType('search')}
          onOpenPortalModal={(type) => setModalType(type)}
          onBrandClick={handleBrandClick}
          demoUser={demoUser}
        />
      )}

      <main className="aura-workspace-frame">
        <div className="aura-workspace-card">
          <AssistantHeader
            copy={copy}
            brandTitle={brandTitle}
            logoUrl={logoUrl}
            language={chat.language}
            onLanguageChange={handleLanguageChange}
            languageOpenSignal={languageOpenSignal}
            languageHighlighted={languageHighlighted}
            showHomeButton={showServiceGrid}
            onHomeClick={() => setActiveView('HOME')}
            showResetButton={isWidget}
            onResetChat={handleResetChat}
            showMinimizeButton={Boolean(onMinimize)}
            onMinimize={onMinimize}
            showCloseButton={Boolean(onClose)}
            onClose={onClose}
          />

          <div className="aura-workspace-body">
            {!isWidget && (
              <Sidebar
                copy={copy}
                isOpen={sidebarOpen}
                onClose={() => setSidebarOpen(false)}
                onNewChat={handleNewChat}
                recentQuestions={chat.recentQuestions}
                suggestedQuestions={suggestedQuestions}
                onSelectQuestion={sendAndShowChat}
                isLoading={chat.isLoading}
              />
            )}

            <section className="aura-chat-panel" aria-label="AUra Assistant workspace">
              {renderMainPanel()}

              {noticeText && (
                <div
                  role="status"
                  style={{
                    margin: '0 28px 6px',
                    padding: '8px 12px',
                    borderRadius: 10,
                    background: 'var(--aura-grey-light)',
                    border: '1px solid var(--aura-border-grey)',
                    color: 'var(--aura-text)',
                    fontSize: 12.5,
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    gap: 10,
                  }}
                >
                  <span>{noticeText}</span>
                  <button
                    type="button"
                    onClick={() => setNoticeText('')}
                    aria-label="Dismiss notice"
                    style={{
                      border: 'none',
                      background: 'transparent',
                      color: 'var(--aura-text-muted)',
                      display: 'inline-flex',
                      alignItems: 'center',
                      padding: 2,
                    }}
                  >
                    <X size={14} />
                  </button>
                </div>
              )}

              <div className="aura-bottom-dock">
                <div className="aura-bottom-dock__main">
                  <MessageInput
                    ref={messageInputRef}
                    copy={copy}
                    language={chat.language}
                    value={chat.inputText}
                    onChange={chat.setInputText}
                    onSendMessage={sendAndShowChat}
                    isLoading={chat.isLoading}
                    onVoiceDictationError={handleDictationError}
                    placeholder={placeholder}
                  />
                </div>
              </div>
            </section>
          </div>
        </div>
      </main>

      {shouldShowNavbar && (
        <ActionModal
          modalType={modalType}
          onClose={() => setModalType(null)}
          recentQuestions={chat.recentQuestions}
          suggestedQuestions={suggestedQuestions}
          onSelectQuestion={sendAndShowChat}
          demoUser={demoUser}
          onDemoLogin={(user) => setDemoUser(user)}
          onDemoLogout={() => setDemoUser(null)}
        />
      )}
    </div>
  );
}
