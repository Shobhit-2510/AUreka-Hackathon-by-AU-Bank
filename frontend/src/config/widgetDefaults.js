export const IS_WIDGET_BUILD = true;

export const DEFAULT_API_TIMEOUT_MS = 40000;

export function parseTimeoutMs(value, fallback = DEFAULT_API_TIMEOUT_MS) {
  const parsed = Number(value);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : fallback;
}

export const DEFAULT_RUNTIME_CONFIG = {
  baseUrl: '',
  chatEndpoint: '/api/chat',
  sessionEndpoint: '/api/session',
  feedbackEndpoint: '/api/feedback',
  timeoutMs: DEFAULT_API_TIMEOUT_MS,
  voiceProtocol: 'websocket',
  voiceWsUrl: '',
  voiceWebRtcUrl: '',
};
