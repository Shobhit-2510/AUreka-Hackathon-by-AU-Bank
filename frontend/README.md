# AUra – Intelligent Banking Discovery Assistant

AUra (`AU Bank AI Assistant`) is a full-page React + Vite banking assistant frontend featuring Text Chat, a real-time two-way Live Voice Call interface, multilingual support (`English`, `Hindi`, `Hinglish`), official source citations, Shadow DOM Web Component isolation (`<aura-assistant>`), and npm/script distribution.

---

## Features

- **Full-Page AU Bank Interface**: Branded AU Bank top navigation bar, purple gradient AUra Assistant header, collapsible Recent & Suggested Questions sidebar, rich chat area, and fixed message composer.
- **Text Chat & Source Citations**:
  - Supports paragraphs, nested bullets, bold text, and banking tables.
  - Displays official `SourceCitations` with clickable verified `http`/`https` links.
  - Interactive feedback actions (Like, Dislike, Copy, Share) and contextual follow-up question pills.
  - Strict API failure behavior: attempts `POST /api/chat` on the configured FastAPI backend; when unreachable, preserves the user's question and displays a Retry error card instead of fabricating fake banking answers.
- **Real-Time Live Voice Call (`VoiceCall` + `AuraVoiceClient`)**:
  - Microphone capture via `navigator.mediaDevices.getUserMedia`.
  - Real-time audio level waveform (`AnalyserNode`) and WebSocket / WebRTC audio streaming abstraction.
  - Mute/Unmute, Pause/Resume, live transcript panel, audio interruption support, and full media track & socket cleanup on call end.
  - Reports clear unavailability when the real-time voice backend is offline (never simulates fake AI voice responses).
- **Multilingual UI (`English`, `Hindi`, `Hinglish`)**:
  - Localizes interface labels and sends the selected language in backend API and voice payloads.
- **Shadow DOM Web Component (`<aura-assistant>`)**:
  - Mounts inside an isolated Shadow DOM root so host website CSS cannot conflict with AUra styles and vice versa.

---

## Quick Start (Standalone App)

```bash
npm install
cp .env.example .env
npm run dev
```

Open `http://localhost:5173` in your browser.
To verify Shadow DOM CSS isolation against conflicting host styles, open `http://localhost:5173/widget-demo.html`.

---

## Environment Configuration

Edit `.env` (copied from `.env.example`):

```env
VITE_API_BASE_URL=http://localhost:8000
VITE_CHAT_ENDPOINT=/api/chat
VITE_SESSION_ENDPOINT=/api/session
VITE_FEEDBACK_ENDPOINT=/api/feedback
VITE_API_TIMEOUT_MS=20000

VITE_VOICE_PROTOCOL=websocket
VITE_VOICE_WS_URL=ws://localhost:8000/ws/voice
VITE_VOICE_WEBRTC_URL=http://localhost:8000/api/voice/offer
VITE_DEFAULT_LANGUAGE=English
```

---

## Backend Integration Contracts

All backend URLs, timeouts, and payload mappers live in `src/services/api.js`, `src/services/chatService.js`, `src/services/sessionService.js`, and `src/services/voiceService.js`.

### 1. Text Chat (`POST /api/chat`)

Request:
```json
{
  "message": "What is the minimum balance for a savings account?",
  "session_id": "aura_...",
  "language": "English"
}
```

Expected Response:
```json
{
  "answer": "The minimum balance depends on the savings account variant.",
  "sources": [
    {
      "title": "AU Bank Savings Account",
      "url": "https://www.au.bank.in/"
    }
  ],
  "suggested_questions": [
    "What are the savings account types?",
    "What are the service charges?"
  ],
  "status": "success"
}
```

If your FastAPI backend uses different field names, update `normalizeChatResponse()` in `src/services/chatService.js`.

### 2. Real-Time Voice (`ws://localhost:8000/ws/voice` or WebRTC `/api/voice/offer`)

- **WebSocket mode (`VITE_VOICE_PROTOCOL=websocket`)**:
  - Client sends JSON control events (`session.start`, `language.update`, `interrupt`) and binary 16-bit PCM audio frames.
  - Backend may return binary audio frames (`ArrayBuffer`) or JSON messages (`{ "type": "transcript", "speaker": "assistant", "text": "..." }`, `{ "type": "state", "state": "speaking" }`, `{ "type": "audio", "audio_base64": "..." }`).
- **WebRTC mode (`VITE_VOICE_PROTOCOL=webrtc`)**:
  - Client creates an `RTCPeerConnection` SDP offer and `POST`s `{ sdp, type, session_id, language }` to `VITE_VOICE_WEBRTC_URL`.

---

## Web Component & npm Package Usage

### Build Distributables

```bash
npm run build:all
```

Outputs:
- `dist/` — Standalone web app
- `dist/lib/aura-widget.js` — Self-contained UMD bundle for `<script>` tags
- `dist/lib/aura-widget.es.js` — ES module bundle for npm/bundler consumers
- `dist/react/aura-react.js` & `dist/react/aura-react.css` — React library entry

### Option 1: npm Package (`<aura-assistant>` Web Component)

```bash
npm install aura-chatbot
```

```js
import 'aura-chatbot';
```

```html
<aura-assistant
  api-url="https://api.example.com"
  voice-url="wss://api.example.com/ws/voice"
  language="English"
  theme="light"
></aura-assistant>
```

### Option 2: Plain HTML Script Tag

```html
<aura-assistant api-url="http://localhost:8000" language="Hinglish"></aura-assistant>
<script src="./dist/lib/aura-widget.js"></script>
```

### Option 3: Direct React Import

```jsx
import AuraAssistantApp from 'aura-chatbot/react';
import 'aura-chatbot/style.css';

export function BankingPage() {
  return (
    <AuraAssistantApp
      apiUrl="http://localhost:8000"
      language="English"
      theme="light"
    />
  );
}
```

### Supported Attributes / Properties on `<aura-assistant>`

| Attribute | JS Property | Default | Description |
| --- | --- | --- | --- |
| `api-url` | `apiUrl` | `http://localhost:8000` | FastAPI backend base URL |
| `voice-url` | `voiceUrl` | `ws://localhost:8000/ws/voice` | Voice WebSocket URL |
| `voice-protocol` | `voiceProtocol` | `websocket` | `websocket` or `webrtc` |
| `language` | `language` | `English` | `English`, `Hindi`, or `Hinglish` |
| `theme` | `theme` | `light` | `light` or `dark` |
| `brand-title` | `brandTitle` | `AUra Assistant` | Custom header title |

---

## Testing

```bash
npm test
```

Runs the Vitest + React Testing Library test suite covering backend unavailability & retry handling, rich formatted AI responses + citations + feedback actions, multilingual switching, Live Voice permission/error/cleanup handling, and Shadow DOM `<aura-assistant>` mounting and style isolation.
