import type { AuraLanguage } from './index.d.ts';

export interface VoiceClientOptions {
  apiUrl?: string;
  protocol?: 'websocket' | 'webrtc';
  voiceWsUrl?: string;
  voiceWebRtcUrl?: string;
  language?: AuraLanguage;
  sessionId?: string;
}

export declare class AuraVoiceClient {
  constructor(options?: VoiceClientOptions);
  requestMicrophone(): Promise<MediaStream>;
  connect(): Promise<void>;
  setMuted(muted: boolean): void;
  setPaused(paused: boolean): void;
  setLanguage(language: AuraLanguage): void;
  interruptPlayback(): void;
  disconnect(): void;
}

export declare function useVoice(options?: VoiceClientOptions): Record<string, unknown>;
