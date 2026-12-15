import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { X } from 'lucide-react';
import Navbar from './components/Navbar.jsx';
import AssistantHeader from './components/AssistantHeader.jsx';
import Sidebar from './components/Sidebar.jsx';
import ChatWindow from './components/ChatWindow.jsx';
import MessageInput from './components/MessageInput.jsx';
import ActionModal from './components/ActionModal.jsx';
import { useChat } from './hooks/useChat.js';
import { getCopy, getSuggestedQuestions } from './utils/i18n.js';

/**
 * Full-page AUra Banking Discovery Assistant application component.
 * Supports full-viewport desktop/tablet/mobile rendering and Shadow DOM embedding.
 * Currently operates in Text Chat mode with ordinary Speech-to-Text composer dictation.
 */
export default function App({
  apiUrl,
  language: initialLanguage,
  theme = 'light',
  brandTitle,
  embedded = false,
  onLanguageChange,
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

  const chat = useChat({ apiUrl, initialLanguage });
  const { sendMessage } = chat;
  const messageInputRef = useRef(null);
  const handledQuestionKeyRef = useRef(null);
  const handledFeatureIdRef = useRef(null);
  const noticeTimerRef = useRef(null);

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
    sendMessage(questionText);
    onInitialQuestionHandled?.(initialQuestion?.id);
  }, [initialQuestion, onInitialQuestionHandled, sendMessage]);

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

  const handleLanguageChange = (nextLang) => {
    chat.setLanguage(nextLang);
    setLanguageHighlighted(false);
    onLanguageChange?.(nextLang);
  };

  const handleNewChat = () => {
    chat.startNewChat();
    setNoticeText('');
  };

  const handleBrandClick = () => {
    if (onReturnToWelcome) {
      onReturnToWelcome();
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

  return (
    <div
      className={`aura-shell ${embedded ? 'aura-shell--embedded' : ''}`}
      data-theme={theme}
    >
      <Navbar
        copy={copy}
        onToggleSidebar={() => setSidebarOpen((prev) => !prev)}
        onOpenSearch={() => setModalType('search')}
        onOpenPortalModal={(type) => setModalType(type)}
        onBrandClick={handleBrandClick}
        demoUser={demoUser}
      />

      <main className="aura-workspace-frame">
        <div className="aura-workspace-card">
          <AssistantHeader
            copy={copy}
            brandTitle={brandTitle}
            language={chat.language}
            onLanguageChange={handleLanguageChange}
            languageOpenSignal={languageOpenSignal}
            languageHighlighted={languageHighlighted}
          />

          <div className="aura-workspace-body">
            <Sidebar
              copy={copy}
              isOpen={sidebarOpen}
              onClose={() => setSidebarOpen(false)}
              onNewChat={handleNewChat}
              recentQuestions={chat.recentQuestions}
              suggestedQuestions={suggestedQuestions}
              onSelectQuestion={chat.sendMessage}
              isLoading={chat.isLoading}
            />

            <section className="aura-chat-panel" aria-label="AUra Assistant workspace">
              <ChatWindow
                messages={chat.messages}
                isLoading={chat.isLoading}
                copy={copy}
                suggestedQuestions={suggestedQuestions}
                onSelectQuestion={chat.sendMessage}
                onFeedback={chat.setFeedback}
                onRetry={chat.retryMessage}
              />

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
                    onSendMessage={chat.sendMessage}
                    isLoading={chat.isLoading}
                    onVoiceDictationError={handleDictationError}
                  />
                </div>
              </div>
            </section>
          </div>
        </div>
      </main>

      <ActionModal
        modalType={modalType}
        onClose={() => setModalType(null)}
        recentQuestions={chat.recentQuestions}
        suggestedQuestions={suggestedQuestions}
        onSelectQuestion={chat.sendMessage}
        demoUser={demoUser}
        onDemoLogin={(user) => setDemoUser(user)}
        onDemoLogout={() => setDemoUser(null)}
      />
    </div>
  );
}
