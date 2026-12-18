import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import App from '../App.jsx';
import { MOCK_SAMPLE_RESPONSES } from '../services/mockData.js';

describe('AUra Assistant - Full-Page Layout, Text Chat & FastAPI Error Handling', () => {
  const originalFetch = global.fetch;

  beforeEach(() => {
    window.localStorage.clear();
    window.sessionStorage.clear();
    vi.spyOn(console, 'error').mockImplementation(() => {});
  });

  afterEach(() => {
    global.fetch = originalFetch;
    vi.restoreAllMocks();
  });

  it('renders full-page AU Bank layout without Personal, Business, SME, NRI links or Live Voice Call', () => {
    render(<App />);

    expect(screen.getByText('AU Bank')).toBeInTheDocument();
    expect(screen.getByText('AUra Assistant')).toBeInTheDocument();
    expect(screen.getByText('Your AI Banking Discovery Assistant')).toBeInTheDocument();
    expect(screen.getByText('Source-Grounded')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Login' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Open Account' })).toBeInTheDocument();

    expect(screen.queryByText(/^Personal$/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/^Business$/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/^SME$/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/^NRI$/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Live Voice Call/i)).not.toBeInTheDocument();

    expect(screen.getByText('New Chat')).toBeInTheDocument();
    expect(screen.getByText('Recent Questions')).toBeInTheDocument();
    expect(screen.getByText('Suggested Questions')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Dictate question' })).toBeInTheDocument();
  });

  it('displays API connection error with Retry and preserves question when backend is unavailable', async () => {
    const user = userEvent.setup();
    global.fetch = vi.fn().mockRejectedValue(new TypeError('Failed to fetch'));

    render(<App />);

    const input = screen.getByPlaceholderText('Ask in English, Hindi, or Hinglish...');
    await user.type(input, 'What is the minimum balance for a savings account?');
    await user.keyboard('{Enter}');

    await waitFor(() => {
      expect(
        screen.getByText('Unable to connect. Please check your internet connection.')
      ).toBeInTheDocument();
    });

    expect(screen.queryByText(/Failed to fetch/i)).not.toBeInTheDocument();

    const questionOccurrences = screen.getAllByText(
      'What is the minimum balance for a savings account?'
    );
    expect(questionOccurrences.length).toBeGreaterThanOrEqual(1);

    expect(console.error).toHaveBeenCalledWith(
      expect.stringContaining('API Request Failed: Failed to fetch')
    );

    expect(screen.queryByText(/₹10,000/)).not.toBeInTheDocument();

    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      headers: { get: () => 'application/json' },
      json: async () => MOCK_SAMPLE_RESPONSES.savingsBalance,
    });

    await user.click(screen.getByRole('button', { name: /Retry/i }));

    await waitFor(() => {
      expect(screen.getByText(/AU Value Savings Account/)).toBeInTheDocument();
    });

    const citationLink = screen.getByRole('link', { name: /AU Bank – Savings Account/i });
    expect(citationLink).toHaveAttribute('href', 'https://www.au.bank.in/');
    expect(citationLink).toHaveAttribute('rel', 'noopener noreferrer');

    expect(screen.getByRole('button', { name: 'Account variants' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Service charges' })).toBeInTheDocument();
  });

  it('supports Shift+Enter newline without submitting and disables empty submit', async () => {
    const user = userEvent.setup();
    global.fetch = vi.fn();

    render(<App />);

    const sendBtn = screen.getByRole('button', { name: 'Send message' });
    expect(sendBtn).toBeDisabled();

    const input = screen.getByPlaceholderText('Ask in English, Hindi, or Hinglish...');
    await user.type(input, 'Line 1');
    fireEvent.keyDown(input, { key: 'Enter', shiftKey: true });

    expect(global.fetch).not.toHaveBeenCalled();
    expect(sendBtn).not.toBeDisabled();
  });

  it('sends selected language in API payload and supports New Chat reset', async () => {
    const user = userEvent.setup();
    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      headers: { get: () => 'application/json' },
      json: async () => ({
        answer:
          '| Account | Minimum Balance |\n| --- | --- |\n| AU Value | ₹10,000 |',
        sources: [{ title: 'AU Official', url: 'https://www.au.bank.in/' }],
        suggested_questions: ['Compare accounts'],
        status: 'success',
      }),
    });

    render(<App />);

    await user.click(screen.getByRole('button', { name: 'Select conversation language' }));
    await user.click(screen.getByRole('option', { name: /^Hindi\s/i }));

    await user.click(screen.getAllByText('सेविंग्स अकाउंट के प्रकार क्या हैं?')[0]);

    await waitFor(() => {
      expect(global.fetch).toHaveBeenCalledTimes(1);
    });

    const [, fetchOptions] = global.fetch.mock.calls[0];
    const parsedBody = JSON.parse(fetchOptions.body);
    expect(parsedBody.language).toBe('Hindi');
    expect(parsedBody.message).toBe('सेविंग्स अकाउंट के प्रकार क्या हैं?');

    await waitFor(() => {
      expect(screen.getByRole('table')).toBeInTheDocument();
      expect(screen.getByText('AU Value')).toBeInTheDocument();
    });

    const likeBtn = screen.getByRole('button', { name: 'Like response' });
    await user.click(likeBtn);
    expect(likeBtn).toHaveAttribute('aria-pressed', 'true');

    await user.click(screen.getByRole('button', { name: /नई चैट/i }));
    expect(screen.queryByRole('table')).not.toBeInTheDocument();
  });
});
