import { SUPPORTED_LANGUAGES } from '../utils/i18n.js';

const LANGUAGE_STORAGE_KEY = 'aura_assistant_language';

/**
 * Validates and persists the user's selected conversation language.
 */
export function normalizeLanguage(language) {
  const match = SUPPORTED_LANGUAGES.find(
    (item) => item.code.toLowerCase() === String(language || '').toLowerCase()
  );
  return match ? match.code : 'English';
}

export function getInitialLanguage(propLanguage) {
  if (propLanguage) {
    return normalizeLanguage(propLanguage);
  }
  try {
    const stored = window.localStorage?.getItem(LANGUAGE_STORAGE_KEY);
    if (stored) return normalizeLanguage(stored);
  } catch {
    // Ignore storage restriction
  }
  return normalizeLanguage(import.meta.env?.VITE_DEFAULT_LANGUAGE || 'English');
}

export function persistLanguage(language) {
  const normalized = normalizeLanguage(language);
  try {
    window.localStorage?.setItem(LANGUAGE_STORAGE_KEY, normalized);
  } catch {
    // Ignore storage restriction
  }
  return normalized;
}
