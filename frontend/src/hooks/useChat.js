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

function resolveFriendlyErrorMessage(error, copy) {
  switch (error?.code) {
    case 'TIMEOUT':
      return copy.errorTimeout || copy.apiUnavailableError;
    case 'RATE_LIMIT':
      return copy.errorRateLimit || copy.apiUnavailableError;
    case 'SERVER_ERROR':
      return copy.errorServer || copy.apiUnavailableError;
    case 'MALFORMED_RESPONSE':
    case 'EMPTY_RESPONSE':
      return copy.errorInvalidResponse || copy.apiUnavailableError;
    case 'NETWORK_ERROR':
      return copy.errorNetwork || copy.apiUnavailableError;
    case 'HTTP_ERROR':
      return copy.apiUnavailableError;
    case 'MISSING_URL':
    case 'INSECURE_URL':
      return error?.message || copy.apiUnavailableError;
    default:
      return copy.errorNetwork || copy.apiUnavailableError;
  }
}

/**
 * Custom hook encapsulating AUra text chat state, strict session generation isolation,
 * AbortController lifecycle cleanup, recent questions history, and friendly error handling.
 */
export function useChat({
  apiUrl,
  chatEndpoint,
  sessionEndpoint,
  feedbackEndpoint,
  timeoutMs,
  requireApiUrl = false,
  useWidgetDefault = false,
  initialLanguage,
  storageNamespace,
} = {}) {
  const [language, setLanguageState] = useState(() =>
    getInitialLanguage(initialLanguage, storageNamespace)
  );
  const [sessionId, setSessionId] = useState(() =>
    getOrCreateSessionId(storageNamespace)
  );
  const [messages, setMessages] = useState([]);
  const [inputText, setInputText] = useState('');
  const [recentQuestions, setRecentQuestions] = useState(DEFAULT_RECENT_QUESTIONS);
  const [isLoading, setIsLoading] = useState(false);

  const sessionIdRef = useRef(sessionId);
  const chatGenerationRef = useRef(0);
  const activeAbortRef = useRef(null);
  const isSubmittingRef = useRef(false);
  const isMountedRef = useRef(true);

  useEffect(() => {
    sessionIdRef.current = sessionId;
  }, [sessionId]);

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
      // Defer abort by a microtask so React StrictMode's simulated unmount/remount cycle
      // does not cancel an initial mount request while real unmounts abort cleanly.
      queueMicrotask(() => {
        if (isMountedRef.current) return;
        chatGenerationRef.current += 1;
        if (activeAbortRef.current) {
          activeAbortRef.current.abort();
          activeAbortRef.current = null;
        }
        isSubmittingRef.current = false;
      });
    };
  }, []);

  useEffect(() => {
    if (initialLanguage) {
      setLanguageState(normalizeLanguage(initialLanguage));
    }
  }, [initialLanguage]);

  const setLanguage = useCallback(
    (nextLang) => {
      const normalized = persistLanguage(nextLang, storageNamespace);
      setLanguageState(normalized);
    },
    [storageNamespace]
  );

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
    async (questionText) => {
      const requestGeneration = chatGenerationRef.current;
      const activeSessionId = sessionIdRef.current;

      if (activeAbortRef.current) {
        activeAbortRef.current.abort();
      }
      const abortController = new AbortController();
      activeAbortRef.current = abortController;

      isSubmittingRef.current = true;
      setIsLoading(true);
      const copy = getCopy(language);

      try {
        const result = await sendChatMessage(
          {
            message: questionText,
            sessionId: activeSessionId,
            language,
            signal: abortController.signal,
          },
          { apiUrl, chatEndpoint, timeoutMs, requireApiUrl, useWidgetDefault }
        );

        if (
          !isMountedRef.current ||
          abortController.signal.aborted ||
          chatGenerationRef.current !== requestGeneration
        ) {
          return;
        }

        const assistantMessage = {
          id: nextMessageId('ai'),
          role: 'assistant',
          content: result.answer,
          sources: result.sources,
          suggestedQuestions: result.suggestedQuestions,
          status: result.status || 'success',
          timestamp: new Date(),
          feedback: null,
          isError: false,
        };

        setMessages((prev) => {
          if (chatGenerationRef.current !== requestGeneration) return prev;
          return [...prev, assistantMessage];
        });

        if (
          result.sessionId &&
          chatGenerationRef.current === requestGeneration &&
          sessionIdRef.current === activeSessionId
        ) {
          sessionIdRef.current = result.sessionId;
          setSessionId(result.sessionId);
        }
      } catch (error) {
        if (
          !isMountedRef.current ||
          abortController.signal.aborted ||
          error?.isAborted ||
          error?.code === 'ABORTED' ||
          chatGenerationRef.current !== requestGeneration
        ) {
          return;
        }

        const errorMessage = {
          id: nextMessageId('err'),
          role: 'assistant',
          content: resolveFriendlyErrorMessage(error, copy),
          errorCode: error?.code || 'API_ERROR',
          retryQuestion: questionText,
          timestamp: new Date(),
          isError: true,
        };

        setMessages((prev) => {
          if (chatGenerationRef.current !== requestGeneration) return prev;
          return [...prev, errorMessage];
        });
      } finally {
        if (activeAbortRef.current === abortController) {
          activeAbortRef.current = null;
        }
        if (isMountedRef.current && chatGenerationRef.current === requestGeneration) {
          isSubmittingRef.current = false;
          setIsLoading(false);
        }
      }
    },
    [apiUrl, chatEndpoint, language, requireApiUrl, timeoutMs, useWidgetDefault]
  );

  const sendMessage = useCallback(
    async (rawText) => {
      const questionText = String(rawText || '').trim();
      if (!questionText || isLoading || isSubmittingRef.current) return false;

      isSubmittingRef.current = true;
      const userMessage = {
        id: nextMessageId('usr'),
        role: 'user',
        content: questionText,
        timestamp: new Date(),
      };

      setMessages((prev) => [...prev, userMessage]);
      addToRecentQuestions(questionText);
      await executeRequest(questionText);
      return true;
    },
    [addToRecentQuestions, executeRequest, isLoading]
  );

  const retryMessage = useCallback(
    async (errorMessageId, questionText) => {
      const cleaned = String(questionText || '').trim();
      if (!cleaned || isLoading || isSubmittingRef.current) return;
      isSubmittingRef.current = true;

      // Remove the failed error card before retrying so the original user question stays cleanly above
      setMessages((prev) => prev.filter((m) => m.id !== errorMessageId));
      await executeRequest(cleaned);
    },
    [executeRequest, isLoading]
  );

  const startNewChat = useCallback(() => {
    chatGenerationRef.current += 1;
    if (activeAbortRef.current) {
      activeAbortRef.current.abort();
      activeAbortRef.current = null;
    }
    isSubmittingRef.current = false;
    const nextSessionId = resetSessionId(storageNamespace);
    sessionIdRef.current = nextSessionId;
    setSessionId(nextSessionId);
    setMessages([]);
    setInputText('');
    setIsLoading(false);
  }, [storageNamespace]);

  const setFeedback = useCallback(
    (messageId, rating) => {
      setMessages((prev) =>
        prev.map((msg) => {
          if (msg.id !== messageId) return msg;
          const nextRating = msg.feedback === rating ? null : rating;
          if (nextRating) {
            submitMessageFeedback(
              { messageId, sessionId: sessionIdRef.current, rating: nextRating },
              { apiUrl, feedbackEndpoint, timeoutMs, requireApiUrl, useWidgetDefault }
            );
          }
          return { ...msg, feedback: nextRating };
        })
      );
    },
    [apiUrl, feedbackEndpoint, requireApiUrl, timeoutMs, useWidgetDefault]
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
