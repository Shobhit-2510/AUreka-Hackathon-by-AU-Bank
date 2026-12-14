import { resolveApiConfig } from './api.js';

/**
 * Real-time Voice Service supporting WebSocket or WebRTC backend protocols.
 * Handles microphone capture via getUserMedia, Web Audio API level analysis,
 * audio stream playback with interruption support, and full resource cleanup.
 */
export class AuraVoiceClient {
  constructor(options = {}) {
    this.config = resolveApiConfig(options);
    this.protocol = options.protocol || this.config.voiceProtocol || 'websocket';
    this.wsUrl = options.voiceWsUrl || this.config.voiceWsUrl;
    this.webRtcUrl = options.voiceWebRtcUrl || this.config.voiceWebRtcUrl;
    this.language = options.language || 'English';
    this.sessionId = options.sessionId || '';

    this.onStateChange = options.onStateChange || (() => {});
    this.onTranscript = options.onTranscript || (() => {});
    this.onAudioLevel = options.onAudioLevel || (() => {});
    this.onError = options.onError || (() => {});

    this.mediaStream = null;
    this.audioContext = null;
    this.analyser = null;
    this.scriptProcessor = null;
    this.silentGainNode = null;
    this.sourceNode = null;
    this.levelTimer = null;

    this.ws = null;
    this._wsHasOpened = false;
    this.peerConnection = null;
    this.dataChannel = null;
    this.remoteAudioElement = null;

    this.activePlaybackSources = new Set();
    this.nextPlayTime = 0;
    this.isMuted = false;
    this.isPaused = false;
    this.isDestroyed = false;
  }

