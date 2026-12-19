export type AuraLanguage = 'English' | 'Hindi' | 'Hinglish';
export type AuraMode = 'floating' | 'inline';
export type AuraPosition = 'bottom-right' | 'bottom-left';
export type AuraTheme = 'light' | 'dark';
export type AuraInitialView = 'services' | 'chat';

export interface BankingServiceOverride {
  id: string;
  title?: string;
  description?: string;
  enabled?: boolean;
  displayOrder?: number;
  suggestedQuestions?: string[];
  localizedLabels?: Partial<Record<AuraLanguage, string>>;
  localizedDescriptions?: Partial<Record<AuraLanguage, string>>;
  localizedQuestions?: Partial<Record<AuraLanguage, string[]>>;
}

export interface BankingServiceDefinition {
  id: string;
  title: string;
  icon: string;
  description: string;
  enabled: boolean;
  displayOrder: number;
  localizedLabels: Record<AuraLanguage, string>;
  localizedDescriptions: Record<AuraLanguage, string>;
  localizedQuestions: Record<AuraLanguage, string[]>;
}

export interface AuraWidgetOptions {
  apiUrl?: string;
  chatEndpoint?: string;
  sessionEndpoint?: string;
  feedbackEndpoint?: string;
  timeoutMs?: number;
  mode?: AuraMode;
  position?: AuraPosition;
  primaryColor?: string;
  brandTitle?: string;
  logoUrl?: string;
  theme?: AuraTheme;
  language?: AuraLanguage;
  defaultOpen?: boolean;
  launcherLabel?: string;
  widgetId?: string;
  placeholder?: string;
  initialView?: AuraInitialView;
  showServiceGrid?: boolean;
  enabledServices?: string[] | string;
  servicesConfig?: BankingServiceOverride[] | Record<string, Partial<BankingServiceOverride>>;
  showNavbar?: boolean;
  requireApiUrl?: boolean;
  container?: HTMLElement | null;
  target?: HTMLElement | null;
}

export interface AuraWidgetController {
  id: string;
  element: AuraAssistantElement;
  open(): void;
  close(restoreFocus?: boolean): void;
  toggle(): void;
  resetChat(): void;
  setLanguage(language: AuraLanguage): void;
  updateConfig(options: Partial<AuraWidgetOptions>): void;
  destroy(): void;
}

export declare const DEFAULT_PRODUCTION_BACKEND_URL: string;
export declare const DEFAULT_BANKING_SERVICES: BankingServiceDefinition[];
export declare const VALID_SERVICE_IDS: string[];

export declare class AuraAssistantElement extends HTMLElement {
  apiUrl?: string;
  chatEndpoint?: string;
  sessionEndpoint?: string;
  feedbackEndpoint?: string;
  timeoutMs?: number | string;
  mode?: AuraMode;
  position?: AuraPosition;
  primaryColor?: string;
  brandTitle?: string;
  logoUrl?: string;
  theme?: AuraTheme;
  language?: AuraLanguage;
  defaultOpen?: boolean | string;
  launcherLabel?: string;
  widgetId?: string;
  placeholder?: string;
  initialView?: AuraInitialView;
  showServiceGrid?: boolean | string;
  enabledServices?: string[] | string;
  servicesConfig?: AuraWidgetOptions['servicesConfig'];
  showNavbar?: boolean | string;
  voiceUrl?: string;
  voiceProtocol?: 'websocket' | 'webrtc';
  configure(options: Partial<AuraWidgetOptions>): void;
  open(): void;
  close(restoreFocus?: boolean): void;
  toggle(): void;
  resetChat(): void;
}

export declare function initAuraWidget(options?: AuraWidgetOptions): AuraWidgetController | null;
export declare function getAuraWidget(widgetId?: string): AuraWidgetController | null;
export declare function destroyAllAuraWidgets(): void;
export declare function registerAuraAssistant(tagName?: string): typeof AuraAssistantElement;
export declare function validateWidgetConfig(
  options?: AuraWidgetOptions,
  defaults?: { defaultMode?: AuraMode; requireApiUrl?: boolean }
): Record<string, unknown>;
export declare function resolveBankingServices(options?: {
  enabledServices?: string[] | string;
  servicesConfig?: AuraWidgetOptions['servicesConfig'];
  language?: AuraLanguage;
}): Array<BankingServiceDefinition & {
  isEnabled: boolean;
  displayTitle: string;
  displayDescription: string;
  displayQuestions: string[];
}>;

export declare const App: unknown;
export declare const AuraEmbedShell: unknown;
export declare const BankingServicesDashboard: unknown;
export declare const GuidedJourney: unknown;

export default AuraAssistantElement;
