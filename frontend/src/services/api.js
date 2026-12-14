/**
 * Central HTTP & Endpoint Configuration for AUra FastAPI Backend.
 * Supports environment variables as well as runtime overrides (e.g. Web Component attributes).
 */

const DEFAULT_CONFIG = {
  baseUrl: import.meta.env?.VITE_API_BASE_URL || 'http://localhost:8000',
  chatEndpoint: import.meta.env?.VITE_CHAT_ENDPOINT || '/api/chat',
  sessionEndpoint: import.meta.env?.VITE_SESSION_ENDPOINT || '/api/session',
  feedbackEndpoint: import.meta.env?.VITE_FEEDBACK_ENDPOINT || '/api/feedback',
  timeoutMs: Number(import.meta.env?.VITE_API_TIMEOUT_MS) || 20000,
  voiceProtocol: import.meta.env?.VITE_VOICE_PROTOCOL || 'websocket',
  voiceWsUrl: import.meta.env?.VITE_VOICE_WS_URL || 'ws://localhost:8000/ws/voice',
  voiceWebRtcUrl:
    import.meta.env?.VITE_VOICE_WEBRTC_URL || 'http://localhost:8000/api/voice/offer',
};

export class ApiRequestError extends Error {
  constructor(message, { status = null, technicalMessage = '', code = 'API_ERROR' } = {}) {
    super(message);
    this.name = 'ApiRequestError';
    this.status = status;
    this.technicalMessage = technicalMessage;
    this.code = code;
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

/**
 * Performs a JSON HTTP request with timeout handling and standardized error logging.
 */
export async function apiRequest(path, options = {}, configOverrides = {}) {
  const config = resolveApiConfig(configOverrides);
  const url = buildApiUrl(config.baseUrl, path);
  const timeoutMs = options.timeoutMs ?? config.timeoutMs;

  const controller = new AbortController();
  const timerId = setTimeout(() => controller.abort(), timeoutMs);

  try {
    const response = await fetch(url, {
      method: options.method || 'GET',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json',
        ...(options.headers || {}),
      },
      body: options.body ? JSON.stringify(options.body) : undefined,
      signal: options.signal || controller.signal,
    });

    if (!response.ok) {
      const errorText = await response.text().catch(() => '');
      const technicalMessage = `HTTP ${response.status} ${response.statusText}${
        errorText ? ` - ${errorText}` : ''
      }`;
      console.error(`API Request Failed: ${technicalMessage}`);
      throw new ApiRequestError('Backend returned an error response.', {
        status: response.status,
        technicalMessage,
        code: 'HTTP_ERROR',
      });
    }

    const contentType = response.headers.get('content-type') || '';
    if (contentType.includes('application/json')) {
      return await response.json();
    }
    return await response.text();
  } catch (error) {
    if (error instanceof ApiRequestError) {
      throw error;
    }

    const isTimeout = error?.name === 'AbortError';
    const technicalMessage = isTimeout
      ? `Request timed out after ${timeoutMs}ms`
      : error?.message || 'Failed to fetch';

    console.error(`API Request Failed: ${technicalMessage}`);
    throw new ApiRequestError(technicalMessage, {
      technicalMessage,
      code: isTimeout ? 'TIMEOUT' : 'NETWORK_ERROR',
    });
  } finally {
    clearTimeout(timerId);
  }
}
