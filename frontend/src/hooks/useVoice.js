import { useCallback, useEffect, useRef, useState } from 'react';
import { AuraVoiceClient } from '../services/voiceService.js';

/**
 * Custom hook orchestrating Live Voice Call lifecycle, microphone permissions,
 * mute/pause/interruption controls, audio levels, and strict error reporting.
 */
export function useVoice({ apiUrl, voiceUrl, voiceProtocol, language, sessionId } = {}) {
  const [isVoiceOpen, setIsVoiceOpen] = useState(false);
  const [isPanelExpanded, setIsPanelExpanded] = useState(false);
  // idle | requesting | connecting | connected | disconnected | unavailable | error
  const [connectionStatus, setConnectionStatus] = useState('idle');
  // idle | connecting | listening | speaking | paused
  const [activityState, setActivityState] = useState('idle');
  const [hasMicAccess, setHasMicAccess] = useState(false);
  const [isMuted, setIsMuted] = useState(false);
  const [isPaused, setIsPaused] = useState(false);
  const [audioLevel, setAudioLevel] = useState(0);
  const [errorMessage, setErrorMessage] = useState('');
  const [transcript, setTranscript] = useState([]);

  const clientRef = useRef(null);

  const cleanupClient = useCallback(() => {
    if (clientRef.current) {
      clientRef.current.disconnect();
      clientRef.current = null;
    }
    setHasMicAccess(false);
    setAudioLevel(0);
  }, []);

  useEffect(() => {
    return () => {
      cleanupClient();
    };
  }, [cleanupClient]);

  useEffect(() => {
    if (clientRef.current && connectionStatus === 'connected') {
      clientRef.current.setLanguage(language);
    }
  }, [language, connectionStatus]);

  const startCall = useCallback(async () => {
    cleanupClient();
    setIsVoiceOpen(true);
    setIsPanelExpanded(true);
    setErrorMessage('');
    setHasMicAccess(false);
    setIsMuted(false);
    setIsPaused(false);
    setConnectionStatus('requesting');
    setActivityState('connecting');

    const client = new AuraVoiceClient({
      apiUrl,
      voiceWsUrl: voiceUrl,
      protocol: voiceProtocol,
      language,
      sessionId,
      onStateChange: ({ connection, activity }) => {
        if (clientRef.current !== client || client.isDestroyed) return;
        if (connection) setConnectionStatus(connection);
        if (activity) setActivityState(activity);
      },
      onTranscript: (entry) => {
        if (clientRef.current !== client || client.isDestroyed) return;
        setTranscript((prev) => [
          ...prev,
          { id: `tr_${Date.now()}_${prev.length}`, ...entry },
        ]);
      },
      onAudioLevel: (lvl) => {
        if (clientRef.current !== client || client.isDestroyed) return;
        setAudioLevel(lvl);
      },
      onError: (msg) => {
        if (clientRef.current !== client || client.isDestroyed) return;
        setConnectionStatus('unavailable');
        setActivityState('idle');
        setErrorMessage(msg);
      },
    });

    clientRef.current = client;

    try {
      await client.requestMicrophone();
      if (clientRef.current !== client || client.isDestroyed) {
        return;
      }
      setHasMicAccess(true);
    } catch (micError) {
      if (clientRef.current !== client) {
        return;
      }
      cleanupClient();
      setConnectionStatus('error');
      setActivityState('idle');
      setErrorMessage(
        micError?.message || 'Microphone permission is required for Live Voice Call.'
      );
      return;
    }

    try {
      await client.connect();
    } catch (connError) {
      if (clientRef.current !== client || client.isDestroyed) {
        return;
      }
      setConnectionStatus('unavailable');
      setActivityState('idle');
      setErrorMessage(
        connError?.message ||
          'Voice service unavailable. Unable to connect to the real-time voice backend.'
      );
    }
  }, [apiUrl, cleanupClient, language, sessionId, voiceProtocol, voiceUrl]);

  const endCall = useCallback(() => {
    cleanupClient();
    setIsVoiceOpen(false);
    setIsPanelExpanded(false);
    setConnectionStatus('disconnected');
    setActivityState('idle');
    setIsMuted(false);
    setIsPaused(false);
    setErrorMessage('');
  }, [cleanupClient]);

  const toggleCall = useCallback(() => {
    if (isVoiceOpen) {
      endCall();
    } else {
      startCall();
    }
  }, [endCall, isVoiceOpen, startCall]);

  const toggleMute = useCallback(() => {
    if (!hasMicAccess || !clientRef.current) return;
    setIsMuted((prev) => {
      const next = !prev;
      clientRef.current?.setMuted(next);
      return next;
    });
  }, [hasMicAccess]);

  const togglePause = useCallback(() => {
    if (connectionStatus !== 'connected' || !clientRef.current) return;
    setIsPaused((prev) => {
      const next = !prev;
      clientRef.current?.setPaused(next);
      setActivityState(next ? 'paused' : 'listening');
      return next;
    });
  }, [connectionStatus]);

  const interrupt = useCallback(() => {
    clientRef.current?.interruptPlayback();
  }, []);

  return {
    isVoiceOpen,
    isPanelExpanded,
    setIsPanelExpanded,
    connectionStatus,
    activityState,
    hasMicAccess,
    isMuted,
    isPaused,
    audioLevel,
    errorMessage,
    transcript,
    startCall,
    endCall,
    toggleCall,
    toggleMute,
    togglePause,
    interrupt,
  };
}
