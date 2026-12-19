import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {
  destroyAllAuraWidgets,
  getAuraWidget,
  initAuraWidget,
} from '../../widget/register.js';
import { AuraChatWidget } from '../reactEntry.js';
import { VALID_SERVICE_IDS } from '../config/bankingServices.js';
import {
  DEFAULT_PRODUCTION_BACKEND_URL,
  apiRequest,
  resolveApiConfig,
} from '../services/api.js';
import globalCss from '../styles/global.css?raw';

function mockSuccessFetch(answerText = 'Regular FD tenures start from 7 days.', sources = []) {
  return vi.fn().mockResolvedValue({
    ok: true,
    status: 200,
    headers: { get: () => 'application/json' },
    json: async () => ({
      answer: answerText,
      sources:
        sources.length > 0
          ? sources
          : [
              {
                title: 'AU Fixed Deposits',
                url: 'https://www.au.bank.in/personal-banking/term-deposits/fixed-deposits',
              },
            ],
      suggested_questions: ['What is the minimum deposit amount?'],
      status: 'success',
    }),
  });
}

describe('AUra Floating Widget, Banking Services Dashboard & Guided Journeys', () => {
  const originalFetch = global.fetch;
  const originalSpeechRecognition = window.SpeechRecognition;
  const originalBodyStyle = document.body.getAttribute('style');

  beforeEach(() => {
    destroyAllAuraWidgets();
    document.body.innerHTML = '';
    window.localStorage.clear();
    window.sessionStorage.clear();
    vi.spyOn(console, 'error').mockImplementation(() => {});
  });

  afterEach(() => {
    destroyAllAuraWidgets();
    document.body.innerHTML = '';
    global.fetch = originalFetch;
    window.SpeechRecognition = originalSpeechRecognition;
    if (originalBodyStyle === null) {
      document.body.removeAttribute('style');
    } else {
      document.body.setAttribute('style', originalBodyStyle);
    }
    vi.restoreAllMocks();
  });

  it('starts closed by default with purple launcher, opens into 15-service dashboard, and restores focus on Escape', async () => {
    const user = userEvent.setup();
    const widget = initAuraWidget({
      apiUrl: 'https://backend.example.com',
      primaryColor: '#713B8E',
      brandTitle: 'AUra Banking Guide',
    });

    const el = widget.element;
    expect(el.shadowRoot).not.toBeNull();

    let launcher;
    await waitFor(() => {
      launcher = el.shadowRoot.querySelector('button[aria-label="Chat with AUra"]');
      expect(launcher).not.toBeNull();
    });

    expect(launcher).toHaveAttribute('aria-expanded', 'false');
    expect(launcher.style.backgroundColor).toBe('rgb(113, 59, 142)');
    // Lazy mount: panel is not mounted until first click
    expect(el.shadowRoot.querySelector('[role="dialog"]')).toBeNull();

    await user.click(launcher);

    const dialog = await waitFor(() => {
      const node = el.shadowRoot.querySelector('[role="dialog"]');
      expect(node).not.toBeNull();
      return node;
    });

    expect(launcher).toHaveAttribute('aria-expanded', 'true');
    expect(dialog.textContent).toContain("Hi! I'm AUra, your 24×7 banking assistant.");
    expect(dialog.textContent).toContain('How can I help you today?');

    // All 15 verified banking service cards appear
    const cards = el.shadowRoot.querySelectorAll('.aura-svc-card');
    expect(cards.length).toBe(VALID_SERVICE_IDS.length);

    // No standalone login/open-account portal buttons inside floating widget
    expect(dialog.querySelector('button[aria-label="Open Account"]')).toBeNull();
    expect(dialog.textContent).not.toContain('Continue in Demo Mode');

    // Escape closes dialog and restores focus to launcher
    fireEvent.keyDown(dialog, { key: 'Escape' });
    await waitFor(() => {
      expect(launcher).toHaveAttribute('aria-expanded', 'false');
    });
    await waitFor(() => {
      expect(el.shadowRoot.activeElement).toBe(launcher);
    });
  });

  it('supports service selection -> guided journey -> single backend POST /api/chat -> citations & follow-ups -> resume & reset', async () => {
    const user = userEvent.setup();
    global.fetch = mockSuccessFetch(
      'AU Bank offers FD tenures ranging from **7 days to 10 years**.'
    );

    const widget = initAuraWidget({
      apiUrl: 'https://api.example.com',
      position: 'bottom-left',
      widgetId: 'fd-test',
    });

    const el = widget.element;
    await waitFor(() => {
      expect(
        el.shadowRoot.querySelector('.aura-widget-root--bottom-left')
      ).not.toBeNull();
    });

    // Open via controller API
    await act(async () => {
      widget.open();
    });

    // Click Fixed Deposits service card
    const fdCard = await waitFor(() => {
      const card = el.shadowRoot.querySelector('[data-service-id="fixed-deposits"]');
      expect(card).not.toBeNull();
      return card;
    });
    await user.click(fdCard);

    await waitFor(() => {
      const panel = el.shadowRoot.querySelector('.aura-widget-panel');
      expect(panel.textContent).toContain('Fixed Deposits');
      expect(panel.textContent).toContain('What are the latest FD interest rates?');
    });

    // Click a guided question -> submits exactly once to /api/chat
    const guidedBtn = Array.from(el.shadowRoot.querySelectorAll('.aura-journey-q-btn')).find(
      (btn) => btn.textContent.includes('What deposit tenures are available?')
    );
    await user.click(guidedBtn);

    await waitFor(() => {
      expect(global.fetch).toHaveBeenCalledTimes(1);
    });

    const [reqUrl, reqOpts] = global.fetch.mock.calls[0];
    expect(reqUrl).toBe('https://api.example.com/api/chat');
    const body = JSON.parse(reqOpts.body);
    expect(body.message).toBe('What deposit tenures are available?');
    expect(body.language).toBe('English');
    expect(body.session_id).toMatch(/^aura_/);

    await waitFor(() => {
      const panel = el.shadowRoot.querySelector('.aura-widget-panel');
      expect(panel.textContent).toContain('7 days to 10 years');
      expect(panel.textContent).toContain('AU Fixed Deposits');
      expect(panel.textContent).toContain('What is the minimum deposit amount?');
    });

    // Navigate Home without deleting conversation -> Resume Conversation shows (2)
    const homeBtn = el.shadowRoot.querySelector('button[aria-label="Banking Services Home"]');
    await user.click(homeBtn);
    const resumeBtn = await waitFor(() => {
      const btn = el.shadowRoot.querySelector('.aura-resume-btn');
      expect(btn).not.toBeNull();
      return btn;
    });
    expect(resumeBtn.textContent).toContain('Resume Conversation (2)');

    // Minimize and reopen preserves dashboard + conversation
    await act(async () => {
      widget.close();
    });
    await act(async () => {
      widget.open();
    });
    await user.click(el.shadowRoot.querySelector('.aura-resume-btn'));
    await waitFor(() => {
      expect(el.shadowRoot.querySelector('.aura-widget-panel').textContent).toContain(
        '7 days to 10 years'
      );
    });

    // Reset Chat clears messages, rotates session ID, and returns Home
    const firstSession = body.session_id;
    await act(async () => {
      widget.resetChat();
    });
    await waitFor(() => {
      const panelText = el.shadowRoot.querySelector('.aura-widget-panel').textContent;
      expect(panelText).toContain("Hi! I'm AUra, your 24×7 banking assistant.");
      expect(panelText).not.toContain('7 days to 10 years');
    });

    // Next message uses rotated session_id
    const textarea = el.shadowRoot.querySelector('textarea.aura-composer__input');
    await user.type(textarea, 'Hello AUra{Enter}');
    await waitFor(() => {
      expect(global.fetch).toHaveBeenCalledTimes(2);
    });
    const nextBody = JSON.parse(global.fetch.mock.calls[1][1].body);
    expect(nextBody.session_id).not.toBe(firstSession);
  });

  it('switches language inside Shadow DOM via composedPath(), translates services cleanly, and preserves messages', async () => {
    const user = userEvent.setup();
    global.fetch = mockSuccessFetch('यहाँ विवरण है।');

    const widget = initAuraWidget({
      apiUrl: 'https://api.example.com',
      defaultOpen: true,
      widgetId: 'lang-widget',
    });

    const el = widget.element;
    const langTrigger = await waitFor(() => {
      const btn = el.shadowRoot.querySelector('.aura-lang-trigger');
      expect(btn).not.toBeNull();
      return btn;
    });
    await user.click(langTrigger);

    // Click Hindi inside Shadow DOM dropdown
    const hindiOpt = await waitFor(() => {
      const btn = Array.from(el.shadowRoot.querySelectorAll('.aura-lang-option')).find((b) =>
        b.textContent.includes('Hindi')
      );
      expect(btn).toBeTruthy();
      return btn;
    });
    await user.click(hindiOpt);

    await waitFor(() => {
      const panel = el.shadowRoot.querySelector('.aura-widget-panel');
      expect(panel.textContent).toContain('खाता सेवाएं');
      expect(panel.textContent).toContain('नमस्ते! मैं AUra हूँ, आपका 24×7 बैंकिंग असिस्टेंट।');
      expect(
        el.shadowRoot.querySelector('[role="region"][aria-label="बैंकिंग सेवाएं देखें"]')
      ).not.toBeNull();
    });

    // Dictation works directly from dashboard and opens CHAT with Hindi payload
    window.SpeechRecognition = class {
      start() {
        this.onresult?.({
          results: [[{ transcript: 'बैलेंस कितना चाहिए' }]],
        });
        this.onend?.();
      }
      stop() {}
      abort() {}
    };

    const micBtn = el.shadowRoot.querySelector('button[aria-label="Dictate question"]');
    await user.click(micBtn);
    await user.keyboard('{Enter}');

    await waitFor(() => {
      expect(global.fetch).toHaveBeenCalledTimes(1);
    });
    const payload = JSON.parse(global.fetch.mock.calls[0][1].body);
    expect(payload.language).toBe('Hindi');
    expect(payload.message).toBe('बैलेंस कितना चाहिए');

    await waitFor(() => {
      expect(el.shadowRoot.querySelector('.aura-widget-panel').textContent).toContain('यहाँ विवरण है।');
    });

    // Switching back to Hinglish preserves existing conversation messages
    await user.click(el.shadowRoot.querySelector('.aura-lang-trigger'));
    const hinglishOpt = await waitFor(() => {
      const btn = Array.from(el.shadowRoot.querySelectorAll('.aura-lang-option')).find((b) =>
        b.textContent.includes('Hinglish')
      );
      expect(btn).toBeTruthy();
      return btn;
    });
    await user.click(hinglishOpt);
    await waitFor(() => {
      expect(el.shadowRoot.querySelector('.aura-widget-panel').textContent).toContain('यहाँ विवरण है।');
    });
  });

  it('filters enabledServices cleanly and supports custom logo, placeholder, and custom endpoints', async () => {
    const user = userEvent.setup();
    global.fetch = mockSuccessFetch('Custom endpoint answer.');

    const widget = initAuraWidget({
      apiUrl: 'https://api.example.com',
      chatEndpoint: '/v1/custom-chat',
      defaultOpen: true,
      enabledServices: ['accounts', 'credit-cards', 'unknown-bogus-id'],
      logoUrl: 'https://cdn.example.com/logo.png',
      placeholder: 'Ask AUra anything custom...',
      widgetId: 'custom-cfg',
    });

    const el = widget.element;
    const cards = await waitFor(() => {
      const nodes = el.shadowRoot.querySelectorAll('.aura-svc-card');
      expect(nodes.length).toBe(2);
      return nodes;
    });
    expect(cards[0].getAttribute('data-service-id')).toBe('accounts');
    expect(cards[1].getAttribute('data-service-id')).toBe('credit-cards');

    const logoImg = el.shadowRoot.querySelector('img.aura-au-badge--logo');
    expect(logoImg).not.toBeNull();
    expect(logoImg.getAttribute('src')).toBe('https://cdn.example.com/logo.png');

    const input = el.shadowRoot.querySelector('textarea.aura-composer__input');
    expect(input.getAttribute('placeholder')).toBe('Ask AUra anything custom...');
    await user.type(input, 'Test custom path{Enter}');

    await waitFor(() => {
      expect(global.fetch).toHaveBeenCalledTimes(1);
    });
    expect(global.fetch.mock.calls[0][0]).toBe('https://api.example.com/v1/custom-chat');
  });

  it('isolates multiple widget instances, prevents duplicates, validates HTTPS, cleans up on destroy, avoids body CSS leaks, and renders React AuraChatWidget', async () => {
    // 1. CSS leak guard: library CSS must never contain unscoped body rules
    expect(globalCss).not.toMatch(/^\s*body\s*\{/m);

    // 2. Reject insecure non-local HTTP URL cleanly
    const insecureWidget = initAuraWidget({
      apiUrl: 'http://public-insecure.example.com',
      defaultOpen: true,
      widgetId: 'insecure-one',
    });
    await waitFor(() => {
      const alertNode = insecureWidget.element.shadowRoot.querySelector('[role="alert"]');
      expect(alertNode).not.toBeNull();
      expect(alertNode.textContent).toContain(
        'HTTPS is required for non-local backend API URLs.'
      );
    });
    insecureWidget.destroy();

    // 3. Deduplicate same widgetId
    const w1 = initAuraWidget({ apiUrl: 'http://localhost:8000', widgetId: 'dup-id' });
    const w1Dup = initAuraWidget({
      apiUrl: 'http://localhost:8000',
      widgetId: 'dup-id',
      brandTitle: 'Updated Title',
    });
    expect(w1Dup).toBe(w1);
    expect(document.querySelectorAll('aura-assistant[widget-id="dup-id"]').length).toBe(1);

    // 4. Two widgets with distinct IDs maintain separate sessionStorage & sessions
    global.fetch = mockSuccessFetch('Isolated answer');
    const w2 = initAuraWidget({
      apiUrl: 'http://localhost:8000',
      widgetId: 'second-id',
      defaultOpen: true,
    });
    await act(async () => {
      w1.open();
    });

    await waitFor(() => {
      expect(w1.element.shadowRoot.querySelector('textarea.aura-composer__input')).not.toBeNull();
      expect(w2.element.shadowRoot.querySelector('textarea.aura-composer__input')).not.toBeNull();
    });

    const user = userEvent.setup();
    await user.type(
      w1.element.shadowRoot.querySelector('textarea.aura-composer__input'),
      'Query one{Enter}'
    );
    await user.type(
      w2.element.shadowRoot.querySelector('textarea.aura-composer__input'),
      'Query two{Enter}'
    );

    await waitFor(() => {
      expect(global.fetch).toHaveBeenCalledTimes(2);
    });
    const s1 = JSON.parse(global.fetch.mock.calls[0][1].body).session_id;
    const s2 = JSON.parse(global.fetch.mock.calls[1][1].body).session_id;
    expect(s1).not.toBe(s2);

    // 5. Destroy removes DOM node and cleans active registry
    w1.destroy();
    expect(getAuraWidget('dup-id')).toBeNull();
    expect(document.querySelector('aura-assistant[widget-id="dup-id"]')).toBeNull();
    expect(document.body.getAttribute('style')).toBe(originalBodyStyle);

    // 6. Verify direct React library export <AuraChatWidget />
    const { unmount } = render(
      <AuraChatWidget
        apiUrl="https://api.example.com"
        mode="floating"
        defaultOpen
        brandTitle="React Host Widget"
        widgetId="react-subpath"
      />
    );
    expect(document.body.textContent).toContain('React Host Widget');
    expect(document.body.textContent).toContain("Hi! I'm AUra, your 24×7 banking assistant.");
    unmount();
  });

  it('defaults floating JS, Web Component, and React widgets to deployed Azure HTTPS backend, preserves explicit overrides, and enforces HTTPS + strict requireApiUrl', async () => {
    const user = userEvent.setup();
    global.fetch = mockSuccessFetch('Default Azure backend response.');

    // 1. Omitting apiUrl in initAuraWidget defaults to deployed Azure HTTPS backend (no error card)
    const defaultWidget = initAuraWidget({
      defaultOpen: true,
      initialView: 'chat',
      widgetId: 'default-azure-widget',
    });
    expect(defaultWidget.element.getAttribute('api-url')).toBe(DEFAULT_PRODUCTION_BACKEND_URL);
    const defaultInput = await waitFor(() => {
      const el = defaultWidget.element.shadowRoot.querySelector('textarea.aura-composer__input');
      expect(el).not.toBeNull();
      return el;
    });
    await user.type(defaultInput, 'Default backend query{Enter}');
    await waitFor(() => {
      expect(global.fetch).toHaveBeenCalledTimes(1);
    });
    expect(global.fetch.mock.calls[0][0]).toBe(`${DEFAULT_PRODUCTION_BACKEND_URL}/api/chat`);
    defaultWidget.destroy();

    // 2. Omitting apiUrl in <aura-assistant mode="floating"> uses deployed Azure HTTPS backend
    const wcFloating = document.createElement('aura-assistant');
    wcFloating.setAttribute('mode', 'floating');
    wcFloating.setAttribute('default-open', 'true');
    wcFloating.setAttribute('initial-view', 'chat');
    wcFloating.setAttribute('widget-id', 'wc-azure-default');
    document.body.appendChild(wcFloating);
    const wcInput = await waitFor(() => {
      const el = wcFloating.shadowRoot?.querySelector('textarea.aura-composer__input');
      expect(el).not.toBeNull();
      return el;
    });
    await user.type(wcInput, 'Web component default query{Enter}');
    await waitFor(() => {
      expect(global.fetch).toHaveBeenCalledTimes(2);
    });
    expect(global.fetch.mock.calls[1][0]).toBe(`${DEFAULT_PRODUCTION_BACKEND_URL}/api/chat`);
    wcFloating.remove();

    // 3. Omitting apiUrl in React <AuraChatWidget mode="floating" /> uses deployed Azure HTTPS backend cleanly
    const { getByPlaceholderText, unmount } = render(
      <AuraChatWidget
        mode="floating"
        defaultOpen
        initialView="chat"
        widgetId="react-azure-default"
      />
    );
    const reactInput = await waitFor(() =>
      getByPlaceholderText('Ask in English, Hindi, or Hinglish...')
    );
    await user.type(reactInput, 'React default query{Enter}');
    await waitFor(() => {
      expect(global.fetch).toHaveBeenCalledTimes(3);
    });
    expect(global.fetch.mock.calls[2][0]).toBe(`${DEFAULT_PRODUCTION_BACKEND_URL}/api/chat`);
    unmount();

    // 4. Insecure non-local HTTP URL in inline <aura-assistant> surfaces configuration error
    const inlineInsecure = document.createElement('aura-assistant');
    inlineInsecure.setAttribute('api-url', 'http://public-insecure.example.com');
    document.body.appendChild(inlineInsecure);
    await waitFor(() => {
      const inlineAlert = inlineInsecure.shadowRoot.querySelector('[role="alert"]');
      expect(inlineAlert).not.toBeNull();
      expect(inlineAlert.textContent).toContain('HTTPS is required for non-local backend API URLs.');
    });
    inlineInsecure.remove();

    // 5. resolveApiConfig + apiRequest support useWidgetDefault and explicit requireApiUrl
    const widgetResolved = resolveApiConfig({ useWidgetDefault: true });
    expect(widgetResolved.baseUrl).toBe(DEFAULT_PRODUCTION_BACKEND_URL);
    const strictResolved = resolveApiConfig({ requireApiUrl: true });
    expect(strictResolved.baseUrl).toBe('');
    expect(strictResolved.baseUrlErrorCode).toBe('MISSING_URL');
    await expect(
      apiRequest('/api/chat', { method: 'POST', body: { message: 'hi' } }, { requireApiUrl: true })
    ).rejects.toMatchObject({ code: 'MISSING_URL' });
    expect(global.fetch).toHaveBeenCalledTimes(3);

    // 6. Explicit localhost and versioned /api/v1 overrides still work cleanly
    const localVersionedWidget = initAuraWidget({
      apiUrl: 'http://localhost:8000',
      chatEndpoint: '/api/v1/chat',
      defaultOpen: true,
      initialView: 'chat',
      widgetId: 'v1-local-widget',
    });
    const input = await waitFor(() => {
      const el = localVersionedWidget.element.shadowRoot.querySelector('textarea.aura-composer__input');
      expect(el).not.toBeNull();
      return el;
    });
    await user.type(input, 'Versioned API check{Enter}');
    await waitFor(() => {
      expect(global.fetch).toHaveBeenCalledTimes(4);
    });
    expect(global.fetch.mock.calls[3][0]).toBe('http://localhost:8000/api/v1/chat');
    localVersionedWidget.destroy();
  });
});
