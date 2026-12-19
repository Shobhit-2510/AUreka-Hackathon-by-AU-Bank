import type { ComponentType } from 'react';
import type {
  AuraLanguage,
  AuraWidgetOptions,
  BankingServiceDefinition,
  AuraAssistantElement,
  registerAuraAssistant,
  validateWidgetConfig,
  resolveBankingServices,
  DEFAULT_PRODUCTION_BACKEND_URL,
  DEFAULT_BANKING_SERVICES,
  VALID_SERVICE_IDS,
} from './index.d.ts';
import type { VoiceClientOptions, AuraVoiceClient as VoiceClientClass } from './voice.d.ts';

export type { VoiceClientOptions } from './voice.d.ts';

export type {
  AuraLanguage,
  AuraMode,
  AuraPosition,
  AuraTheme,
  AuraInitialView,
  BankingServiceOverride,
  BankingServiceDefinition,
  AuraWidgetOptions,
} from './index.d.ts';

export interface AuraChatWidgetProps extends Omit<AuraWidgetOptions, 'container' | 'target'> {
  onLanguageChange?: (language: AuraLanguage) => void;
  onOpenChange?: (isOpen: boolean) => void;
  onSessionChange?: (sessionId: string) => void;
  onReset?: () => void;
}

export declare const AuraChatWidget: ComponentType<AuraChatWidgetProps>;
export declare const AuraAssistantApp: ComponentType<AuraChatWidgetProps & { embedded?: boolean; isWidget?: boolean }>;
export declare const WidgetLauncher: ComponentType<{
  isOpen: boolean;
  onToggle: () => void;
  launcherLabel?: string;
  position?: 'bottom-right' | 'bottom-left';
  primaryColor?: string;
}>;
export declare const BankingServicesDashboard: ComponentType<Record<string, unknown>>;
export declare const GuidedJourney: ComponentType<Record<string, unknown>>;

export declare function useChat(options?: {
  apiUrl?: string;
  chatEndpoint?: string;
  sessionEndpoint?: string;
  feedbackEndpoint?: string;
  timeoutMs?: number;
  requireApiUrl?: boolean;
  useWidgetDefault?: boolean;
  initialLanguage?: AuraLanguage;
  storageNamespace?: string;
}): {
  language: AuraLanguage;
  setLanguage: (language: AuraLanguage) => void;
  sessionId: string;
  messages: unknown[];
  inputText: string;
  setInputText: (text: string) => void;
  recentQuestions: string[];
  isLoading: boolean;
  sendMessage: (rawText: string) => Promise<boolean>;
  retryMessage: (errorMessageId: string, questionText: string) => Promise<void>;
  startNewChat: () => void;
  setFeedback: (messageId: string, rating: 'like' | 'dislike') => void;
};

export declare function sendChatMessage(
  params: { message: string; sessionId?: string; language?: AuraLanguage; signal?: AbortSignal },
  configOverrides?: Partial<AuraWidgetOptions>
): Promise<{
  answer: string;
  sources: Array<{ title: string; url: string }>;
  suggestedQuestions: string[];
  status: string;
  sessionId: string | null;
}>;

export declare function normalizeChatResponse(raw: unknown): {
  answer: string;
  sources: Array<{ title: string; url: string }>;
  suggestedQuestions: string[];
  status: string;
  sessionId: string | null;
};

export declare const AuraVoiceClient: typeof VoiceClientClass;
export declare function useVoice(options?: VoiceClientOptions): Record<string, unknown>;

export {
  DEFAULT_PRODUCTION_BACKEND_URL,
  DEFAULT_BANKING_SERVICES,
  VALID_SERVICE_IDS,
  resolveBankingServices,
  validateWidgetConfig,
  AuraAssistantElement,
  registerAuraAssistant,
};

export default AuraAssistantApp;
