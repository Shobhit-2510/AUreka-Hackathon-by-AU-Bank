import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import App from '../App.jsx';
import {
  DEFAULT_API_TIMEOUT_MS,
  apiRequest,
  resolveApiConfig,
} from '../services/api.js';
import { sendChatMessage } from '../services/chatService.js';

function createAbortAwareDelayedFetch(delayMs, payload) {
  return vi.fn(
    (_url, options = {}) =>
      new Promise((resolve, reject) => {
        const signal = options.signal;
        if (signal?.aborted) {
          reject(new DOMException('Aborted', 'AbortError'));
          return;
        }
        const timer = setTimeout(() => {
          resolve({
            ok: true,
            status: 200,
            headers: { get: () => 'application/json' },
            json: async () => payload,
          });
        }, delayMs);

        signal?.addEventListener(
          'abort',
          () => {
            clearTimeout(timer);
            reject(new DOMException('Aborted', 'AbortError'));
          },
          { once: true }
        );
      })
  );
}

describe('AUra Frontend Reliability, Session Isolation, Timeouts & Disabled Attachments', () => {
  const originalFetch = global.fetch;
  const originalInnerWidth = window.innerWidth;

  beforeEach(() => {
    window.localStorage.clear();
    window.sessionStorage.clear();
    vi.spyOn(console, 'error').mockImplementation(() => {});
  });

  afterEach(() => {
    vi.useRealTimers();
    global.fetch = originalFetch;
    Object.defineProperty(window, 'innerWidth', {
      configurable: true,
      writable: true,
      value: originalInnerWidth,
    });
    vi.restoreAllMocks();
  });

  it('1. handles normal successful chatbot response and abstained response without fabrication', async () => {
    const user = userEvent.setup();
    global.fetch = vi
      .fn()
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        headers: { get: () => 'application/json' },
        json: async () => ({
          answer: 'AU Value Savings Account requires ₹10,000 AMB in urban branches.',
          sources: [
            { title: 'AU Value Savings', url: 'https://www.au.bank.in/savings' },
          ],
          suggested_questions: ['What about Royale Savings?'],
          status: 'success',
          session_id: 'aura_srv_1',
        }),
      })
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        headers: { get: () => 'application/json' },
        json: async () => ({
          answer:
            "I couldn't find verified details for your personal account balance on public AU Bank pages.",
          sources: [{ title: 'AU Bank Official Website', url: 'https://www.au.bank.in/' }],
          suggested_questions: ['What savings accounts does AU Bank offer?'],
          status: 'abstained',
          session_id: 'aura_srv_1',
        }),
      });

    render(<App />);

    const input = screen.getByPlaceholderText('Ask in English, Hindi, or Hinglish...');
    await user.type(input, 'AU Value Savings minimum balance');
    await user.keyboard('{Enter}');

    await waitFor(() => {
      expect(
        screen.getByText('AU Value Savings Account requires ₹10,000 AMB in urban branches.')
      ).toBeInTheDocument();
    });

    await user.type(input, 'What is my account balance?');
    await user.keyboard('{Enter}');

    await waitFor(() => {
      expect(
        screen.getByText(/couldn't find verified details for your personal account balance/i)
      ).toBeInTheDocument();
    });
  });

  it('2. allows a delayed response after 25s (before 40s default timeout) without timing out', async () => {
    vi.useFakeTimers();
    expect(DEFAULT_API_TIMEOUT_MS).toBe(40000);
    expect(resolveApiConfig().timeoutMs).toBe(40000);

    global.fetch = createAbortAwareDelayedFetch(25000, {
      answer: 'Delayed 25s response arrived cleanly.',
      sources: [{ title: 'AU FD', url: 'https://www.au.bank.in/fixed-deposit' }],
      suggested_questions: ['Tenure options?'],
      status: 'success',
    });

    render(<App />);
    const input = screen.getByPlaceholderText('Ask in English, Hindi, or Hinglish...');
    fireEvent.change(input, { target: { value: 'Delayed query 25s' } });
    fireEvent.keyDown(input, { key: 'Enter' });

    await act(async () => {
      await vi.advanceTimersByTimeAsync(24999);
    });
    expect(
      screen.queryByText('Delayed 25s response arrived cleanly.')
    ).not.toBeInTheDocument();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(10);
    });
    expect(
      screen.getByText('Delayed 25s response arrived cleanly.')
    ).toBeInTheDocument();
    expect(
      screen.queryByText('The response is taking longer than expected. Please try again.')
    ).not.toBeInTheDocument();
    expect(global.fetch).toHaveBeenCalledTimes(1);
  });

  it('3. aborts requests exceeding configured 40s timeout and shows friendly timeout message', async () => {
    vi.useFakeTimers();
    global.fetch = createAbortAwareDelayedFetch(60000, {
      answer: 'Should never resolve after timeout',
      sources: [],
      suggested_questions: [],
      status: 'success',
    });

    render(<App />);
    const input = screen.getByPlaceholderText('Ask in English, Hindi, or Hinglish...');
    fireEvent.change(input, { target: { value: 'Very slow query' } });
    fireEvent.keyDown(input, { key: 'Enter' });

    await act(async () => {
      await vi.advanceTimersByTimeAsync(40001);
    });

    expect(
      screen.getByText('The response is taking longer than expected. Please try again.')
    ).toBeInTheDocument();
    expect(screen.queryByText(/Request timed out after/i)).not.toBeInTheDocument();
    // Must not auto-retry
    expect(global.fetch).toHaveBeenCalledTimes(1);
  });

  it('4, 5, 6 & empty/malformed. shows user-friendly messages without raw exceptions for HTTP 500, HTTP 429, network failure, and malformed JSON', async () => {
    const user = userEvent.setup();
    global.fetch = vi
      .fn()
      .mockResolvedValueOnce({
        ok: false,
        status: 500,
        statusText: 'Internal Server Error',
        text: async () => '{"detail":"Traceback stack overflow"}',
      })
      .mockResolvedValueOnce({
        ok: false,
        status: 429,
        statusText: 'Too Many Requests',
        text: async () => 'rate limit exceeded',
      })
      .mockRejectedValueOnce(new TypeError('Failed to fetch'))
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        headers: { get: () => 'application/json' },
        json: async () => {
          throw new SyntaxError('Unexpected end of JSON input');
        },
      })
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        headers: { get: () => 'application/json' },
        json: async () => ({ answer: '   ', sources: [] }),
      });

    render(<App />);
    const input = screen.getByPlaceholderText('Ask in English, Hindi, or Hinglish...');

    // 4. HTTP 500
    await user.type(input, 'Trigger 500');
    await user.keyboard('{Enter}');
    await waitFor(() => {
      expect(
        screen.getByText(
          "We're experiencing a temporary service issue. Please try again shortly."
        )
      ).toBeInTheDocument();
    });
    expect(screen.queryByText(/Traceback/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/HTTP 500/i)).not.toBeInTheDocument();

    // 5. HTTP 429
    await user.type(input, 'Trigger 429');
    await user.keyboard('{Enter}');
    await waitFor(() => {
      expect(
        screen.getByText(
          'Too many requests right now. Please wait a moment and try again.'
        )
      ).toBeInTheDocument();
    });

    // 6. Network failure
    await user.type(input, 'Trigger network error');
    await user.keyboard('{Enter}');
    await waitFor(() => {
      expect(
        screen.getByText('Unable to connect. Please check your internet connection.')
      ).toBeInTheDocument();
    });

    // Malformed JSON
    await user.type(input, 'Trigger malformed JSON');
    await user.keyboard('{Enter}');
    await waitFor(() => {
      expect(
        screen.getAllByText('We received an incomplete response. Please try again.').length
      ).toBeGreaterThanOrEqual(1);
    });

    // Empty/blank answer JSON
    await user.type(input, 'Trigger empty answer');
    await user.keyboard('{Enter}');
    await waitFor(() => {
      expect(
        screen.getAllByText('We received an incomplete response. Please try again.').length
      ).toBe(2);
    });
    expect(global.fetch).toHaveBeenCalledTimes(5);
  });

  it('7, 8 & 9. isolates New Chat: aborts old request cleanly, ignores late stale responses/citations/errors/session IDs, and preserves new loading state', async () => {
    const user = userEvent.setup();
    const requestSignals = [];
    let resolveFirstUnaborted;
    let resolveSecond;

    // Request 1 ignores AbortSignal to simulate an in-flight network promise finishing late,
    // while Request 2 represents the new conversation's active request.
    global.fetch = vi.fn((_url, options = {}) => {
      requestSignals.push(options.signal);
      if (requestSignals.length === 1) {
        return new Promise((resolve) => {
          resolveFirstUnaborted = resolve;
        });
      }
      return new Promise((resolve) => {
        resolveSecond = resolve;
      });
    });

    render(<App />);
    const input = screen.getByPlaceholderText('Ask in English, Hindi, or Hinglish...');

    // Start Request 1 in Chat A
    await user.type(input, 'Question in Chat A');
    await user.keyboard('{Enter}');
    expect(global.fetch).toHaveBeenCalledTimes(1);
    const chatASessionId = JSON.parse(global.fetch.mock.calls[0][1].body).session_id;
    expect(screen.getByLabelText('AUra is thinking')).toBeInTheDocument();

    // Start New Chat while Request 1 is still processing
    await user.click(screen.getByRole('button', { name: 'New Chat' }));

    // Scenario 7: Old request's AbortSignal is aborted, chat log cleared (Recent Questions stays), no cancellation error displayed
    const chatLog = screen.getByRole('log');
    expect(requestSignals[0].aborted).toBe(true);
    expect(within(chatLog).queryByText('Question in Chat A')).not.toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(screen.queryByLabelText('AUra is thinking')).not.toBeInTheDocument();

    // Start Request 2 in Chat B while Request 1 hasn't settled yet
    await user.type(input, 'Question in Chat B');
    await user.keyboard('{Enter}');
    expect(global.fetch).toHaveBeenCalledTimes(2);
    const chatBSessionId = JSON.parse(global.fetch.mock.calls[1][1].body).session_id;
    expect(chatBSessionId).not.toBe(chatASessionId);
    expect(screen.getByLabelText('AUra is thinking')).toBeInTheDocument();

    // Scenario 8 & 9: Old response from Chat A arrives late with stale text, citation, follow-ups, and old session ID
    await act(async () => {
      resolveFirstUnaborted({
        ok: true,
        status: 200,
        headers: { get: () => 'application/json' },
        json: async () => ({
          answer: 'STALE ANSWER FROM CHAT A',
          sources: [{ title: 'Stale Citation A', url: 'https://www.au.bank.in/stale-a' }],
          suggested_questions: ['Stale Followup A'],
          status: 'success',
          session_id: 'old_session_from_chat_a',
        }),
      });
    });

    // Old answer, citations, and suggestions MUST NOT appear in Chat B,
    // and old request cleanup MUST NOT turn off Chat B's loading indicator!
    expect(screen.queryByText('STALE ANSWER FROM CHAT A')).not.toBeInTheDocument();
    expect(screen.queryByText('Stale Citation A')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Stale Followup A' })).not.toBeInTheDocument();
    expect(screen.getByLabelText('AUra is thinking')).toBeInTheDocument();
    expect(window.sessionStorage.getItem('aura_assistant_session_id')).toBe(chatBSessionId);

    // Resolve Request 2 in Chat B
    await act(async () => {
      resolveSecond({
        ok: true,
        status: 200,
        headers: { get: () => 'application/json' },
        json: async () => ({
          answer: 'Fresh Answer for Chat B.',
          sources: [{ title: 'Fresh Source B', url: 'https://www.au.bank.in/fresh-b' }],
          suggested_questions: ['Followup B'],
          status: 'success',
          session_id: chatBSessionId,
        }),
      });
    });

    await waitFor(() => {
      expect(screen.getByText('Fresh Answer for Chat B.')).toBeInTheDocument();
    });
    expect(screen.queryByLabelText('AUra is thinking')).not.toBeInTheDocument();

    // Verify Turn 2 in Chat B still uses Chat B's session ID, NOT 'old_session_from_chat_a'
    global.fetch = vi.fn().mockResolvedValueOnce({
      ok: true,
      status: 200,
      headers: { get: () => 'application/json' },
      json: async () => ({
        answer: 'Follow-up response in Chat B.',
        sources: [],
        suggested_questions: [],
        status: 'success',
        session_id: chatBSessionId,
      }),
    });

    await user.click(screen.getByRole('button', { name: 'Followup B' }));
    await waitFor(() => {
      expect(global.fetch).toHaveBeenCalledTimes(1);
    });
    const nextTurnBody = JSON.parse(global.fetch.mock.calls[0][1].body);
    expect(nextTurnBody.session_id).toBe(chatBSessionId);
    expect(nextTurnBody.session_id).not.toBe('old_session_from_chat_a');
  });

  it('10. aborts active request cleanly on component unmount without errors', async () => {
    const user = userEvent.setup();
    let capturedSignal;
    let rejectUnmountedFetch;
    global.fetch = vi.fn((_url, options = {}) => {
      capturedSignal = options.signal;
      return new Promise((_resolve, reject) => {
        rejectUnmountedFetch = reject;
      });
    });

    const { unmount } = render(<App />);
    const input = screen.getByPlaceholderText('Ask in English, Hindi, or Hinglish...');
    await user.type(input, 'Unmount test question');
    await user.keyboard('{Enter}');

    expect(global.fetch).toHaveBeenCalledTimes(1);
    expect(capturedSignal.aborted).toBe(false);

    unmount();
    await act(async () => {
      await Promise.resolve();
    });

    expect(capturedSignal.aborted).toBe(true);

    // Reject late fetch after unmount to verify no unhandled errors
    await act(async () => {
      rejectUnmountedFetch(new DOMException('Aborted', 'AbortError'));
    });
  });

  it('11. prevents duplicate message submissions and verifies apiRequest forwards external AbortSignal & cleans up listeners', async () => {
    const user = userEvent.setup();
    let resolveInFlight;
    global.fetch = vi.fn(
      () =>
        new Promise((resolve) => {
          resolveInFlight = resolve;
        })
    );

    render(<App />);
    const input = screen.getByPlaceholderText('Ask in English, Hindi, or Hinglish...');
    await user.type(input, 'Single submit check');

    const sendBtn = screen.getByRole('button', { name: 'Send message' });
    fireEvent.click(sendBtn);
    fireEvent.click(sendBtn);
    fireEvent.keyDown(input, { key: 'Enter' });

    expect(global.fetch).toHaveBeenCalledTimes(1);
    expect(
      within(screen.getByRole('log')).getAllByText('Single submit check')
    ).toHaveLength(1);

    await act(async () => {
      resolveInFlight({
        ok: true,
        status: 200,
        headers: { get: () => 'application/json' },
        json: async () => ({
          answer: 'Single submit response.',
          sources: [],
          suggested_questions: [],
          status: 'success',
        }),
      });
    });

    // Direct apiRequest listener cleanup & intentional abort verification
    const externalController = new AbortController();
    const removeSpy = vi.spyOn(externalController.signal, 'removeEventListener');
    global.fetch = vi.fn().mockResolvedValueOnce({
      ok: true,
      status: 200,
      headers: { get: () => 'application/json' },
      json: async () => ({ answer: 'ok' }),
    });

    await apiRequest('/api/chat', {
      method: 'POST',
      body: { message: 'hello' },
      signal: externalController.signal,
    });
    expect(removeSpy).toHaveBeenCalledTimes(1);

    // Pre-aborted external signal throws ABORTED error immediately without calling fetch
    const preAborted = new AbortController();
    preAborted.abort();
    await expect(
      sendChatMessage({
        message: 'hello',
        sessionId: 's1',
        language: 'English',
        signal: preAborted.signal,
      })
    ).rejects.toMatchObject({ code: 'ABORTED', isAborted: true });
  });

  it('12. disables document attachment selection, drag-and-drop, clipboard file paste, and metadata forwarding', async () => {
    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      headers: { get: () => 'application/json' },
      json: async () => ({
        answer: 'Text-only response.',
        sources: [],
        suggested_questions: [],
        status: 'success',
      }),
    });

    const { container, unmount } = render(<App />);

    // No <input type="file"> should be rendered
    expect(container.querySelector('input[type="file"]')).toBeNull();

    // Attach button is disabled with clear tooltip & label
    const attachBtn = screen.getByRole('button', {
      name: 'Document uploads are currently unavailable.',
    });
    expect(attachBtn).toBeDisabled();
    expect(attachBtn).toHaveAttribute('title', 'Document uploads are currently unavailable.');

    // Drag-and-drop of a sensitive PDF is blocked and displays notice
    const input = screen.getByPlaceholderText('Ask in English, Hindi, or Hinglish...');
    const sampleFile = new File(['dummy aadhaar pdf'], 'aadhaar.pdf', {
      type: 'application/pdf',
    });
    fireEvent.drop(input, {
      dataTransfer: {
        files: [sampleFile],
        items: [{ kind: 'file', type: 'application/pdf', getAsFile: () => sampleFile }],
        types: ['Files'],
      },
    });
    expect(
      screen.getByText('Document uploads are currently unavailable.')
    ).toBeInTheDocument();
    unmount();

    // Clipboard file paste is also blocked independently on a fresh instance
    const pasteView = render(<App />);
    const pasteInput = pasteView.getByPlaceholderText(
      'Ask in English, Hindi, or Hinglish...'
    );
    fireEvent.paste(pasteInput, {
      clipboardData: {
        files: [sampleFile],
        items: [{ kind: 'file', type: 'application/pdf', getAsFile: () => sampleFile }],
      },
    });
    expect(
      screen.getByText('Document uploads are currently unavailable.')
    ).toBeInTheDocument();
    pasteView.unmount();

    // Even direct sendChatMessage calls strip any legacy attachment parameter
    await sendChatMessage({
      message: 'Savings rates?',
      sessionId: 'sess_123',
      language: 'English',
      attachment: { name: 'pan_card.pdf', size: 1024 },
    });
    const sentPayload = JSON.parse(global.fetch.mock.calls[0][1].body);
    expect(sentPayload).toEqual({
      message: 'Savings rates?',
      session_id: 'sess_123',
      language: 'English',
    });
    expect(sentPayload.attachment).toBeUndefined();
  });

  it('13 & 14. maintains multi-turn session context, official citations, and suggested follow-up pills', async () => {
    const user = userEvent.setup();
    global.fetch = vi
      .fn()
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        headers: { get: () => 'application/json' },
        json: async () => ({
          answer: 'AU Bank offers Regular and Senior Citizen Fixed Deposits.',
          sources: [
            { title: 'AU FD Official', url: 'https://www.au.bank.in/fixed-deposit' },
            { title: 'FD Interest Rates', url: 'https://www.au.bank.in/interest-rates' },
          ],
          suggested_questions: ['What is senior citizen additional rate?'],
          status: 'success',
          session_id: 'aura_multi_1',
        }),
      })
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        headers: { get: () => 'application/json' },
        json: async () => ({
          answer: 'Senior citizens earn an extra 0.50% p.a. on eligible FD tenures.',
          sources: [{ title: 'FD Interest Rates', url: 'https://www.au.bank.in/interest-rates' }],
          suggested_questions: [],
          status: 'success',
          session_id: 'aura_multi_1',
        }),
      });

    render(<App />);
    const input = screen.getByPlaceholderText('Ask in English, Hindi, or Hinglish...');
    await user.type(input, 'Tell me about AU Fixed Deposits');
    await user.keyboard('{Enter}');

    await waitFor(() => {
      expect(
        screen.getByText('AU Bank offers Regular and Senior Citizen Fixed Deposits.')
      ).toBeInTheDocument();
    });

    const citation = screen.getByRole('link', { name: /AU FD Official/i });
    expect(citation).toHaveAttribute('href', 'https://www.au.bank.in/fixed-deposit');
    expect(citation).toHaveAttribute('rel', 'noopener noreferrer');

    const followUpBtn = screen.getByRole('button', {
      name: 'What is senior citizen additional rate?',
    });
    await user.click(followUpBtn);

    await waitFor(() => {
      expect(
        screen.getByText('Senior citizens earn an extra 0.50% p.a. on eligible FD tenures.')
      ).toBeInTheDocument();
    });

    // Both Turn 1 and Turn 2 remain visible in the same conversation and share session_id
    expect(
      screen.getByText('AU Bank offers Regular and Senior Citizen Fixed Deposits.')
    ).toBeInTheDocument();
    expect(JSON.parse(global.fetch.mock.calls[1][1].body).session_id).toBe(
      'aura_multi_1'
    );
  });

  it('15. renders mobile-responsive navigation toggle and preserves composer controls on narrow viewports', async () => {
    const user = userEvent.setup();
    Object.defineProperty(window, 'innerWidth', {
      configurable: true,
      writable: true,
      value: 375,
    });
    window.dispatchEvent(new Event('resize'));

    const { container } = render(<App />);

    const menuToggle = screen.getByRole('button', { name: 'Toggle navigation sidebar' });
    expect(menuToggle).toBeInTheDocument();

    const sidebar = container.querySelector('aside.aura-sidebar');
    expect(sidebar).not.toHaveClass('aura-sidebar--open');

    await user.click(menuToggle);
    expect(sidebar).toHaveClass('aura-sidebar--open');

    // Clicking backdrop closes mobile drawer
    const backdrop = container.querySelector('.aura-sidebar-backdrop');
    await user.click(backdrop);
    expect(sidebar).not.toHaveClass('aura-sidebar--open');

    // Composer controls remain accessible
    expect(
      screen.getByPlaceholderText('Ask in English, Hindi, or Hinglish...')
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Send message' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Dictate question' })).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: 'Document uploads are currently unavailable.' })
    ).toBeDisabled();
  });
});
