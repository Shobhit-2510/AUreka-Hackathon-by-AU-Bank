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

  it('opens Search, Login, and Open Account modals from the Top Navbar', async () => {
    const user = userEvent.setup();
    render(<App />);

    await user.click(screen.getByRole('button', { name: 'Search questions and messages' }));
    const dialog = screen.getByRole('dialog');
    expect(dialog).toBeInTheDocument();
    const searchInput = within(dialog).getByPlaceholderText('Search recent or suggested topics...');
    await user.type(searchInput, 'Service charges');
    expect(within(dialog).getByRole('button', { name: 'Service charges details' })).toBeInTheDocument();
    await user.click(within(dialog).getByRole('button', { name: 'Close dialog' }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Login' }));
    expect(screen.getByText('AU Bank Customer Login')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Close' }));

    await user.click(screen.getByRole('button', { name: 'Open Account' }));
    expect(screen.getByText('Open an AU Bank Account')).toBeInTheDocument();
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
