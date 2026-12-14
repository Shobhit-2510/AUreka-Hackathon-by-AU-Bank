import { useCallback, useEffect, useRef, useState } from 'react';
import { sendChatMessage, submitMessageFeedback } from '../services/chatService.js';
import { getOrCreateSessionId, resetSessionId } from '../services/sessionService.js';
import {
  getInitialLanguage,
  normalizeLanguage,
  persistLanguage,
} from '../services/languageService.js';
import { DEFAULT_RECENT_QUESTIONS, getCopy } from '../utils/i18n.js';

let msgCounter = 0;
function nextMessageId(prefix = 'msg') {
  msgCounter += 1;
  return `${prefix}_${Date.now()}_${msgCounter}`;
}

/**
 * Custom hook encapsulating AUra text chat state, session management,
 * recent questions history, retries, and error handling.
 */
export function useChat({ apiUrl, initialLanguage } = {}) {
  const [language, setLanguageState] = useState(() =>
    getInitialLanguage(initialLanguage)
  );
  const [sessionId, setSessionId] = useState(() => getOrCreateSessionId());
  const [messages, setMessages] = useState([]);
  const [inputText, setInputText] = useState('');
  const [recentQuestions, setRecentQuestions] = useState(DEFAULT_RECENT_QUESTIONS);
  const [isLoading, setIsLoading] = useState(false);
  const isSubmittingRef = useRef(false);

  useEffect(() => {
    if (initialLanguage) {
      setLanguageState(normalizeLanguage(initialLanguage));
    }
  }, [initialLanguage]);

  const setLanguage = useCallback((nextLang) => {
    const normalized = persistLanguage(nextLang);
    setLanguageState(normalized);
  }, []);

  const addToRecentQuestions = useCallback((question) => {
    const cleaned = question.trim();
    if (!cleaned) return;
    setRecentQuestions((prev) => {
      const filtered = prev.filter(
        (item) => item.toLowerCase() !== cleaned.toLowerCase()
      );
      return [cleaned, ...filtered].slice(0, 6);
    });
  }, []);

  const executeRequest = useCallback(
    async (questionText, attachment = null) => {
      isSubmittingRef.current = true;
      setIsLoading(true);
      const copy = getCopy(language);

      try {
        const result = await sendChatMessage(
          {
            message: questionText,
            sessionId,
            language,
            attachment,
          },
          { apiUrl }
        );

        const assistantMessage = {
          id: nextMessageId('ai'),
          role: 'assistant',
          content: result.answer,
          sources: result.sources,
          suggestedQuestions: result.suggestedQuestions,
          timestamp: new Date(),
          feedback: null,
          isError: false,
        };

        setMessages((prev) => [...prev, assistantMessage]);
        if (result.sessionId) {
          setSessionId(result.sessionId);
        }
      } catch (error) {
        const errorMessage = {
          id: nextMessageId('err'),
          role: 'assistant',
          content: copy.apiUnavailableError,
          technicalDetail: error?.technicalMessage || error?.message || 'Failed to fetch',
          retryQuestion: questionText,
          retryAttachment: attachment,
          timestamp: new Date(),
          isError: true,
        };

        setMessages((prev) => [...prev, errorMessage]);
      } finally {
        isSubmittingRef.current = false;
        setIsLoading(false);
      }
    },
    [apiUrl, language, sessionId]
  );

  const sendMessage = useCallback(
    async (rawText, attachment = null) => {
      const questionText = String(rawText || '').trim();
      if (!questionText || isLoading || isSubmittingRef.current) return false;

      isSubmittingRef.current = true;
      const userMessage = {
        id: nextMessageId('usr'),
        role: 'user',
        content: questionText,
        attachment,
        timestamp: new Date(),
      };

      setMessages((prev) => [...prev, userMessage]);
      addToRecentQuestions(questionText);
      await executeRequest(questionText, attachment);
      return true;
    },
    [addToRecentQuestions, executeRequest, isLoading]
  );

  const retryMessage = useCallback(
    async (errorMessageId, questionText) => {
      if (!questionText || isLoading || isSubmittingRef.current) return;
      isSubmittingRef.current = true;
      const target = messages.find((m) => m.id === errorMessageId);
      const attachment = target?.retryAttachment || null;

      // Remove the failed error card before retrying so the original user question stays cleanly above
      setMessages((prev) => prev.filter((m) => m.id !== errorMessageId));
      await executeRequest(questionText, attachment);
    },
    [executeRequest, isLoading, messages]
  );

  const startNewChat = useCallback(() => {
    isSubmittingRef.current = false;
    setMessages([]);
    setInputText('');
    setSessionId(resetSessionId());
    setIsLoading(false);
  }, []);

  const setFeedback = useCallback(
    (messageId, rating) => {
      setMessages((prev) =>
        prev.map((msg) => {
          if (msg.id !== messageId) return msg;
          const nextRating = msg.feedback === rating ? null : rating;
          if (nextRating) {
            submitMessageFeedback(
              { messageId, sessionId, rating: nextRating },
              { apiUrl }
            );
          }
          return { ...msg, feedback: nextRating };
        })
      );
    },
    [apiUrl, sessionId]
  );

  return {
    language,
    setLanguage,
    sessionId,
    messages,
    inputText,
    setInputText,
    recentQuestions,
    isLoading,
    sendMessage,
    retryMessage,
    startNewChat,
    setFeedback,
  };
}