  /**
   * Requests microphone access via navigator.mediaDevices.getUserMedia.
   */
  async requestMicrophone() {
    if (
      typeof navigator === 'undefined' ||
      !navigator.mediaDevices ||
      typeof navigator.mediaDevices.getUserMedia !== 'function'
    ) {
      throw new Error(
        'Microphone access is not supported in this browser or non-HTTPS context.'
      );
    }

    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
        video: false,
      });
    } catch (err) {
      if (err?.name === 'NotAllowedError' || err?.name === 'PermissionDeniedError') {
        throw new Error(
          'Microphone permission was denied. Please allow microphone access to start a Live Voice Call.'
        );
      }
      if (err?.name === 'NotFoundError' || err?.name === 'DevicesNotFoundError') {
        throw new Error('No microphone device was detected on your system.');
      }
      if (err?.name === 'NotReadableError' || err?.name === 'TrackStartError') {
        throw new Error(
          'Microphone is currently busy or unavailable in another application.'
        );
      }
      throw new Error(err?.message || 'Unable to access microphone.');
    }

    // Stop newly acquired tracks immediately if the user ended the call while prompt was open
    if (this.isDestroyed) {
      stream.getTracks().forEach((track) => {
        try {
          track.stop();
        } catch {
          // ignore
        }
      });
      throw new Error('Voice call ended before microphone setup completed.');
    }

    const audioTracks = typeof stream.getAudioTracks === 'function' ? stream.getAudioTracks() : [];
    if (audioTracks.length === 0) {
      stream.getTracks().forEach((track) => {
        try {
          track.stop();
        } catch {
          // ignore
        }
      });
      throw new Error('No active audio input track was returned by the microphone.');
    }

    this.mediaStream = stream;
    this._setupAudioAnalyser();
    return this.mediaStream;
  }

  _setupAudioAnalyser() {
    const AudioCtx =
      typeof window !== 'undefined' &&
      (window.AudioContext || window.webkitAudioContext);
    if (!AudioCtx || !this.mediaStream) return;

    try {
      this.audioContext = new AudioCtx();
      if (this.audioContext.state === 'suspended' && typeof this.audioContext.resume === 'function') {
        this.audioContext.resume().catch(() => {});
      }
      this.sourceNode = this.audioContext.createMediaStreamSource(this.mediaStream);
      this.analyser = this.audioContext.createAnalyser();
      this.analyser.fftSize = 64;
      this.sourceNode.connect(this.analyser);

      const dataArray = new Uint8Array(this.analyser.frequencyBinCount);
      this.levelTimer = setInterval(() => {
        if (this.isDestroyed || !this.analyser) return;
        if (this.isMuted || this.isPaused) {
          this.onAudioLevel(0);
          return;
        }
        this.analyser.getByteFrequencyData(dataArray);
        let sum = 0;
        for (let i = 0; i < dataArray.length; i += 1) {
          sum += dataArray[i];
        }
        const normalized = Math.min(1, sum / (dataArray.length * 140));
        this.onAudioLevel(normalized);
      }, 80);
    } catch {
      // Non-fatal: audio level visualization degrades gracefully if AudioContext cannot start
    }
  }

  /**
   * Connects to the real-time voice backend after microphone permission succeeds.
   */
  async connect() {
    if (this.isDestroyed) return;
    this.onStateChange({ connection: 'connecting', activity: 'connecting' });

    if (this.protocol === 'webrtc') {
      await this._connectWebRTC();
    } else {
      await this._connectWebSocket();
    }
  }

  _connectWebSocket() {
    return new Promise((resolve, reject) => {
      if (typeof WebSocket === 'undefined') {
        reject(new Error('WebSocket API is unavailable in this environment.'));
        return;
      }

      let settled = false;
      this._wsHasOpened = false;
      let ws;
      try {
        ws = new WebSocket(this.wsUrl);
      } catch (err) {
        const msg = `Voice service unavailable. Invalid or blocked WebSocket endpoint (${this.wsUrl}): ${
          err?.message || 'Connection failed'
        }`;
        console.error(`Voice Service Connection Failed: ${msg}`);
        reject(new Error(msg));
        return;
      }

      ws.binaryType = 'arraybuffer';
      this.ws = ws;

      const connectTimeout = setTimeout(() => {
        if (!settled) {
          settled = true;
          try {
            ws.close();
          } catch {
            // ignore
          }
          const msg = `Voice service unavailable. Connection timed out (${this.wsUrl})`;
          console.error(`Voice Service Connection Failed: ${msg}`);
          reject(new Error(msg));
        }
      }, 6000);

      ws.onopen = () => {
        clearTimeout(connectTimeout);
        if (this.isDestroyed) {
          ws.close();
          return;
        }
        settled = true;
        this._wsHasOpened = true;

        ws.send(
          JSON.stringify({
            type: 'session.start',
            session_id: this.sessionId,
            language: this.language,
          })
        );

        this._startWebSocketMicStreaming();
        this.onStateChange({ connection: 'connected', activity: 'listening' });
        resolve();
      };

      ws.onmessage = async (event) => {
        if (this.isDestroyed || this.isPaused) return;

        if (event.data instanceof ArrayBuffer) {
          await this._playAudioBuffer(event.data);
          return;
        }

        if (typeof event.data === 'string') {
          try {
            const payload = JSON.parse(event.data);
            await this._handleServerSignal(payload);
          } catch {
            // Ignore malformed non-JSON control messages
          }
        }
      };

      ws.onerror = () => {
        clearTimeout(connectTimeout);
        if (this.isDestroyed) return;
        const msg = `Voice service unavailable. Unable to connect to real-time voice server at ${this.wsUrl}`;
        console.error(`Voice Service Connection Failed: ${msg}`);
        if (!settled) {
          settled = true;
          reject(new Error(msg));
        } else {
          this.onError(msg);
        }
      };

      ws.onclose = () => {
        clearTimeout(connectTimeout);
        if (this.isDestroyed) return;
        if (!settled) {
          settled = true;
          const msg = `Voice service unavailable. Unable to connect to real-time voice server at ${this.wsUrl}`;
          console.error(`Voice Service Connection Failed: ${msg}`);
          reject(new Error(msg));
        } else if (this._wsHasOpened) {
          this.onStateChange({ connection: 'disconnected', activity: 'idle' });
        }
      };
    });
  }

  _startWebSocketMicStreaming() {
    if (!this.audioContext || !this.sourceNode || !this.ws) return;
    if (typeof this.audioContext.createScriptProcessor !== 'function') return;

    try {
      this.scriptProcessor = this.audioContext.createScriptProcessor(4096, 1, 1);
      this.sourceNode.connect(this.scriptProcessor);

      // Route through a zero-gain node so Chrome runs onaudioprocess without speaker echo
      if (typeof this.audioContext.createGain === 'function') {
        this.silentGainNode = this.audioContext.createGain();
        this.silentGainNode.gain.value = 0;
        this.scriptProcessor.connect(this.silentGainNode);
        this.silentGainNode.connect(this.audioContext.destination);
      } else {
        this.scriptProcessor.connect(this.audioContext.destination);
      }

      this.scriptProcessor.onaudioprocess = (event) => {
        if (
          this.isDestroyed ||
          this.isMuted ||
          this.isPaused ||
          !this.ws ||
          this.ws.readyState !== WebSocket.OPEN
        ) {
          return;
        }
        const float32 = event.inputBuffer.getChannelData(0);
        const int16 = new Int16Array(float32.length);
        for (let i = 0; i < float32.length; i += 1) {
          const sample = Math.max(-1, Math.min(1, float32[i]));
          int16[i] = sample < 0 ? sample * 0x8000 : sample * 0x7fff;
        }
        this.ws.send(int16.buffer);
      };
    } catch {
      // Streaming processor optional if browser restricts AudioWorklet/ScriptProcessor
    }
  }

  async _connectWebRTC() {
    if (typeof RTCPeerConnection === 'undefined') {
      throw new Error('WebRTC is not supported in this browser.');
    }

    const pc = new RTCPeerConnection();
    this.peerConnection = pc;

    if (this.mediaStream) {
      this.mediaStream.getTracks().forEach((track) => {
        pc.addTrack(track, this.mediaStream);
      });
    }

    this.dataChannel = pc.createDataChannel('aura-voice-events');
    this.dataChannel.onmessage = async (event) => {
      try {
        const payload = JSON.parse(event.data);
        await this._handleServerSignal(payload);
      } catch {
        // ignore non-json message
      }
    };

    pc.ontrack = (event) => {
      if (this.isDestroyed) return;
      const [remoteStream] = event.streams;
      if (remoteStream && typeof Audio !== 'undefined') {
        this.remoteAudioElement = new Audio();
        this.remoteAudioElement.srcObject = remoteStream;
        this.remoteAudioElement.play().catch(() => {});
        this.onStateChange({ connection: 'connected', activity: 'speaking' });
      }
    };

    const offer = await pc.createOffer();
    await pc.setLocalDescription(offer);

    try {
      const response = await fetch(this.webRtcUrl, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          sdp: offer.sdp,
          type: offer.type,
          session_id: this.sessionId,
          language: this.language,
        }),
      });

      if (!response.ok) {
        throw new Error(`HTTP ${response.status} from WebRTC signaling endpoint`);
      }

      const answer = await response.json();
      await pc.setRemoteDescription(new RTCSessionDescription(answer));
      this.onStateChange({ connection: 'connected', activity: 'listening' });
    } catch (err) {
      const msg = `Unable to connect to WebRTC voice endpoint (${this.webRtcUrl}): ${
        err?.message || 'Failed to fetch'
      }`;
      console.error(`Voice Service Connection Failed: ${msg}`);
      throw new Error(msg);
    }
  }

  async _handleServerSignal(payload) {
    if (!payload || typeof payload !== 'object') return;

    if (payload.type === 'transcript' && payload.text) {
      this.onTranscript({
        speaker: payload.speaker || 'assistant',
        text: payload.text,
      });
    }

    if (payload.type === 'state' && payload.state) {
      this.onStateChange({
        connection: 'connected',
        activity: payload.state,
      });
    }

    if (payload.type === 'audio' && payload.audio_base64) {
      const binary = atob(payload.audio_base64);
      const bytes = new Uint8Array(binary.length);
      for (let i = 0; i < binary.length; i += 1) {
        bytes[i] = binary.charCodeAt(i);
      }
      await this._playAudioBuffer(bytes.buffer);
    }

    if (payload.type === 'error') {
      this.onError(payload.message || 'Voice backend error occurred.');
    }
  }

  async _playAudioBuffer(arrayBuffer) {
    if (!this.audioContext || this.isDestroyed || this.isPaused) return;
    try {
      const decoded = await this.audioContext.decodeAudioData(arrayBuffer.slice(0));
      const source = this.audioContext.createBufferSource();
      source.buffer = decoded;
      source.connect(this.audioContext.destination);

      const now = this.audioContext.currentTime;
      const startAt = Math.max(now, this.nextPlayTime);
      this.nextPlayTime = startAt + decoded.duration;

      this.activePlaybackSources.add(source);
      this.onStateChange({ connection: 'connected', activity: 'speaking' });

      source.onended = () => {
        this.activePlaybackSources.delete(source);
        if (this.activePlaybackSources.size === 0 && !this.isDestroyed) {
          this.onStateChange({ connection: 'connected', activity: 'listening' });
        }
      };

      source.start(startAt);
    } catch {
      // Audio decode errors ignored safely
    }
  }

  /**
   * Cancels ongoing AI audio playback so the customer can interrupt and speak immediately.
   */
  interruptPlayback() {
    this.activePlaybackSources.forEach((source) => {
      try {
        source.stop();
      } catch {
        // already stopped
      }
    });
    this.activePlaybackSources.clear();
    if (this.audioContext) {
      this.nextPlayTime = this.audioContext.currentTime;
    }
    if (this.remoteAudioElement) {
      this.remoteAudioElement.pause();
    }

    const interruptPayload = JSON.stringify({ type: 'interrupt' });
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(interruptPayload);
    }
    if (this.dataChannel && this.dataChannel.readyState === 'open') {
      this.dataChannel.send(interruptPayload);
    }

    this.onStateChange({ connection: 'connected', activity: 'listening' });
  }

  setMuted(muted) {
    this.isMuted = Boolean(muted);
    if (this.mediaStream) {
      this.mediaStream.getAudioTracks().forEach((track) => {
        track.enabled = !this.isMuted && !this.isPaused;
      });
    }
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      try {
        this.ws.send(JSON.stringify({ type: 'mic.mute', muted: this.isMuted }));
      } catch {
        // ignore send errors on closing socket
      }
    }
  }

  setPaused(paused) {
    this.isPaused = Boolean(paused);
    if (this.isPaused) {
      this.interruptPlayback();
    }
    if (this.mediaStream) {
      this.mediaStream.getAudioTracks().forEach((track) => {
        track.enabled = !this.isMuted && !this.isPaused;
      });
    }
    if (this.audioContext) {
      if (this.isPaused && typeof this.audioContext.suspend === 'function') {
        this.audioContext.suspend().catch(() => {});
      } else if (!this.isPaused && typeof this.audioContext.resume === 'function') {
        this.audioContext.resume().catch(() => {});
      }
    }
  }

  setLanguage(language) {
    this.language = language;
    const msg = JSON.stringify({ type: 'language.update', language });
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(msg);
    }
  }

  /**
   * Releases all microphone tracks, WebSocket/WebRTC connections, and audio nodes.
   */
  disconnect() {
    this.isDestroyed = true;
    this.interruptPlayback();

    if (this.levelTimer) {
      clearInterval(this.levelTimer);
      this.levelTimer = null;
    }

    if (this.scriptProcessor) {
      try {
        this.scriptProcessor.disconnect();
      } catch {
        // ignore
      }
      this.scriptProcessor = null;
    }

    if (this.silentGainNode) {
      try {
        this.silentGainNode.disconnect();
      } catch {
        // ignore
      }
      this.silentGainNode = null;
    }

    if (this.sourceNode) {
      try {
        this.sourceNode.disconnect();
      } catch {
        // ignore
      }
      this.sourceNode = null;
    }

    if (this.ws) {
      try {
        this.ws.close(1000, 'Call ended by user');
      } catch {
        // ignore
      }
      this.ws = null;
    }

    if (this.dataChannel) {
      try {
        this.dataChannel.close();
      } catch {
        // ignore
      }
      this.dataChannel = null;
    }

    if (this.peerConnection) {
      try {
        this.peerConnection.close();
      } catch {
        // ignore
      }
      this.peerConnection = null;
    }

    if (this.remoteAudioElement) {
      try {
        this.remoteAudioElement.pause();
        this.remoteAudioElement.srcObject = null;
      } catch {
        // ignore
      }
      this.remoteAudioElement = null;
    }

    if (this.mediaStream) {
      this.mediaStream.getTracks().forEach((track) => {
        try {
          track.stop();
        } catch {
          // ignore
        }
      });
      this.mediaStream = null;
    }

    if (this.audioContext && this.audioContext.state !== 'closed') {
      try {
        this.audioContext.close().catch(() => {});
      } catch {
        // ignore
      }
      this.audioContext = null;
    }
  }
}
