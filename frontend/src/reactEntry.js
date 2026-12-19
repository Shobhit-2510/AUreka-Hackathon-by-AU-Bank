import './styles/global.css';
import './styles/layout.css';
import './styles/chatbot.css';
import './styles/bankingServices.css';
import './styles/widget.css';

export { default as AuraChatWidget } from './components/AuraEmbedShell.jsx';
export { default as AuraAssistantApp } from './App.jsx';
export { default } from './App.jsx';
export { default as WidgetLauncher } from './components/WidgetLauncher.jsx';
export { default as BankingServicesDashboard } from './components/BankingServicesDashboard.jsx';
export { default as GuidedJourney } from './components/GuidedJourney.jsx';
export {
  DEFAULT_BANKING_SERVICES,
  VALID_SERVICE_IDS,
  resolveBankingServices,
} from './config/bankingServices.js';
export { validateWidgetConfig } from './config/widgetConfig.js';
export { useChat } from './hooks/useChat.js';
export {
  DEFAULT_PRODUCTION_BACKEND_URL,
} from './services/api.js';
export { sendChatMessage, normalizeChatResponse } from './services/chatService.js';
export { useVoice } from './hooks/useVoice.js';
export { AuraVoiceClient } from './services/voiceService.js';
export {
  AuraAssistantElement,
  registerAuraAssistant,
} from './webcomponent/AuraAssistantElement.js';
