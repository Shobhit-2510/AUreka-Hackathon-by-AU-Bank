import {
  DEFAULT_API_TIMEOUT_MS,
  DEFAULT_PRODUCTION_BACKEND_URL,
  DEFAULT_RUNTIME_CONFIG,
  IS_WIDGET_BUILD,
  parseTimeoutMs,
} from '@aura-runtime-defaults';

/**
 * Central HTTP & Endpoint Configuration for AUra FastAPI Backend.
 * Supports environment variables as well as runtime overrides (e.g. Web Component attributes).
 */

export { DEFAULT_API_TIMEOUT_MS, DEFAULT_PRODUCTION_BACKEND_URL, parseTimeoutMs };

const DEFAULT_CONFIG = DEFAULT_RUNTIME_CONFIG;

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

function isLocalHostname(hostname) {
  const host = String(hostname || '').toLowerCase();
  return host === 'localhost' || host === '127.0.0.1' || host === '[::1]' || host === '::1';
}

export function validateApiBaseUrl(rawUrl, { required = false } = {}) {
  const trimmed = String(rawUrl || '').trim().replace(/\/+$/, '');
  if (!trimmed) {
    if (required) {
      return {
        valid: false,
        reason:
          'Backend API URL (apiUrl) is required. Pass an HTTPS backend URL (or http://localhost:<port> for local development).',
      };
    }
    return { valid: true, normalized: '' };
  }
  if (trimmed.startsWith('/')) {
    if (trimmed.startsWith('//')) {
      return { valid: false, reason: 'Protocol-relative API URLs are not permitted.' };
    }
    return { valid: true, normalized: trimmed };
  }
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol === 'https:') {
      return { valid: true, normalized: trimmed };
    }
    if (parsed.protocol === 'http:' && isLocalHostname(parsed.hostname)) {
      return { valid: true, normalized: trimmed };
    }
    return {
      valid: false,
      reason: 'HTTPS is required for non-local backend API URLs.',
    };
  } catch {
    return { valid: false, reason: 'Invalid backend API URL format.' };
  }
}

export function resolveApiConfig(overrides = {}) {
  const safeOverrides = cleanOverrides(overrides);
  const requireApiUrl = Boolean(safeOverrides.requireApiUrl);
  const defaultBaseUrl =
    IS_WIDGET_BUILD || safeOverrides.useWidgetDefault
      ? DEFAULT_PRODUCTION_BACKEND_URL
      : DEFAULT_CONFIG.baseUrl;
  const fallbackBaseUrl = requireApiUrl ? '' : defaultBaseUrl;
  const candidateBaseUrl = String(
    safeOverrides.apiUrl ?? safeOverrides.baseUrl ?? fallbackBaseUrl ?? ''
  )
    .trim()
    .replace(/\/+$/, '');

  const urlCheck = validateApiBaseUrl(candidateBaseUrl, { required: requireApiUrl });
  const baseUrl = urlCheck.valid ? urlCheck.normalized : '';
  const baseUrlErrorCode = urlCheck.valid
    ? ''
    : !candidateBaseUrl
      ? 'MISSING_URL'
      : 'INSECURE_URL';

  const derivedVoiceWsUrl =
    safeOverrides.voiceWsUrl ||
    (baseUrl ? deriveWebSocketUrl(baseUrl, '/ws/voice') : DEFAULT_CONFIG.voiceWsUrl);

  const derivedVoiceWebRtcUrl =
    safeOverrides.voiceWebRtcUrl ||
    (baseUrl ? `${baseUrl}/api/voice/offer` : DEFAULT_CONFIG.voiceWebRtcUrl);

  return {
    ...DEFAULT_CONFIG,
    ...safeOverrides,
    timeoutMs: parseTimeoutMs(safeOverrides.timeoutMs, DEFAULT_CONFIG.timeoutMs),
    baseUrl,
    baseUrlError: urlCheck.valid ? '' : urlCheck.reason,
    baseUrlErrorCode,
    voiceWsUrl: derivedVoiceWsUrl,
    voiceWebRtcUrl: derivedVoiceWebRtcUrl,
  };
}

export function buildApiUrl(baseUrl, path) {
  const normalizedBase = (baseUrl || DEFAULT_CONFIG.baseUrl || '').replace(/\/+$/, '');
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
  if (config.baseUrlError) {
    const isMissingUrl = config.baseUrlErrorCode === 'MISSING_URL';
    throw new ApiRequestError(
      isMissingUrl
        ? config.baseUrlError
        : 'Backend connection configuration is invalid. A secure HTTPS URL is required.',
      {
        technicalMessage: config.baseUrlError,
        code: isMissingUrl ? 'MISSING_URL' : 'INSECURE_URL',
      }
    );
  }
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
