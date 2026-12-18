/**
 * Central HTTP & Endpoint Configuration for AUra FastAPI Backend.
 * Supports environment variables as well as runtime overrides (e.g. Web Component attributes).
 */

export const DEFAULT_API_TIMEOUT_MS = 40000;

export function parseTimeoutMs(value, fallback = DEFAULT_API_TIMEOUT_MS) {
  const parsed = Number(value);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : fallback;
}

const DEFAULT_CONFIG = {
  baseUrl: import.meta.env?.VITE_API_BASE_URL || 'http://localhost:8000',
  chatEndpoint: import.meta.env?.VITE_CHAT_ENDPOINT || '/api/chat',
  sessionEndpoint: import.meta.env?.VITE_SESSION_ENDPOINT || '/api/session',
  feedbackEndpoint: import.meta.env?.VITE_FEEDBACK_ENDPOINT || '/api/feedback',
  timeoutMs: parseTimeoutMs(
    import.meta.env?.VITE_API_TIMEOUT_MS,
    DEFAULT_API_TIMEOUT_MS
  ),
  voiceProtocol: import.meta.env?.VITE_VOICE_PROTOCOL || 'websocket',
  voiceWsUrl: import.meta.env?.VITE_VOICE_WS_URL || 'ws://localhost:8000/ws/voice',
  voiceWebRtcUrl:
    import.meta.env?.VITE_VOICE_WEBRTC_URL || 'http://localhost:8000/api/voice/offer',
};

export class ApiRequestError extends Error {
  constructor(
    message,
    { status = null, technicalMessage = '', code = 'API_ERROR', isAborted = false } = {}
  ) {
    super(message);
    this.name = 'ApiRequestError';
    this.status = status;
    this.technicalMessage = technicalMessage;
    this.code = code;
    this.isAborted = isAborted;
  }
}

function deriveWebSocketUrl(httpBaseUrl, path = '/ws/voice') {
  try {
    const parsed = new URL(httpBaseUrl);
    const wsProtocol = parsed.protocol === 'https:' ? 'wss:' : 'ws:';
    return `${wsProtocol}//${parsed.host}${path}`;
  } catch {
    return DEFAULT_CONFIG.voiceWsUrl;
  }
}

function cleanOverrides(overrides = {}) {
  const cleaned = {};
  Object.entries(overrides || {}).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== '') {
      cleaned[key] = value;
    }
  });
  return cleaned;
}

export function resolveApiConfig(overrides = {}) {
  const safeOverrides = cleanOverrides(overrides);
  const baseUrl = (safeOverrides.apiUrl || DEFAULT_CONFIG.baseUrl || '').replace(/\/+$/, '');

  const derivedVoiceWsUrl =
    safeOverrides.voiceWsUrl ||
    (safeOverrides.apiUrl ? deriveWebSocketUrl(baseUrl, '/ws/voice') : DEFAULT_CONFIG.voiceWsUrl);

  const derivedVoiceWebRtcUrl =
    safeOverrides.voiceWebRtcUrl ||
    (safeOverrides.apiUrl
      ? `${baseUrl}/api/voice/offer`
      : DEFAULT_CONFIG.voiceWebRtcUrl);

  return {
    ...DEFAULT_CONFIG,
    ...safeOverrides,
    timeoutMs: parseTimeoutMs(safeOverrides.timeoutMs, DEFAULT_CONFIG.timeoutMs),
    baseUrl,
    voiceWsUrl: derivedVoiceWsUrl,
    voiceWebRtcUrl: derivedVoiceWebRtcUrl,
  };
}

export function buildApiUrl(baseUrl, path) {
  const normalizedBase = (baseUrl || DEFAULT_CONFIG.baseUrl).replace(/\/+$/, '');
  const normalizedPath = path.startsWith('/') ? path : `/${path}`;
  return `${normalizedBase}${normalizedPath}`;
}

