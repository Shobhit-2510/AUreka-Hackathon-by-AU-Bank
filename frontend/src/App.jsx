import React, { useMemo, useState } from 'react';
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
}) {
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [modalType, setModalType] = useState(null);
  const [noticeText, setNoticeText] = useState('');

  const chat = useChat({ apiUrl, initialLanguage });

  const copy = useMemo(() => getCopy(chat.language), [chat.language]);
  const suggestedQuestions = useMemo(
    () => getSuggestedQuestions(chat.language),
    [chat.language]
  );

  const handleLanguageChange = (nextLang) => {
    chat.setLanguage(nextLang);
    onLanguageChange?.(nextLang);
  };

  const handleNewChat = () => {
    chat.startNewChat();
    setNoticeText('');
  };

  const handleDictationError = (msg) => {
    setNoticeText(msg);
    setTimeout(() => setNoticeText(''), 4000);
  };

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
        onBrandClick={handleNewChat}
      />

      <main className="aura-workspace-frame">
        <div className="aura-workspace-card">
          <AssistantHeader
            copy={copy}
            brandTitle={brandTitle}
            language={chat.language}
            onLanguageChange={handleLanguageChange}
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
                  }}
                >
                  {noticeText}
                </div>
              )}

              <div className="aura-bottom-dock">
                <div className="aura-bottom-dock__main">
                  <MessageInput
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
      />
    </div>
  );
}
