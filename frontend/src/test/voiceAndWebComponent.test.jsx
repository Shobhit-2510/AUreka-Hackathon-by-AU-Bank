import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import App from '../App.jsx';
import { resolveApiConfig } from '../services/api.js';
import { AuraVoiceClient } from '../services/voiceService.js';
import { registerAuraAssistant } from '../webcomponent/AuraAssistantElement.js';

describe('AUra Assistant - Full-Page STT Dictation, Preserved Voice Service & Shadow DOM', () => {
  const originalWebSocket = global.WebSocket;
  const originalFetch = global.fetch;
  const originalMediaDevices = navigator.mediaDevices;
  const originalSpeechRecognition = window.SpeechRecognition;
  const originalWebkitSpeechRecognition = window.webkitSpeechRecognition;

  beforeEach(() => {
    window.localStorage.clear();
    window.sessionStorage.clear();
    vi.spyOn(console, 'error').mockImplementation(() => {});
  });

  afterEach(() => {
    global.WebSocket = originalWebSocket;
    global.fetch = originalFetch;
    Object.defineProperty(navigator, 'mediaDevices', {
      configurable: true,
      value: originalMediaDevices,
    });
    window.SpeechRecognition = originalSpeechRecognition;
    window.webkitSpeechRecognition = originalWebkitSpeechRecognition;
    vi.restoreAllMocks();
  });

  it('hides Live Voice Call UI and labels while keeping Speech-to-Text microphone button', async () => {
    const user = userEvent.setup();
    window.SpeechRecognition = undefined;
    window.webkitSpeechRecognition = undefined;

    render(<App />);

    expect(screen.queryByRole('button', { name: /Live Voice Call/i })).not.toBeInTheDocument();
    expect(screen.queryByText(/Live Voice Call/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Talk to AUra/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Speaking/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Listening/i)).not.toBeInTheDocument();

    const dictateBtn = screen.getByRole('button', { name: 'Dictate question' });
    expect(dictateBtn).toBeInTheDocument();

    await user.click(dictateBtn);
    expect(
      screen.getByText(
        'Speech-to-text dictation is not supported in this browser. Please type your question.'
      )
    ).toBeInTheDocument();
  });

  it('populates input via Speech-to-Text dictation microphone button and restores focus', async () => {
    const user = userEvent.setup();
    let mockInstance;

    window.SpeechRecognition = class {
      constructor() {
        mockInstance = this;
        this.lang = 'en-IN';
        this.interimResults = false;
        this.continuous = false;
      }
      start() {
        this.onresult?.({
          results: [[{ transcript: 'Minimum balance details' }]],
        });
        this.onend?.();
      }
      stop() {}
    };

    render(<App />);

    await user.click(screen.getByRole('button', { name: 'Dictate question' }));
    expect(mockInstance.lang).toBe('en-IN');
    const input = screen.getByPlaceholderText('Ask in English, Hindi, or Hinglish...');
    expect(input).toHaveValue('Minimum balance details');
    expect(input).toHaveFocus();
  });

  it('submits dictated message immediately on Enter without clicking the input', async () => {
    const user = userEvent.setup();
    let recognitionStarts = 0;

    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      headers: { get: () => 'application/json' },
      json: async () => ({
        answer: 'AU Value Savings requires ₹10,000 AMB.',
        sources: [],
        suggested_questions: [],
        status: 'success',
      }),
    });

    window.SpeechRecognition = class {
      start() {
        recognitionStarts += 1;
        setTimeout(() => {
          this.onresult?.({
            results: [[{ transcript: 'What is the savings minimum balance?' }]],
          });
          this.onend?.();
        }, 10);
      }
      stop() {}
      abort() {}
    };

    render(<App />);

    await user.click(screen.getByRole('button', { name: 'Dictate question' }));
    const input = screen.getByPlaceholderText('Ask in English, Hindi, or Hinglish...');
    await waitFor(() => {
      expect(input).toHaveValue('What is the savings minimum balance?');
    });

    await user.keyboard('{Enter}');

    await waitFor(() => {
      expect(global.fetch).toHaveBeenCalledTimes(1);
    });
    const parsedBody = JSON.parse(global.fetch.mock.calls[0][1].body);
    expect(parsedBody.message).toBe('What is the savings minimum balance?');
    expect(recognitionStarts).toBe(1);
    expect(input).toHaveValue('');
  });

  it('submits dictated message on Enter even when focus stays on mic button or moves to document.body, without duplicate submit or re-dictating', async () => {
    const user = userEvent.setup();
    let recognitionStarts = 0;

    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      headers: { get: () => 'application/json' },
      json: async () => ({
        answer: 'Here are the FD interest rates.',
        sources: [],
        suggested_questions: [],
        status: 'success',
      }),
    });

    window.SpeechRecognition = class {
      start() {
        recognitionStarts += 1;
        this.onresult?.({
          results: [[{ transcript: 'FD interest rates' }]],
        });
        this.onend?.();
      }
      stop() {}
      abort() {}
    };

    render(<App />);

    const dictateBtn = screen.getByRole('button', { name: 'Dictate question' });
    await user.click(dictateBtn);

    // Explicitly keep focus on the microphone button (simulating browsers/flows where focus stays on mic)
    dictateBtn.focus();
    expect(dictateBtn).toHaveFocus();

    await user.keyboard('{Enter}');

    await waitFor(() => {
      expect(global.fetch).toHaveBeenCalledTimes(1);
    });
    expect(JSON.parse(global.fetch.mock.calls[0][1].body).message).toBe('FD interest rates');
    expect(recognitionStarts).toBe(1);

    // Now test focus on document.body after a second dictation
    await user.click(dictateBtn);
    const input = screen.getByPlaceholderText('Ask in English, Hindi, or Hinglish...');
    expect(input).toHaveValue('FD interest rates');

    input.blur();
    expect(document.body).toHaveFocus();

    await user.keyboard('{Enter}');

    await waitFor(() => {
      expect(global.fetch).toHaveBeenCalledTimes(2);
    });
    expect(recognitionStarts).toBe(2);
  });

  it('stops active dictation on Enter submit so late recognition results do not repopulate input', async () => {
    const user = userEvent.setup();
    let mockInstance;
    const abortSpy = vi.fn();

    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      headers: { get: () => 'application/json' },
      json: async () => ({
        answer: 'AU Bank savings info.',
        sources: [],
        suggested_questions: [],
        status: 'success',
      }),
    });

    window.SpeechRecognition = class {
      constructor() {
        mockInstance = this;
      }
      start() {
        this.onresult?.({
          results: [[{ transcript: 'Savings account features' }]],
        });
      }
      stop() {}
      abort() {
        abortSpy();
      }
    };

    render(<App />);

    await user.click(screen.getByRole('button', { name: 'Dictate question' }));
    const input = screen.getByPlaceholderText('Ask in English, Hindi, or Hinglish...');
    expect(input).toHaveValue('Savings account features');

    // Submit immediately before onend fires
    await user.keyboard('{Enter}');

    await waitFor(() => {
      expect(global.fetch).toHaveBeenCalledTimes(1);
    });
    expect(abortSpy).toHaveBeenCalledTimes(1);
    expect(input).toHaveValue('');

    // Simulate delayed recognition callback firing after submission
    act(() => {
      mockInstance.onresult?.({
        results: [[{ transcript: 'Savings account features' }]],
      });
      mockInstance.onend?.();
    });
    expect(input).toHaveValue('');
  });

  it('supports Speak -> click input -> Enter, Speak -> click Send, and Shift+Enter newline without submit', async () => {
    const user = userEvent.setup();

    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      headers: { get: () => 'application/json' },
      json: async () => ({
        answer: 'Response received.',
        sources: [],
        suggested_questions: [],
        status: 'success',
      }),
    });

    let spokenPhrase = 'First spoken question';
    window.SpeechRecognition = class {
      start() {
        this.onresult?.({
          results: [[{ transcript: spokenPhrase }]],
        });
        this.onend?.();
      }
      stop() {}
      abort() {}
    };

    render(<App />);

    const dictateBtn = screen.getByRole('button', { name: 'Dictate question' });
    const input = screen.getByPlaceholderText('Ask in English, Hindi, or Hinglish...');

    // Scenario: Speak -> Shift+Enter inserts newline without submitting
    await user.click(dictateBtn);
    await user.keyboard('{Shift>}{Enter}{/Shift}');
    expect(global.fetch).not.toHaveBeenCalled();
    expect(input.value).toContain('\n');

    // Scenario: Speak -> click input -> Enter submits once
    await user.clear(input);
    spokenPhrase = 'Click input then Enter';
    await user.click(dictateBtn);
    await user.click(input);
    await user.keyboard('{Enter}');

    await waitFor(() => {
      expect(global.fetch).toHaveBeenCalledTimes(1);
    });
    expect(JSON.parse(global.fetch.mock.calls[0][1].body).message).toBe(
      'Click input then Enter'
    );

    // Scenario: Speak -> click Send submits once
    spokenPhrase = 'Speak then click Send';
    await user.click(dictateBtn);
    const sendBtn = screen.getByRole('button', { name: 'Send message' });
    expect(sendBtn).not.toBeDisabled();
    await user.click(sendBtn);

    await waitFor(() => {
      expect(global.fetch).toHaveBeenCalledTimes(2);
    });
    expect(JSON.parse(global.fetch.mock.calls[1][1].body).message).toBe(
      'Speak then click Send'
    );
  });

  it('prevents duplicate submissions and ignores Enter when empty or when modal/other controls are active', async () => {
    const user = userEvent.setup();
    let resolveFetch;
    global.fetch = vi.fn(
      () =>
        new Promise((resolve) => {
          resolveFetch = resolve;
        })
    );

    render(<App />);

    const input = screen.getByPlaceholderText('Ask in English, Hindi, or Hinglish...');

    // Empty / whitespace input must not submit
    await user.type(input, '   ');
    await user.keyboard('{Enter}');
    expect(global.fetch).not.toHaveBeenCalled();

    // Enter on microphone button while input is empty still toggles dictation (does not submit empty)
    await user.clear(input);
    let emptyMicTriggered = false;
    window.SpeechRecognition = class {
      start() {
        emptyMicTriggered = true;
        this.onend?.();
      }
      stop() {}
      abort() {}
    };
    const dictateBtn = screen.getByRole('button', { name: 'Dictate question' });
    dictateBtn.focus();
    await user.keyboard('{Enter}');
    expect(emptyMicTriggered).toBe(true);
    expect(global.fetch).not.toHaveBeenCalled();

    // Pressing Enter inside Search modal must not submit draft text in background composer
    await user.clear(input);
    await user.type(input, 'Draft question in composer');
    await user.click(screen.getByRole('button', { name: 'Search questions and messages' }));
    const dialog = screen.getByRole('dialog');
    const searchInput = within(dialog).getByPlaceholderText('Search recent or suggested topics...');
    await user.type(searchInput, 'Savings{Enter}');
    expect(global.fetch).not.toHaveBeenCalled();
    await user.click(within(dialog).getByRole('button', { name: 'Close dialog' }));

    // Pressing Enter rapidly or while focused on Send button must submit only once
    const sendBtn = screen.getByRole('button', { name: 'Send message' });
    sendBtn.focus();
    fireEvent.keyDown(sendBtn, { key: 'Enter' });
    fireEvent.keyDown(sendBtn, { key: 'Enter' });
    fireEvent.click(sendBtn);

    expect(global.fetch).toHaveBeenCalledTimes(1);

    await act(async () => {
      resolveFetch({
        ok: true,
        headers: { get: () => 'application/json' },
        json: async () => ({
          answer: 'Single response.',
          sources: [],
          suggested_questions: [],
          status: 'success',
        }),
      });
    });

    // Pressing Enter on another button (e.g. a Suggested Question) sends that question, not draft text
    await user.type(input, 'Unrelated draft');
    const suggestedBtn = screen.getAllByRole('button', {
      name: 'What is the minimum balance?',
    })[0];
    suggestedBtn.focus();
    await user.keyboard('{Enter}');
    expect(global.fetch).toHaveBeenCalledTimes(2);
    expect(JSON.parse(global.fetch.mock.calls[1][1].body).message).toBe(
      'What is the minimum balance?'
    );
  });

  it('submits dictated message immediately on Enter inside <aura-assistant> Shadow DOM', async () => {
    const user = userEvent.setup();
    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      headers: { get: () => 'application/json' },
      json: async () => ({
        answer: 'Shadow DOM response.',
        sources: [],
        suggested_questions: [],
        status: 'success',
      }),
    });

    window.SpeechRecognition = class {
      start() {
        this.onresult?.({
          results: [[{ transcript: 'Shadow DOM voice query' }]],
        });
        this.onend?.();
      }
      stop() {}
      abort() {}
    };

    registerAuraAssistant('aura-assistant');
    const el = document.createElement('aura-assistant');
    await act(async () => {
      document.body.appendChild(el);
    });

    try {
      await waitFor(() => {
        expect(
          el.shadowRoot.querySelector('button[aria-label="Dictate question"]')
        ).not.toBeNull();
      });

      const micBtn = el.shadowRoot.querySelector('button[aria-label="Dictate question"]');
      await user.click(micBtn);

      const textarea = el.shadowRoot.querySelector('textarea.aura-composer__input');
      expect(textarea.value).toBe('Shadow DOM voice query');

      // Test Enter when focus stays on mic button inside Shadow DOM
      micBtn.focus();
      await user.keyboard('{Enter}');

      await waitFor(() => {
        expect(global.fetch).toHaveBeenCalledTimes(1);
      });
      expect(JSON.parse(global.fetch.mock.calls[0][1].body).message).toBe(
        'Shadow DOM voice query'
      );
    } finally {
      await act(async () => {
        el.remove();
      });
    }
  });

  it('preserves AuraVoiceClient backend service module for future reconnection', async () => {
    const resolvedDefault = resolveApiConfig({
      apiUrl: undefined,
      voiceWsUrl: undefined,
      protocol: undefined,
    });
    expect(resolvedDefault.voiceWsUrl).toBe('ws://localhost:8000/ws/voice');

    const mockTrack = { enabled: true, stop: vi.fn() };
    Object.defineProperty(navigator, 'mediaDevices', {
      configurable: true,
      value: {
        getUserMedia: vi.fn().mockResolvedValue({
          getAudioTracks: () => [mockTrack],
          getTracks: () => [mockTrack],
        }),
      },
    });

    class MockSocket {
      constructor() {
        this.readyState = 1;
        setTimeout(() => this.onopen?.(), 5);
      }
      send() {}
      close() {}
    }
    MockSocket.OPEN = 1;
    global.WebSocket = MockSocket;

    const client = new AuraVoiceClient({ voiceWsUrl: 'ws://localhost:8000/ws/voice' });
    await client.requestMicrophone();
    await client.connect();
    client.setMuted(true);
    expect(mockTrack.enabled).toBe(false);
    client.disconnect();
    expect(mockTrack.stop).toHaveBeenCalledTimes(1);
  });

  it('mounts <aura-assistant> inside isolated Shadow DOM with full-page layout and cleans up on unmount', async () => {
    registerAuraAssistant('aura-assistant');

    const el = document.createElement('aura-assistant');
    el.setAttribute('api-url', 'http://localhost:9001');
    el.setAttribute('language', 'Hinglish');
    el.setAttribute('theme', 'dark');

    await act(async () => {
      document.body.appendChild(el);
    });

    expect(el.shadowRoot).not.toBeNull();
    expect(el.shadowRoot.mode).toBe('open');

    const styleTag = el.shadowRoot.querySelector('style');
    expect(styleTag).not.toBeNull();
    expect(styleTag.textContent).toContain('.aura-workspace-card');

    try {
      await waitFor(() => {
        const shell = el.shadowRoot.querySelector('.aura-shell');
        expect(shell).not.toBeNull();
        expect(shell).toHaveAttribute('data-theme', 'dark');
        expect(shell.textContent).toContain('Hinglish');
        expect(shell.textContent).toContain('AUra Assistant');
        expect(shell.textContent).toContain('Recent Questions');
        expect(shell.textContent).not.toContain('Live Voice Call');
      });
    } finally {
      await act(async () => {
        el.remove();
      });
    }
    expect(el._reactRoot).toBeNull();
  });
});
