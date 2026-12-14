import { apiRequest, resolveApiConfig } from './api.js';

const SESSION_STORAGE_KEY = 'aura_assistant_session_id';

/**
 * Generates a unique client-side session ID until backend-assigned sessions are enabled.
 */
export function generateSessionId() {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return `aura_${crypto.randomUUID()}`;
  }
  return `aura_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`;
}

export function getOrCreateSessionId() {
  try {
    const existing = window.sessionStorage?.getItem(SESSION_STORAGE_KEY);
    if (existing) return existing;
    const next = generateSessionId();
    window.sessionStorage?.setItem(SESSION_STORAGE_KEY, next);
    return next;
  } catch {
    return generateSessionId();
  }
}

export function resetSessionId() {
  const next = generateSessionId();
  try {
    window.sessionStorage?.setItem(SESSION_STORAGE_KEY, next);
  } catch {
    // Ignore storage unavailability (e.g. restricted embedded contexts)
  }
  return next;
}

/**
 * Optional backend session initialization helper for when FastAPI session endpoint is active.
 */
export async function createBackendSession(language, configOverrides = {}) {
  const { sessionEndpoint } = resolveApiConfig(configOverrides);
  return apiRequest(
    sessionEndpoint,
    {
      method: 'POST',
      body: { language },
    },
    configOverrides
  );
}
