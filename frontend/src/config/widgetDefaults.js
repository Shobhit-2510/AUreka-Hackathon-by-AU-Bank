export const DEFAULT_PRODUCTION_BACKEND_URL =
  'https://aura-backend.livelymoss-14e85e59.uaenorth.azurecontainerapps.io';

export const IS_WIDGET_BUILD = true;

export const DEFAULT_API_TIMEOUT_MS = 40000;

export function parseTimeoutMs(value, fallback = DEFAULT_API_TIMEOUT_MS) {
  const parsed = Number(value);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : fallback;
}

export const DEFAULT_RUNTIME_CONFIG = {
  baseUrl: DEFAULT_PRODUCTION_BACKEND_URL,
  chatEndpoint: '/api/chat',
  sessionEndpoint: '/api/session',
  feedbackEndpoint: '/api/feedback',
  timeoutMs: DEFAULT_API_TIMEOUT_MS,
  voiceProtocol: 'websocket',
  voiceWsUrl:
    'wss://aura-backend.livelymoss-14e85e59.uaenorth.azurecontainerapps.io/ws/voice',
  voiceWebRtcUrl:
    'https://aura-backend.livelymoss-14e85e59.uaenorth.azurecontainerapps.io/api/voice/offer',
};
