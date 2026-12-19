# AUra (`aureka-ai-assistant`) – Embeddable AU Bank AI Assistant

`aureka-ai-assistant` packages AU Small Finance Bank's **AUra Banking Discovery Assistant** as a reusable, Shadow DOM–isolated floating widget, Web Component (`<aura-assistant>`), `<script>` bundle, and React library communicating with the existing AUreka FastAPI RAG backend (`POST /api/chat`).

> [!NOTE]
> The standalone 4-screen AUra web app (`OnboardingApp` + `WelcomePage` -> `FeatureDiscovery` -> `HowItWorks` -> `App`) builds separately via `npm run build` into `dist/` for Vercel deployment, while npm package distributables build cleanly into `dist-lib/` without leaking standalone body CSS or large hero assets.

---

## Key Capabilities

- **Floating Banking Launcher & Compact Panel:** Bottom-right (`#713B8E`) or bottom-left circular launcher button (`62px`, `24px` offset, accessible tooltip `"Chat with AUra"`), opening into a responsive `420px × 620px` panel (`100dvh` full-screen on mobile) with lazy mounting, Escape-to-close, focus restoration, and conversation preservation across minimize/close/reopen cycles.
- **AUra Banking Services Dashboard & Guided Journeys:** Displays a 3-column grid of verified AU Bank service categories backed by indexed `au.bank.in` corpus domains (Accounts, Fixed Deposits, Recurring Deposits, Overdraft, Loan Eligibility, Loans, Credit Cards, Debit Cards, Investments, Digital Banking, Insurance, Payments & Transfers, Service Requests, Apply Guidance, Offers & Benefits). Clicking a category opens localized guided questions that submit directly to the FastAPI RAG pipeline.
- **Multilingual UI (`English`, `Hindi`, `Hinglish`):** Live switching inside Shadow DOM via `composedPath()` updates dashboard cards, guided prompts, and backend `language` parameters without clearing conversation history.
- **Shadow DOM Style Isolation:** Encapsulates styles inside open Shadow DOM (`adoptedStyleSheets` in modern browsers with `<style>` fallback) so host stylesheets and Tailwind/Bootstrap overrides do not break widget layout—and widget styles never mutate host `<body>`.
- **Voice Dictation & Accessibility:** Built-in browser Web Speech API dictation, full keyboard controls, `aria-live` announcements, and `prefers-reduced-motion` support.

---

## Installation

### 1. Local Tarball Verification (Before Publishing)

```bash
cd frontend
npm run build:lib
npm pack
```

Then inside an independent host project:

```bash
npm install /absolute/path/to/aureka-ai-assistant-1.0.1.tgz
```

### 2. npm Registry Installation

```bash
npm install aureka-ai-assistant
```

---

## Integration Examples

### Option A: Programmatic Floating Widget (Framework-Agnostic npm Package)

No host React setup required; React is bundled inside `aura-widget.*.js` and connects to the deployed AUreka Azure RAG backend by default (`apiUrl` override optional):

```javascript
import { initAuraWidget } from 'aureka-ai-assistant';

const widget = initAuraWidget({
  mode: 'floating',
  position: 'bottom-right',
  primaryColor: '#713B8E',
  brandTitle: 'AUra Assistant',
  language: 'English',
  defaultOpen: false,
  initialView: 'services',
  showServiceGrid: true,
  enabledServices: [
    'accounts',
    'fixed-deposits',
    'recurring-deposits',
    'loans',
    'credit-cards',
    'debit-cards',
    'digital-banking',
    'payments',
    'support',
  ],
});

// Optional: target a custom HTTPS backend or http://localhost:8000 for local development:
// initAuraWidget({ apiUrl: 'http://localhost:8000' });

// Imperative controls:
// widget.open();
// widget.close();
// widget.toggle();
// widget.resetChat();
// widget.setLanguage('Hinglish');
// widget.destroy();
```

### Option B: Plain HTML `<script>` Snippet Integration

Host `dist-lib/aura-widget.js` on your authorized static host or CDN:

```html
<script src="/path/to/dist-lib/aura-widget.js"></script>
<script>
  window.AuraAssistantWidget.initAuraWidget({
    position: 'bottom-right',
    primaryColor: '#713B8E',
    brandTitle: 'AUra Assistant',
  });
</script>
```

Declarative single-tag auto-initialization is also supported (omit `data-api-url` to use the default Azure backend, or pass `data-api-url="https://..."` to override):

```html
<script
  src="/path/to/dist-lib/aura-widget.js"
  data-aura-auto-init
  data-position="bottom-right"
  data-primary-color="#713B8E"
  data-brand-title="AUra Assistant"
  data-language="English"
></script>
```