function classifyHttpError(status) {
  if (status === 429) {
    return {
      code: 'RATE_LIMIT',
      message: 'Too many requests right now. Please wait a moment and try again.',
    };
  }
  if (status >= 500) {
    return {
      code: 'SERVER_ERROR',
      message: "We're experiencing a temporary service issue. Please try again shortly.",
    };
  }
  return {
    code: 'HTTP_ERROR',
    message: "We couldn't complete your request right now. Please try again.",
  };
}

/**
 * Performs a JSON HTTP request with timeout handling, AbortSignal composition,
 * and clean separation between timeouts, HTTP errors, network failures, and cancellations.
 */
export async function apiRequest(path, options = {}, configOverrides = {}) {
  const config = resolveApiConfig(configOverrides);
  const url = buildApiUrl(config.baseUrl, path);
  const timeoutMs = parseTimeoutMs(options.timeoutMs, config.timeoutMs);
  const externalSignal = options.signal;

  if (externalSignal?.aborted) {
    throw new ApiRequestError('Request cancelled.', {
      technicalMessage: 'Request cancelled by caller',
      code: 'ABORTED',
      isAborted: true,
    });
  }

  const controller = new AbortController();
  let didTimeout = false;
  let abortedByExternal = false;
  let onExternalAbort = null;

  if (externalSignal && typeof externalSignal.addEventListener === 'function') {
    onExternalAbort = () => {
      abortedByExternal = true;
      controller.abort();
    };
    externalSignal.addEventListener('abort', onExternalAbort, { once: true });
  }

  const timerId = setTimeout(() => {
    didTimeout = true;
    controller.abort();
  }, timeoutMs);

  try {
    const response = await fetch(url, {
      method: options.method || 'GET',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json',
        ...(options.headers || {}),
      },
      body: options.body ? JSON.stringify(options.body) : undefined,
      signal: controller.signal,
    });

    if (!response.ok) {
      const errorText = await response.text().catch(() => '');
      const technicalMessage = `HTTP ${response.status} ${response.statusText || ''}${
        errorText ? ` - ${errorText}` : ''
      }`.trim();
      console.error(`API Request Failed: ${technicalMessage}`);
      const { code, message } = classifyHttpError(response.status);
      throw new ApiRequestError(message, {
        status: response.status,
        technicalMessage,
        code,
      });
    }

    if (response.status === 204) {
      return '';
    }

    const contentType = response.headers?.get?.('content-type') || '';
    if (
      contentType.includes('application/json') ||
      (!contentType && typeof response.json === 'function')
    ) {
      try {
        return await response.json();
      } catch (parseError) {
        if (abortedByExternal || didTimeout) {
          throw parseError;
        }
        const technicalMessage = `Malformed JSON response: ${
          parseError?.message || 'Parse error'
        }`;
        console.error(`API Request Failed: ${technicalMessage}`);
        throw new ApiRequestError(
          'We received an incomplete response. Please try again.',
          {
            status: response.status,
            technicalMessage,
            code: 'MALFORMED_RESPONSE',
          }
        );
      }
    }

    return await response.text();
  } catch (error) {
    if (error instanceof ApiRequestError) {
      throw error;
    }

    if (
      abortedByExternal ||
      (!didTimeout && error?.name === 'AbortError' && externalSignal?.aborted)
    ) {
      throw new ApiRequestError('Request cancelled.', {
        technicalMessage: 'Request cancelled by caller',
        code: 'ABORTED',
        isAborted: true,
      });
    }

    const isTimeout =
      didTimeout || error?.name === 'AbortError' || error?.name === 'TimeoutError';
    const technicalMessage = isTimeout
      ? `Request timed out after ${timeoutMs}ms`
      : error?.message || 'Failed to fetch';

    console.error(`API Request Failed: ${technicalMessage}`);
    throw new ApiRequestError(
      isTimeout
        ? 'The response is taking longer than expected. Please try again.'
        : 'Unable to connect. Please check your internet connection.',
      {
        technicalMessage,
        code: isTimeout ? 'TIMEOUT' : 'NETWORK_ERROR',
      }
    );
  } finally {
    clearTimeout(timerId);
    if (externalSignal && onExternalAbort) {
      externalSignal.removeEventListener('abort', onExternalAbort);
    }
  }
}
