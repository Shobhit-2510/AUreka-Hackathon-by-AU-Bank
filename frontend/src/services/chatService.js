import { ApiRequestError, apiRequest, resolveApiConfig } from './api.js';

/**
 * Normalizes backend chat responses so backend schema changes require editing only this mapper.
 * Proposed contract:
 *   { answer: string, sources: [{ title, url }], suggested_questions: string[], status: string }
 */
export function normalizeChatResponse(raw) {
  if (raw === null || raw === undefined) {
    throw new ApiRequestError('Received an empty response from the assistant.', {
      technicalMessage: 'Empty chat response payload',
      code: 'EMPTY_RESPONSE',
    });
  }

  if (typeof raw === 'string') {
    const trimmed = raw.trim();
    if (!trimmed) {
      throw new ApiRequestError('Received an empty response from the assistant.', {
        technicalMessage: 'Blank text chat response payload',
        code: 'EMPTY_RESPONSE',
      });
    }
    if (/^\s*<!doctype|^\s*<html/i.test(trimmed)) {
      throw new ApiRequestError('Received a malformed response from the assistant.', {
        technicalMessage: 'Unexpected HTML payload returned for chat JSON request',
        code: 'MALFORMED_RESPONSE',
      });
    }
    return {
      answer: trimmed,
      sources: [],
      suggestedQuestions: [],
      status: 'success',
      sessionId: null,
    };
  }

  if (typeof raw !== 'object' || Array.isArray(raw)) {
    throw new ApiRequestError('Received a malformed response from the assistant.', {
      technicalMessage: 'Chat response payload must be a JSON object',
      code: 'MALFORMED_RESPONSE',
    });
  }

  const rawAnswer =
    raw.answer ?? raw.response ?? raw.reply ?? raw.message ?? raw.content;
  const answer =
    typeof rawAnswer === 'string' || typeof rawAnswer === 'number'
      ? String(rawAnswer).trim()
      : '';

  if (!answer) {
    throw new ApiRequestError('Received an empty response from the assistant.', {
      technicalMessage: 'Missing or blank answer field in chat response',
      code: 'EMPTY_RESPONSE',
    });
  }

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
    answer,
    sources,
    suggestedQuestions,
    status: raw.status || 'success',
    sessionId: raw.session_id || raw.sessionId || null,
  };
}

/**
 * Sends a text message to the FastAPI text chat endpoint.
 * Never falls back silently to mock answers when backend is unreachable,
 * never retries automatically (avoiding duplicate turns), and never forwards
 * unsupported client file attachment metadata.
 */
export async function sendChatMessage(
  { message, sessionId, language, signal },
  configOverrides = {}
) {
  const { signal: overrideSignal, ...restOverrides } = configOverrides || {};
  const { chatEndpoint } = resolveApiConfig(restOverrides);

  const payload = {
    message,
    session_id: sessionId,
    language,
  };

  const data = await apiRequest(
    chatEndpoint,
    {
      method: 'POST',
      body: payload,
      signal: signal || overrideSignal,
    },
    restOverrides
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