*(Note: Replace `/path/to/dist-lib/aura-widget.js` with your hosted script path or CDN asset.)*

### Option C: Declarative `<aura-assistant>` Web Component

```html
<script type="module">
  import 'aureka-ai-assistant';
</script>

<aura-assistant
  mode="floating"
  position="bottom-right"
  primary-color="#713B8E"
  brand-title="AUra Assistant"
  language="English"
></aura-assistant>
```

*(Note: Omitting `mode` preserves legacy inline embedding (`mode="inline"`) for backward compatibility, and omitting `api-url` uses the deployed Azure HTTPS backend automatically.)*

### Option D: Direct React Integration (`aureka-ai-assistant/react`)

For React 19 host apps (externalizes `react`, `react-dom`, and `lucide-react`):

```jsx
import { AuraChatWidget } from 'aureka-ai-assistant/react';
import 'aureka-ai-assistant/style.css';

export function BankSupportHost() {
  return (
    <AuraChatWidget
      mode="floating"
      position="bottom-right"
      primaryColor="#713B8E"
      brandTitle="AUra Assistant"
      showServiceGrid
    />
  );
}
```

---

## Configuration Reference

| Option / JS Property | HTML Attribute | Default (`initAuraWidget`) | Description |
| --- | --- | --- | --- |
| `apiUrl` | `api-url` | `'https://aura-backend.livelymoss-14e85e59.uaenorth.azurecontainerapps.io'` | Optional override for backend FastAPI base URL (`https://` required for remote URLs; `http://localhost:<port>` / `127.0.0.1` permitted for local dev; same-origin `/proxy` paths supported) |
| `mode` | `mode` | `'floating'` (`'inline'` for legacy bare `<aura-assistant>`) | `'floating'` \| `'inline'` |
| `position` | `position` | `'bottom-right'` | `'bottom-right'` \| `'bottom-left'` |
| `primaryColor` | `primary-color` | `'#713B8E'` | Brand accent color (`#RGB`, `#RRGGBB`, `rgb(...)`, `hsl(...)`) |
| `brandTitle` | `brand-title` | `'AUra Assistant'` | Assistant header title |
| `logoUrl` | `logo-url` | `undefined` | Optional validated `https:` / local logo URL |
| `theme` | `theme` | `'light'` | `'light'` \| `'dark'` |
| `language` | `language` | `'English'` | `'English'` \| `'Hindi'` \| `'Hinglish'` |
| `defaultOpen` | `default-open` | `false` | Opens floating panel automatically on mount |
| `launcherLabel` | `launcher-label` | `'Chat with AUra'` | Accessible label & hover tooltip for launcher button |
| `widgetId` | `widget-id` | `'aura-default-widget'` / unique per element | Namespace isolating multiple instances & storage keys |
| `placeholder` | `placeholder` | Localized default | Custom message input placeholder |
| `initialView` | `initial-view` | `'services'` | `'services'` (home dashboard) \| `'chat'` |
| `showServiceGrid` | `show-service-grid` | `true` (`floating`), `false` (`inline`) | Enables banking services home dashboard & guided journeys |
| `enabledServices` | `enabled-services` | All 15 verified categories | Array or comma-separated allowlist of service IDs |
| `servicesConfig` | JS property only | `undefined` | Label/description/order/question overrides per service ID |
| `timeoutMs` | `timeout-ms` | `40000` | HTTP request timeout in milliseconds |
| `chatEndpoint` | `chat-endpoint` | `'/api/chat'` | FastAPI chat endpoint path (override to e.g. `'/api/v1/chat'` for versioned backends) |
| `sessionEndpoint` | `session-endpoint` | `'/api/session'` | FastAPI session endpoint path (e.g. `'/api/v1/session'`) |
| `feedbackEndpoint` | `feedback-endpoint` | `'/api/feedback'` | FastAPI feedback endpoint path (e.g. `'/api/v1/feedback'`) |

---

## Backend Integration, CORS & Security Requirements

