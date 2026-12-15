import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import OnboardingApp, {
  ONBOARDING_STEPS,
  resolveStepFromHash,
} from '../OnboardingApp.jsx';

describe('AUra Onboarding Experience (4-Screen Flow into Existing Chatbot)', () => {
  const originalFetch = global.fetch;
  const originalSpeechRecognition = window.SpeechRecognition;

  beforeEach(() => {
    window.location.hash = '';
    window.localStorage.clear();
    window.sessionStorage.clear();
    vi.spyOn(console, 'error').mockImplementation(() => {});
  });

  afterEach(() => {
    window.location.hash = '';
    global.fetch = originalFetch;
    window.SpeechRecognition = originalSpeechRecognition;
    vi.restoreAllMocks();
  });

  it('renders Screen 1 (Welcome Page) initially with required copy, speech bubble, hero image, and Get Started CTA', () => {
    render(<OnboardingApp />);

    expect(
      screen.getByRole('heading', { name: /Hello!\s*I'm\s*AUra/i })
    ).toBeInTheDocument();
    expect(screen.getByText('Your Banking Companion.')).toBeInTheDocument();
    expect(
      screen.getByText(
        'Your friendly guide for all banking products, services, and information.'
      )
    ).toBeInTheDocument();
    expect(screen.getByText(/Welcome to\s*AUra Bot/i)).toBeInTheDocument();
    expect(
      screen.getByRole('img', {
        name: /Person typing on a laptop with a glowing blue holographic AUra AI robot/i,
      })
    ).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: /Get Started/i })
    ).toBeInTheDocument();
  });

  it('navigates across all 4 screens via Get Started, Next, Back, and logo click', async () => {
    const user = userEvent.setup();
    render(<OnboardingApp />);

    // Screen 1 -> Screen 2 (Feature Discovery)
    await user.click(screen.getByRole('button', { name: /Get Started/i }));
    expect(
      screen.getByRole('heading', { name: 'Explore What AUra Can Do' })
    ).toBeInTheDocument();
    expect(
      screen.getByText('Powerful features to make your banking journey simpler and faster.')
    ).toBeInTheDocument();
    expect(screen.getByText('Smart Banking Search')).toBeInTheDocument();
    expect(screen.getByText('Ask Questions')).toBeInTheDocument();
    expect(screen.getByText('Voice Input')).toBeInTheDocument();
    expect(screen.getByText('Multilingual Support')).toBeInTheDocument();
    expect(screen.getByText('Verified Information')).toBeInTheDocument();
    expect(screen.getByText('Follow-up Questions')).toBeInTheDocument();
    expect(window.location.hash).toBe('#/features');

    // Screen 2 -> Back -> Screen 1
    await user.click(screen.getByRole('button', { name: /Back/i }));
    expect(
      screen.getByRole('heading', { name: /Hello!\s*I'm\s*AUra/i })
    ).toBeInTheDocument();
    expect(window.location.hash).toBe('#/welcome');

    // Screen 1 -> Screen 2 -> Screen 3 (How AUra Works)
    await user.click(screen.getByRole('button', { name: /Get Started/i }));
    await user.click(screen.getByRole('button', { name: /Next/i }));
    expect(
      screen.getByRole('heading', { name: 'How AUra Works' })
    ).toBeInTheDocument();
    expect(
      screen.getByText('Get the information you need in just three simple steps.')
    ).toBeInTheDocument();
    expect(screen.getByText('Ask Your Question')).toBeInTheDocument();
    expect(screen.getByText('AUra Searches')).toBeInTheDocument();
    expect(screen.getByText('Get a Clear Answer')).toBeInTheDocument();
    expect(screen.getByText('Try These Example Questions')).toBeInTheDocument();
    expect(window.location.hash).toBe('#/how-it-works');

    // Screen 3 -> Back -> Screen 2 -> Next -> Screen 3 -> Next -> Screen 4 (Existing Chatbot)
    await user.click(screen.getByRole('button', { name: /Back/i }));
    expect(
      screen.getByRole('heading', { name: 'Explore What AUra Can Do' })
    ).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /Next/i }));
    await user.click(screen.getByRole('button', { name: /Next/i }));

    expect(screen.getByText('AU Bank')).toBeInTheDocument();
    expect(screen.getByText('AUra Assistant')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Dictate question' })).toBeInTheDocument();
    expect(window.location.hash).toBe('#/chat');

    // Clicking AU Bank logo on Screen 4 returns to Screen 1 (Welcome)
    await user.click(
      screen.getByRole('button', { name: 'AU Bank AUra Assistant Home' })
    );
    expect(
      screen.getByRole('heading', { name: /Hello!\s*I'm\s*AUra/i })
    ).toBeInTheDocument();
    expect(window.location.hash).toBe('#/welcome');
  });

  it('opens existing chatbot with clicked example question once (even under StrictMode) and preserves voice + Enter submission', async () => {
    const user = userEvent.setup();
    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      headers: { get: () => 'application/json' },
      json: async () => ({
        answer: 'AU Bank offers Value, Royale, Digital, and BSBDA savings accounts.',
        sources: [{ title: 'AU Savings', url: 'https://www.au.bank.in/' }],
        suggested_questions: ['What is the minimum balance?'],
        status: 'success',
      }),
    });

    window.SpeechRecognition = class {
      start() {
        this.onresult?.({
          results: [[{ transcript: 'Tell me about fixed deposit rates' }]],
        });
        this.onend?.();
      }
      stop() {}
      abort() {}
    };

    render(
      <React.StrictMode>
        <OnboardingApp />
      </React.StrictMode>
    );

    await user.click(screen.getByRole('button', { name: /Get Started/i }));
    await user.click(screen.getByRole('button', { name: /Next/i }));

    const exampleQuestion = 'What savings accounts are available?';
    await user.click(screen.getByRole('button', { name: exampleQuestion }));

    await waitFor(() => {
      expect(global.fetch).toHaveBeenCalledTimes(1);
    });
    expect(JSON.parse(global.fetch.mock.calls[0][1].body).message).toBe(
      exampleQuestion
    );
    await waitFor(() => {
      expect(
        screen.getByText(
          'AU Bank offers Value, Royale, Digital, and BSBDA savings accounts.'
        )
      ).toBeInTheDocument();
    });

    // Verify Speech-to-Text + immediate Enter submission still works inside Screen 4
    await user.click(screen.getByRole('button', { name: 'Dictate question' }));
    await user.keyboard('{Enter}');

    await waitFor(() => {
      expect(global.fetch).toHaveBeenCalledTimes(2);
    });
    expect(JSON.parse(global.fetch.mock.calls[1][1].body).message).toBe(
      'Tell me about fixed deposit rates'
    );
  });

  it('handles top navigation links, FAQ modal questions, hash refresh recovery, and logo click from onboarding screens', async () => {
    const user = userEvent.setup();
    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      headers: { get: () => 'application/json' },
      json: async () => ({
        answer: 'You need Aadhaar, PAN, and KYC proof.',
        sources: [],
        suggested_questions: [],
        status: 'success',
      }),
    });

    // Simulate browser refresh on Screen 3 (#/how-it-works)
    window.location.hash = '#/how-it-works';
    render(<OnboardingApp />);
    expect(
      screen.getByRole('heading', { name: 'How AUra Works' })
    ).toBeInTheDocument();

    // Top nav switches cleanly to Features, then opens FAQs modal
    await user.click(screen.getByRole('button', { name: 'Features' }));
    expect(
      screen.getByRole('heading', { name: 'Explore What AUra Can Do' })
    ).toBeInTheDocument();

    // Logo click on Screen 2 returns to Screen 1
    await user.click(
      screen.getByRole('button', { name: 'AU Small Finance Bank Home' })
    );
    expect(
      screen.getByRole('heading', { name: /Hello!\s*I'm\s*AUra/i })
    ).toBeInTheDocument();

    // Navigate to Features and open FAQs -> click FAQ item -> launches existing chatbot
    await user.click(screen.getByRole('button', { name: /Get Started/i }));
    await user.click(screen.getByRole('button', { name: 'FAQs' }));
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    await user.click(
      screen.getByRole('button', {
        name: /What documents are required to open an account\?/i,
      })
    );

    await waitFor(() => {
      expect(global.fetch).toHaveBeenCalledTimes(1);
    });
    expect(JSON.parse(global.fetch.mock.calls[0][1].body).message).toBe(
      'What documents are required to open an account?'
    );
  });

  it('routes all 6 feature cards directly to the corresponding existing chatbot functionality', async () => {
    const user = userEvent.setup();
    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      headers: { get: () => 'application/json' },
      json: async () => ({
        answer: 'AU Value Savings details.',
        sources: [{ title: 'AU Official', url: 'https://www.au.bank.in/' }],
        suggested_questions: ['Compare variants'],
        status: 'success',
      }),
    });

    // A. Smart Banking Search -> opens Search modal inside chatbot & lets user search/ask
    window.location.hash = '#/features';
    const { unmount } = render(<OnboardingApp />);
    await user.click(screen.getByRole('button', { name: /Smart Banking Search/i }));
    const searchDialog = screen.getByRole('dialog');
    expect(within(searchDialog).getByText('Smart Banking Search')).toBeInTheDocument();
    const searchInput = within(searchDialog).getByPlaceholderText(
      'Search recent or suggested topics...'
    );
    await user.type(searchInput, 'Fixed Deposit');
    await user.click(
      within(searchDialog).getByRole('button', { name: /What are the benefits of a fixed deposit\?/i })
    );
    await waitFor(() => {
      expect(global.fetch).toHaveBeenCalledTimes(1);
    });
    expect(JSON.parse(global.fetch.mock.calls[0][1].body).message).toBe(
      'What are the benefits of a fixed deposit?'
    );
    unmount();

    // B. Ask Questions -> navigates to chatbot and focuses message input for typing & Enter submit
    window.location.hash = '#/features';
    const askRender = render(<OnboardingApp />);
    await user.click(screen.getByRole('button', { name: /Ask Questions/i }));
    const askInput = screen.getByPlaceholderText('Ask in English, Hindi, or Hinglish...');
    expect(askInput).toHaveFocus();
    await user.keyboard('Minimum balance?{Enter}');
    await waitFor(() => {
      expect(global.fetch).toHaveBeenCalledTimes(2);
    });
    askRender.unmount();

    // C. Voice Input -> activates SpeechRecognition when supported, or shows clear permission error when denied
    let voiceActivated = 0;
    window.SpeechRecognition = class {
      start() {
        voiceActivated += 1;
        this.onresult?.({
          results: [[{ transcript: 'Savings account charges' }]],
        });
        this.onend?.();
      }
      stop() {}
      abort() {}
    };
    window.location.hash = '#/features';
    const voiceRender = render(
      <React.StrictMode>
        <OnboardingApp />
      </React.StrictMode>
    );
    await user.click(screen.getByRole('button', { name: /Voice Input/i }));
    await waitFor(() => {
      expect(voiceActivated).toBe(1);
    });
    const voiceInput = screen.getByPlaceholderText('Ask in English, Hindi, or Hinglish...');
    expect(voiceInput).toHaveValue('Savings account charges');
    expect(voiceInput).toHaveFocus();
    voiceRender.unmount();

    // C2. Voice Input with denied microphone permission -> shows clear permission message
    window.SpeechRecognition = class {
      start() {
        this.onerror?.({ error: 'not-allowed' });
      }
      stop() {}
      abort() {}
    };
    window.location.hash = '#/features';
    const deniedRender = render(<OnboardingApp />);
    await user.click(screen.getByRole('button', { name: /Voice Input/i }));
    await waitFor(() => {
      expect(
        screen.getByText(/Microphone permission is required for voice input/i)
      ).toBeInTheDocument();
    });
    deniedRender.unmount();

    // D. Multilingual Support -> opens language selector and allows choosing Hindi/Hinglish/English
    window.location.hash = '#/features';
    const langRender = render(<OnboardingApp />);
    await user.click(screen.getByRole('button', { name: /Multilingual Support/i }));
    expect(screen.getByRole('listbox', { name: 'Supported languages' })).toBeInTheDocument();
    await user.click(screen.getByRole('option', { name: /^Hinglish\s/i }));
    expect(
      screen.getByText(/AUra Assistant mein aapka swagat hai/i)
    ).toBeInTheDocument();
    langRender.unmount();

    // E. Verified Information -> navigates to chatbot with source-grounded explanation and preserves citations
    window.location.hash = '#/features';
    const verifiedRender = render(<OnboardingApp />);
    await user.click(screen.getByRole('button', { name: /Verified Information/i }));
    expect(
      screen.getByText(/AUra provides source-grounded answers with official AU Bank citation links/i)
    ).toBeInTheDocument();
    await user.click(screen.getAllByText('What are the savings account types?')[0]);
    await waitFor(() => {
      expect(screen.getByRole('link', { name: /AU Official/i })).toBeInTheDocument();
    });
    verifiedRender.unmount();

    // F. Follow-up Questions -> navigates to chatbot with follow-up explanation and preserves follow-up pills
    window.location.hash = '#/features';
    const followRender = render(<OnboardingApp />);
    await user.click(screen.getByRole('button', { name: /Follow-up Questions/i }));
    expect(
      screen.getByText(/Continue any conversation naturally by clicking related follow-up question pills/i)
    ).toBeInTheDocument();
    await user.click(screen.getAllByText('What are the savings account types?')[0]);
    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Compare variants' })).toBeInTheDocument();
    });
    followRender.unmount();
  });

  it('safely resolves valid and invalid hashes for browser refresh resilience', () => {
    expect(resolveStepFromHash('')).toBe(ONBOARDING_STEPS.WELCOME);
    expect(resolveStepFromHash('#/welcome')).toBe(ONBOARDING_STEPS.WELCOME);
    expect(resolveStepFromHash('#/features')).toBe(ONBOARDING_STEPS.FEATURES);
    expect(resolveStepFromHash('#/how-it-works')).toBe(
      ONBOARDING_STEPS.HOW_IT_WORKS
    );
    expect(resolveStepFromHash('#/chat')).toBe(ONBOARDING_STEPS.CHAT);
    expect(resolveStepFromHash('#/unknown-route')).toBe(
      ONBOARDING_STEPS.WELCOME
    );
  });
});
