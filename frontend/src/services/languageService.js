import { SUPPORTED_LANGUAGES } from '../utils/i18n.js';

const BASE_LANGUAGE_STORAGE_KEY = 'aura_assistant_language';

function buildLanguageStorageKey(namespace) {
  const cleaned = String(namespace || '').trim().replace(/[^a-zA-Z0-9_-]/g, '_');
  return cleaned ? `aura_assistant_${cleaned}_language` : BASE_LANGUAGE_STORAGE_KEY;
}

/**
 * Validates and persists the user's selected conversation language.
 */
export function normalizeLanguage(language) {
  const raw = String(language || '').trim().toLowerCase();
  if (raw === 'en') return 'English';
  if (raw === 'hi') return 'Hindi';
  const match = SUPPORTED_LANGUAGES.find((item) => item.code.toLowerCase() === raw);
  return match ? match.code : 'English';
}

export function getInitialLanguage(propLanguage, namespace) {
  if (propLanguage) {
    return normalizeLanguage(propLanguage);
  }
  const key = buildLanguageStorageKey(namespace);
  try {
    const stored = window.localStorage?.getItem(key);
    if (stored) return normalizeLanguage(stored);
  } catch {
    // Ignore storage restriction
  }
  return normalizeLanguage(import.meta.env?.VITE_DEFAULT_LANGUAGE || 'English');
}

export function persistLanguage(language, namespace) {
  const normalized = normalizeLanguage(language);
  const key = buildLanguageStorageKey(namespace);
  try {
    window.localStorage?.setItem(key, normalized);
  } catch {
    // Ignore storage restriction
  }
  return normalized;
}
