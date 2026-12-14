import App from '../src/App.jsx';
import {
  AuraAssistantElement,
  registerAuraAssistant,
} from '../src/webcomponent/AuraAssistantElement.js';

// Automatically register <aura-assistant> when imported via npm or <script src="aura-widget.js">
registerAuraAssistant('aura-assistant');

export { App, AuraAssistantElement, registerAuraAssistant };
export default AuraAssistantElement;
