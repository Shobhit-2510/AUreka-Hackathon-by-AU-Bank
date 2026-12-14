import './styles/global.css';
import './styles/layout.css';
import './styles/chatbot.css';
import './styles/voice.css';

export { default as AuraAssistantApp } from './App.jsx';
export { default } from './App.jsx';
export { useChat } from './hooks/useChat.js';
export { useVoice } from './hooks/useVoice.js';
export { sendChatMessage, normalizeChatResponse } from './services/chatService.js';
export { AuraVoiceClient } from './services/voiceService.js';
export {
  AuraAssistantElement,
  registerAuraAssistant,
} from './webcomponent/AuraAssistantElement.js';
