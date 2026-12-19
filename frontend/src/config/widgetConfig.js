import { DEFAULT_PRODUCTION_BACKEND_URL, IS_WIDGET_BUILD } from '@aura-runtime-defaults';
import { parseEnabledServicesInput } from './bankingServices.js';
import { validateApiBaseUrl } from '../services/api.js';
import { normalizeLanguage } from '../services/languageService.js';

export const DEFAULT_PRIMARY_COLOR = '#713B8E';
export const DEFAULT_BRAND_TITLE = 'AUra Assistant';
export const DEFAULT_LAUNCHER_LABEL = 'Chat with AUra';

const VALID_CSS_COLOR_RE =
  /^(#[0-9a-fA-F]{3,8}|rgba?\(\s*\d{1,3}\s*,\s*\d{1,3}\s*,\s*\d{1,3}(?:\s*,\s*(?:0|1|0?\.\d+))?\s*\)|hsla?\(\s*\d{1,3}(?:deg)?\s*,\s*\d{1,3}%\s*,\s*\d{1,3}%(?:\s*,\s*(?:0|1|0?\.\d+))?\s*\))$/;

export function sanitizeColor(color, fallback = DEFAULT_PRIMARY_COLOR) {
  const cleaned = String(color || '').trim();
  if (!cleaned) return fallback;
  return VALID_CSS_COLOR_RE.test(cleaned) ? cleaned : fallback;
}

export function sanitizeLogoUrl(rawUrl) {
  const trimmed = String(rawUrl || '').trim();
  if (!trimmed) return undefined;
  if (trimmed.startsWith('/') && !trimmed.startsWith('//')) {
    return trimmed;
  }
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol === 'https:') return trimmed;
    if (
      parsed.protocol === 'http:' &&
      ['localhost', '127.0.0.1', '::1', '[::1]'].includes(parsed.hostname.toLowerCase())
    ) {
      return trimmed;
    }
  } catch {
    return undefined;
  }
  return undefined;
}

export function parseBooleanOption(value, fallback = false) {
  if (typeof value === 'boolean') return value;
  if (value === undefined || value === null || value === '') return fallback;
  const normalized = String(value).trim().toLowerCase();
  if (normalized === 'true' || normalized === '1' || normalized === 'yes') return true;
  if (normalized === 'false' || normalized === '0' || normalized === 'no') return false;
  return fallback;
}

export function sanitizeEndpointPath(rawPath, fallback) {
  const trimmed = String(rawPath || '').trim();
  if (!trimmed) return fallback;
  if (trimmed.startsWith('http://') || trimmed.startsWith('https://') || trimmed.startsWith('//')) {
    return fallback;
  }
  return trimmed.startsWith('/') ? trimmed : `/${trimmed}`;
}

export function validateWidgetConfig(
  rawOptions = {},
  { defaultMode = 'floating', requireApiUrl } = {}
) {
  const opts = rawOptions && typeof rawOptions === 'object' ? rawOptions : {};
  const mode = String(opts.mode || defaultMode).trim().toLowerCase() === 'floating'
    ? 'floating'
    : 'inline';

  const posRaw = String(opts.position || 'bottom-right').trim().toLowerCase();
  const position = posRaw === 'bottom-left' ? 'bottom-left' : 'bottom-right';

  const themeRaw = String(opts.theme || 'light').trim().toLowerCase();
  const theme = themeRaw === 'dark' ? 'dark' : 'light';

  const rawApiUrl = typeof opts.apiUrl === 'string' ? opts.apiUrl.trim() : opts.apiUrl;
  const hasExplicitApiUrl = rawApiUrl !== undefined && rawApiUrl !== null && rawApiUrl !== '';
  const shouldRequireApiUrl =
    requireApiUrl !== undefined
      ? Boolean(requireApiUrl)
      : opts.requireApiUrl !== undefined
        ? Boolean(opts.requireApiUrl)
        : false;
  const shouldUseProductionDefault =
    !hasExplicitApiUrl && !shouldRequireApiUrl && (mode === 'floating' || IS_WIDGET_BUILD);
  const effectiveApiCandidate = hasExplicitApiUrl
    ? opts.apiUrl
    : shouldUseProductionDefault
      ? DEFAULT_PRODUCTION_BACKEND_URL
      : opts.apiUrl;

  const apiCheck = validateApiBaseUrl(effectiveApiCandidate, { required: shouldRequireApiUrl });
  const apiUrl = apiCheck.valid ? apiCheck.normalized || undefined : undefined;
  const configError = apiCheck.valid ? '' : apiCheck.reason;

  const initialViewRaw = String(opts.initialView || 'services').trim().toLowerCase();
  const initialView = initialViewRaw === 'chat' ? 'chat' : 'services';

  const showServiceGrid =
    opts.showServiceGrid !== undefined
      ? parseBooleanOption(opts.showServiceGrid, mode === 'floating')
      : mode === 'floating';

  const parsedTimeout = Number(opts.timeoutMs);
  const timeoutMs =
    Number.isFinite(parsedTimeout) && parsedTimeout > 0 ? parsedTimeout : undefined;

  const brandTitle =
    typeof opts.brandTitle === 'string' && opts.brandTitle.trim()
      ? opts.brandTitle.trim().slice(0, 60)
      : DEFAULT_BRAND_TITLE;

  const launcherLabel =
    typeof opts.launcherLabel === 'string' && opts.launcherLabel.trim()
      ? opts.launcherLabel.trim().slice(0, 60)
      : DEFAULT_LAUNCHER_LABEL;

  const widgetId =
    typeof opts.widgetId === 'string' && opts.widgetId.trim()
      ? opts.widgetId.trim().replace(/[^a-zA-Z0-9_-]/g, '_').slice(0, 64)
      : undefined;

  return {
    apiUrl,
    apiUrlRaw: opts.apiUrl,
    configError,
    chatEndpoint: opts.chatEndpoint
      ? sanitizeEndpointPath(opts.chatEndpoint, '/api/chat')
      : undefined,
    sessionEndpoint: opts.sessionEndpoint
      ? sanitizeEndpointPath(opts.sessionEndpoint, '/api/session')
      : undefined,
    feedbackEndpoint: opts.feedbackEndpoint
      ? sanitizeEndpointPath(opts.feedbackEndpoint, '/api/feedback')
      : undefined,
    timeoutMs,
    mode,
    position,
    primaryColor: sanitizeColor(opts.primaryColor, DEFAULT_PRIMARY_COLOR),
    brandTitle,
    logoUrl: sanitizeLogoUrl(opts.logoUrl),
    theme,
    language: opts.language ? normalizeLanguage(opts.language) : 'English',
    defaultOpen: parseBooleanOption(opts.defaultOpen, false),
    launcherLabel,
    widgetId,
    placeholder:
      typeof opts.placeholder === 'string' && opts.placeholder.trim()
        ? opts.placeholder.trim().slice(0, 120)
        : undefined,
    initialView,
    showServiceGrid,
    enabledServices: parseEnabledServicesInput(opts.enabledServices) || undefined,
    servicesConfig:
      opts.servicesConfig && typeof opts.servicesConfig === 'object'
        ? opts.servicesConfig
        : undefined,
    showNavbar:
      opts.showNavbar !== undefined ? parseBooleanOption(opts.showNavbar, false) : undefined,
  };
}