1. **API Contract (`POST /api/chat`):** Sends `{ message, session_id, language }` and expects `{ answer, sources: [{ title, url }], suggested_questions: string[], status, session_id }`.
2. **CORS Configuration (`backend/retrieval/config.py` & Azure Container Apps):** The widget defaults to `https://aura-backend.livelymoss-14e85e59.uaenorth.azurecontainerapps.io`. Ensure the host website's exact origin (e.g. `https://www.au.bank.in`, `https://your-host-site.com`) is permitted by the backend's `CORS_ORIGINS` setting (`HTTP 400 Disallowed CORS origin` otherwise). Because widget requests do not use cookies, backend `CORSMiddleware` can safely configure `allow_credentials=False` if opening CORS to arbitrary third-party host websites, paired with rate limiting.
3. **Production Backend Security Considerations:** Backend retrieval on Azure applies layered guardrails, PII protection, HTTP security headers, and sliding-window per-IP rate limits on `/api/chat`, `/api/session`, and `/api/feedback`. Keep `ADMIN_API_KEY` fail-closed on the separate admin service (`backend/app/admin.py`).
4. **HTTPS & CSP Compatibility:** Non-local HTTP `apiUrl` overrides are blocked client-side. Host CSP policies should permit:
   - `connect-src`: `https://aura-backend.livelymoss-14e85e59.uaenorth.azurecontainerapps.io` (or your custom `apiUrl`)
   - `script-src`: Script host origin (or nonce/hash)
   - `style-src`: Modern browsers use Shadow DOM `adoptedStyleSheets` automatically without requiring `'unsafe-inline'`; older browsers or `<style>` fallbacks can supply `<aura-assistant nonce="...">`.
5. **No Sensitive Data Collection:** Keep guided banking journeys informational only; never collect passwords, PINs, OTPs, CVVs, Aadhaar, or PAN numbers in client inputs or modals.

---

## Browser Compatibility, Voice & Accessibility

- **Browsers:** Modern Chromium, Edge, Firefox, and Safari supporting Custom Elements v1 & Shadow DOM.
- **Voice Input Limitations:** Uses browser `SpeechRecognition` / `webkitSpeechRecognition` (varies by browser vendor; unsupported browsers cleanly surface a non-blocking message to type instead; third-party iframes require `allow="microphone"`). Disconnected live WebSocket/WebRTC audio modules remain separated under optional `aureka-ai-assistant/voice`.
- **Accessibility:** Keyboard-navigable buttons, Escape-to-close with focus restoration to launcher, `aria-live="polite"` chat log, clear error alerts, and `@media (prefers-reduced-motion: reduce)` rules.

---

## Troubleshooting

- **Browser shows `"Unable to connect. Please check your internet connection."` or `OPTIONS /api/chat` returns `400 Disallowed CORS origin`:** Verify the host website's origin (`https://...` or `http://localhost:...`) is allowed by the Azure backend's `CORS_ORIGINS` configuration, or pass `apiUrl: 'http://localhost:8000'` when running a local FastAPI instance.
- **`HTTPS is required for non-local backend API URLs.`:** Non-local `http://` overrides are rejected client-side. Always serve custom remote backends over `https://` (`http://localhost` and `http://127.0.0.1` are allowed locally).
- **Custom strict validation (`requireApiUrl: true`):** Callers explicitly passing `{ requireApiUrl: true }` to `validateWidgetConfig` or `resolveApiConfig` will see `AUra Configuration Error` if `apiUrl` is blank.
- **`"Too many requests right now..."` (`HTTP 429`):** Host/client requests exceeded backend sliding-window rate limits; wait for the `Retry-After` window before retrying.
- **Voice dictation disabled in embedded pages:** Ensure browser `SpeechRecognition` / `webkitSpeechRecognition` is supported and that any enclosing `<iframe>` grants `allow="microphone"`.

---

## Version Compatibility

| Component | Supported Versions |
| --- | --- |
| **Node.js (Host Build)** | `>= 18.0.0` (tested on Node `v24.x`) |
| **Framework-Agnostic (`aureka-ai-assistant`, `<script>`)** | Any HTML5 / Vite / Next.js / Angular / Vanilla JS site (React is bundled internally inside `aureka-ai-assistant`'s `dist-lib/aura-widget.*.js`) |
| **React Wrapper (`aureka-ai-assistant/react`)** | React `19.x` (`peerDependencies` optional: `react ^19.0.0`, `react-dom ^19.0.0`) |
| **Browsers** | Modern Chromium, Edge, Firefox, Safari (Custom Elements v1 + open Shadow DOM) |
| **FastAPI RAG Backend** | Compatible with `/api/chat`, `/api/session`, `/api/feedback` and versioned paths (e.g., `/api/v1/chat`) via configurable endpoint options |

---

## Versioning & Rollback Strategy

- **SemVer Packaging:** Published under semantic versioning (`MAJOR.MINOR.PATCH`). Always check `npm pack --dry-run` before publishing.
- **Pinned Rollback for Host Sites:** Production websites referencing script snippets or npm packages should pin minor/patch releases (e.g. `aureka-ai-assistant@1.0.2` instead of `@latest`). If a regression occurs, update the host version pin to the previous known-good release and mark the faulty version via `npm deprecate aureka-ai-assistant@<bad-version> "Use <prev-version>"`.

## Publishing Procedure *(Do Not Run Without Explicit Approval)*

```bash
cd frontend
npm test -- --run
npm run build
npm run build:lib
npm pack --dry-run
# Only after explicit approval:
# npm publish --access public
```
