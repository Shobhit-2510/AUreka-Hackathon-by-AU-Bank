export const DEFAULT_PRODUCTION_BACKEND_URL =
  'https://aura-backend.livelymoss-14e85e59.uaenorth.azurecontainerapps.io';

export const IS_WIDGET_BUILD = false;

export const DEFAULT_API_TIMEOUT_MS = 40000;

export function parseTimeoutMs(value, fallback = DEFAULT_API_TIMEOUT_MS) {
  const parsed = Number(value);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : fallback;
}

export const DEFAULT_RUNTIME_CONFIG = {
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
