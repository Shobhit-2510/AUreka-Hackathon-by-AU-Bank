import React from 'react';
import { describe, expect, it, vi } from 'vitest';
import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import App from '../App.jsx';
import RichTextRenderer from '../components/RichTextRenderer.jsx';
import { AuraVoiceClient } from '../services/voiceService.js';
import { registerAuraAssistant } from '../webcomponent/AuraAssistantElement.js';

describe('AUra Assistant - Rich Formatting, Modals, Preserved Voice Service & Web Component Props', () => {
  it('renders paragraphs, bold text, nested bullets, and tables safely', () => {
    const sampleMarkdown = [
      'Here are the **AU Savings** details:',
      '',
      '• **AU Value Savings Account**',
      '  - **Urban Branches:** ₹10,000 AMB',
      '  - **Core Branches:** ₹5,000 AMB',
      '',
      '| Variant | Balance |',
      '| --- | --- |',
      '| Value | ₹10,000 |',
      '| BSBDA | ₹0 |',
    ].join('\n');

    render(<RichTextRenderer content={sampleMarkdown} />);

    expect(screen.getByText('AU Savings')).toBeInTheDocument();
    expect(screen.getByText('AU Value Savings Account')).toBeInTheDocument();
    expect(screen.getByText(/Urban Branches:/)).toBeInTheDocument();
    expect(screen.getByRole('table')).toBeInTheDocument();
    expect(screen.getByText('BSBDA')).toBeInTheDocument();
    expect(screen.getByText('₹0')).toBeInTheDocument();
  });

  it('opens Search, in-app Demo Login, and in-app Open Account modals without external redirects', async () => {
    const user = userEvent.setup();
    render(<App />);

    // Search modal
    await user.click(screen.getByRole('button', { name: 'Search questions and messages' }));
    const searchDialog = screen.getByRole('dialog');
    expect(searchDialog).toBeInTheDocument();
    const searchInput = within(searchDialog).getByPlaceholderText('Search recent or suggested topics...');
    await user.type(searchInput, 'Service charges');
    expect(within(searchDialog).getByRole('button', { name: 'Service charges details' })).toBeInTheDocument();
    await user.click(within(searchDialog).getByRole('button', { name: 'Close dialog' }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();

    // In-app Demo Login modal (no external au.bank.in link, no password field, has validation, Close & Cancel)
    await user.click(screen.getByRole('button', { name: 'Login' }));
    const loginDialog = screen.getByRole('dialog');
    expect(within(loginDialog).getByText('AU Bank Customer Login')).toBeInTheDocument();
    expect(within(loginDialog).getByText(/Demo Login Preview/i)).toBeInTheDocument();
    expect(loginDialog.querySelector('a[href*="au.bank.in"]')).toBeNull();
    expect(loginDialog.querySelector('input[type="password"]')).toBeNull();

    // Validation on empty submit
    await user.click(within(loginDialog).getByRole('button', { name: 'Continue in Demo Mode' }));
    expect(within(loginDialog).getByRole('alert')).toHaveTextContent(
      'Please enter your display name (at least 2 characters).'
    );

    // Valid demo submit
    await user.type(within(loginDialog).getByLabelText('Full Name'), 'Riya Verma');
    await user.type(
      within(loginDialog).getByLabelText('Demo Customer ID or Email'),
      'DEMO-AU-2026'
    );
    await user.click(within(loginDialog).getByRole('button', { name: 'Continue in Demo Mode' }));
    expect(within(loginDialog).getByText(/Signed in as Riya Verma \(Demo Mode\)/i)).toBeInTheDocument();

    await user.click(within(loginDialog).getByRole('button', { name: 'Close' }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(screen.getByText('Demo: Riya Verma')).toBeInTheDocument();

    // Reopen Login modal -> Sign Out Demo -> Cancel closes modal
    await user.click(screen.getByRole('button', { name: /Demo login active for Riya Verma/i }));
    await user.click(screen.getByRole('button', { name: 'Sign Out Demo' }));
    await user.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Login' })).toBeInTheDocument();

    // In-app Open Account modal (no external au.bank.in link, verified categories, steps, Close)
    await user.click(screen.getByRole('button', { name: 'Open Account' }));
    const accountDialog = screen.getByRole('dialog');
    expect(within(accountDialog).getByText('Open an AU Bank Account')).toBeInTheDocument();
    expect(within(accountDialog).getByText(/Informational Demo Preview/i)).toBeInTheDocument();
    expect(within(accountDialog).getByText(/AU Value Savings Account/i)).toBeInTheDocument();
    expect(within(accountDialog).getByText(/AU BSBDA Savings Account/i)).toBeInTheDocument();
    expect(within(accountDialog).getByText(/Step-by-Step Overview/i)).toBeInTheDocument();
    expect(accountDialog.querySelector('a[href*="au.bank.in"]')).toBeNull();
    await user.click(within(accountDialog).getByRole('button', { name: 'Close' }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('handles WebRTC signaling failure cleanly in preserved AuraVoiceClient and cleans up tracks on disconnect', async () => {
    const mockTrack = { enabled: true, stop: vi.fn() };
    const mockStream = {
      getAudioTracks: () => [mockTrack],
      getTracks: () => [mockTrack],
    };

    const originalFetch = global.fetch;
    const originalRTCPeer = global.RTCPeerConnection;
    const originalMedia = navigator.mediaDevices;

    Object.defineProperty(navigator, 'mediaDevices', {
      configurable: true,
      value: { getUserMedia: vi.fn().mockResolvedValue(mockStream) },
    });

    global.RTCPeerConnection = class {
      addTrack() {}
      createDataChannel() {
        return { readyState: 'closed', close() {} };
      }
      async createOffer() {
        return { sdp: 'v=0', type: 'offer' };
      }
      async setLocalDescription() {}
      close() {}
    };

    global.fetch = vi.fn().mockRejectedValue(new TypeError('Failed to fetch'));
    const errorSpy = vi.spyOn(console, 'error').mockImplementation(() => {});

    const client = new AuraVoiceClient({
      protocol: 'webrtc',
      voiceWebRtcUrl: 'http://localhost:8000/api/voice/offer',
    });

    await client.requestMicrophone();
    await expect(client.connect()).rejects.toThrow(/Unable to connect to WebRTC voice endpoint/i);

    client.disconnect();
    expect(mockTrack.stop).toHaveBeenCalledTimes(1);
    expect(errorSpy).toHaveBeenCalledWith(
      expect.stringContaining('Voice Service Connection Failed:')
    );

    global.fetch = originalFetch;
    global.RTCPeerConnection = originalRTCPeer;
    Object.defineProperty(navigator, 'mediaDevices', {
      configurable: true,
      value: originalMedia,
    });
    errorSpy.mockRestore();
  });

  it('updates <aura-assistant> dynamically via attributes inside Shadow DOM', async () => {
    registerAuraAssistant('aura-assistant');

    const el = document.createElement('aura-assistant');
    await act(async () => {
      document.body.appendChild(el);
    });

    try {
      await waitFor(() => {
        expect(el.shadowRoot.querySelector('.aura-shell').textContent).toContain(
          'AUra Assistant'
        );
      });

      await act(async () => {
        el.setAttribute('brand-title', 'AUra Embedded Custom');
        el.setAttribute('theme', 'dark');
      });

      await waitFor(() => {
        const shell = el.shadowRoot.querySelector('.aura-shell');
        expect(shell.textContent).toContain('AUra Embedded Custom');
        expect(shell).toHaveAttribute('data-theme', 'dark');
      });
    } finally {
      await act(async () => {
        el.remove();
      });
    }
  });
});
