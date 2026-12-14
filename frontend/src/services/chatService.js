import { apiRequest, resolveApiConfig } from './api.js';

/**
 * Normalizes backend chat responses so backend schema changes require editing only this mapper.
 * Proposed contract:
 *   { answer: string, sources: [{ title, url }], suggested_questions: string[], status: string }
 */
export function normalizeChatResponse(raw) {
  if (!raw || typeof raw !== 'object') {
    return {
      answer: typeof raw === 'string' ? raw : '',
      sources: [],
      suggestedQuestions: [],
      status: 'success',
    };
  }

  const answer =
    raw.answer ?? raw.response ?? raw.reply ?? raw.message ?? raw.content ?? '';

  const rawSources = raw.sources ?? raw.citations ?? raw.references ?? [];
  const sources = Array.isArray(rawSources)
    ? rawSources
        .map((src) => ({
          title: src?.title || src?.name || src?.label || 'AU Bank Reference',
          url: src?.url || src?.link || src?.href || '',
        }))
        .filter((src) => Boolean(src.title))
    : [];

  const rawFollowUps =
    raw.suggested_questions ??
    raw.follow_up_questions ??
    raw.followUps ??
    raw.suggestions ??
    [];

  const suggestedQuestions = Array.isArray(rawFollowUps)
    ? rawFollowUps.filter((item) => typeof item === 'string' && item.trim().length > 0)
    : [];

  return {
    answer: String(answer),
    sources,
    suggestedQuestions,
    status: raw.status || 'success',
    sessionId: raw.session_id || raw.sessionId || null,
  };
}

/**
 * Sends a text message to the FastAPI text chat endpoint.
 * Never falls back silently to mock answers when backend is unreachable.
 */
export async function sendChatMessage(
  { message, sessionId, language, attachment = null },
  configOverrides = {}
) {
  const { chatEndpoint } = resolveApiConfig(configOverrides);

  const payload = {
    message,
    session_id: sessionId,
    language,
    ...(attachment ? { attachment } : {}),
  };

  const data = await apiRequest(
    chatEndpoint,
    {
      method: 'POST',
      body: payload,
    },
    configOverrides
  );

  return normalizeChatResponse(data);
}

/**
 * Optional feedback submission endpoint (best-effort; silently ignores if backend is unavailable).
 */
export async function submitMessageFeedback(
  { messageId, sessionId, rating },
  configOverrides = {}
) {
  const { feedbackEndpoint } = resolveApiConfig(configOverrides);
  try {
    await apiRequest(
      feedbackEndpoint,
      {
        method: 'POST',
        body: {
          message_id: messageId,
          session_id: sessionId,
          rating,
        },
        timeoutMs: 5000,
      },
      configOverrides
    );
  } catch {
    // Feedback persistence failure should not disrupt UI state
  }
}
