import React from 'react';
import {
  AlertTriangle,
  ChevronDown,
  ChevronUp,
  Hand,
  Mic,
  MicOff,
  Pause,
  Phone,
  PhoneOff,
  Play,
  RotateCcw,
  Volume2,
} from 'lucide-react';
import VoiceWaveform from './VoiceWaveform.jsx';

/**
 * Floating circular Live Voice Call FAB (bottom-right) and interactive Call Dock/Panel.
 */
export function VoiceFab({ copy, isVoiceOpen, onToggle }) {
  const isActive = Boolean(isVoiceOpen);

  return (
    <div className="aura-voice-fab-wrap">
      <div
        className={`aura-voice-fab-halo ${
          isActive ? 'aura-voice-fab-halo--active' : ''
        }`}
      >
        <div className="aura-voice-fab-arcs" aria-hidden="true">
          <span style={{ fontSize: 12, fontWeight: 700 }}>(</span>
          <span style={{ fontSize: 12, fontWeight: 700 }}>)</span>
        </div>

        <button
          type="button"
          className={`aura-voice-fab ${isActive ? 'aura-voice-fab--active' : ''}`}
          onClick={onToggle}
          aria-label={isActive ? copy.voiceEndCall : copy.liveVoiceCall}
          aria-pressed={isActive}
          title={isActive ? copy.voiceEndCall : copy.liveVoiceCall}
        >
          {isActive ? <PhoneOff size={22} /> : <Phone size={22} />}
        </button>
      </div>

      <div className="aura-voice-fab-label">
        <strong>{copy.liveVoiceCall}</strong>
        <span>{copy.talkToAura}</span>
      </div>
    </div>
  );
}

/**
 * Integrated Bottom Voice Call Bar (matches reference screenshot strip below composer).
 */
export function VoiceStatusBar({ copy, voice }) {
  if (!voice.isVoiceOpen) return null;

  const isUnavailable =
    voice.connectionStatus === 'unavailable' || voice.connectionStatus === 'error';
  const isDisconnected = voice.connectionStatus === 'disconnected';
  const isConnected = voice.connectionStatus === 'connected';
  const isConnecting =
    voice.connectionStatus === 'connecting' || voice.connectionStatus === 'requesting';
  const isSpeaking = voice.activityState === 'speaking';

  const statusLabel = voice.isMuted
    ? copy.voiceMuted
    : isUnavailable
    ? copy.voiceUnavailable
    : isDisconnected
    ? copy.voiceDisconnected
    : voice.isPaused
    ? copy.voicePaused
    : isConnecting
    ? copy.voiceConnecting
    : isSpeaking
    ? copy.voiceSpeaking
    : copy.voiceListening;

  const subStatus = isUnavailable
    ? voice.hasMicAccess
      ? 'Mic ready • Backend offline'
      : 'Microphone access required'
    : isDisconnected
    ? copy.voiceDisconnected
    : isSpeaking
    ? copy.voiceRespondingNote
    : copy.voiceWaitingNote;

  return (
    <div
      className={`aura-voice-bar ${
        isUnavailable || isDisconnected ? 'aura-voice-bar--error' : ''
      }`}
      role="region"
      aria-label="Live Voice Call Status"
    >
      <div className="aura-voice-bar__left">
        <button
          type="button"
          className="aura-voice-end-btn"
          onClick={voice.endCall}
          aria-label={copy.voiceEndCall}
          title={copy.voiceEndCall}
        >
          <PhoneOff size={15} />
        </button>

        <VoiceWaveform
          audioLevel={voice.audioLevel}
          isActive={
            (isConnected || voice.hasMicAccess) &&
            !voice.isMuted &&
            !voice.isPaused &&
            !isDisconnected
          }
          isSpeaking={isSpeaking}
          isPaused={voice.isPaused || isUnavailable || isDisconnected}
        />

        <span className="aura-voice-status-text">{statusLabel}</span>
      </div>

      <div className="aura-voice-bar__right">
        <span className="aura-voice-substatus" title={subStatus}>
          {subStatus}
        </span>

        <button
          type="button"
          className={`aura-voice-ctrl-btn ${
            voice.isMuted ? 'aura-voice-ctrl-btn--muted' : ''
          }`}
          onClick={voice.toggleMute}
          aria-label={voice.isMuted ? copy.voiceUnmute : copy.voiceMute}
          title={voice.isMuted ? copy.voiceUnmute : copy.voiceMute}
          disabled={!voice.hasMicAccess}
        >
          {voice.isMuted ? <MicOff size={15} /> : <Mic size={15} />}
        </button>

        <button
          type="button"
          className="aura-voice-ctrl-btn"
          onClick={voice.togglePause}
          aria-label={voice.isPaused ? copy.voiceResume : copy.voicePause}
          title={voice.isPaused ? copy.voiceResume : copy.voicePause}
          disabled={!isConnected}
        >
          {voice.isPaused ? <Play size={14} /> : <Pause size={14} />}
        </button>

        <button
          type="button"
          className="aura-voice-ctrl-btn"
          onClick={() => voice.setIsPanelExpanded((prev) => !prev)}
          aria-label={voice.isPanelExpanded ? 'Collapse voice details' : 'Expand voice details'}
          title={voice.isPanelExpanded ? 'Hide voice panel' : 'Show voice panel'}
        >
          {voice.isPanelExpanded ? <ChevronDown size={15} /> : <ChevronUp size={15} />}
        </button>
      </div>
    </div>
  );
}

/**
 * Expandable Live Voice Call Drawer showing connection state, audio playback status,
 * live transcript, interruption button, and voice backend unavailability fallback notice.
 */
export default function VoiceCallPanel({ copy, language, voice }) {
  if (!voice.isVoiceOpen || !voice.isPanelExpanded) return null;

  const isConnected = voice.connectionStatus === 'connected';
  const isConnecting =
    voice.connectionStatus === 'connecting' || voice.connectionStatus === 'requesting';
  const isUnavailable =
    voice.connectionStatus === 'unavailable' || voice.connectionStatus === 'error';
  const isDisconnected = voice.connectionStatus === 'disconnected';
  const isSpeaking = voice.activityState === 'speaking';

  const dotClass = isConnected
    ? 'aura-voice-dot--connected'
    : isConnecting
    ? 'aura-voice-dot--connecting'
    : 'aura-voice-dot--error';

  const connectionLabel = isConnected
    ? copy.voiceConnected
    : isConnecting
    ? copy.voiceConnecting
    : copy.voiceDisconnected;

  const activityLabel = voice.isMuted
    ? copy.voiceMuted
    : isUnavailable
    ? copy.voiceUnavailable
    : isDisconnected
    ? copy.voiceDisconnected
    : voice.isPaused
    ? copy.voicePaused
    : isConnected
    ? isSpeaking
      ? copy.voiceSpeaking
      : copy.voiceListening
    : copy.voiceConnecting;

  return (
    <section className="aura-voice-panel" aria-label="Live Voice Call Interface">
      <div className="aura-voice-panel__top">
        <div className="aura-voice-panel__badges">
          <span className="aura-voice-pill" data-testid="voice-connection-status">
            <span className={`aura-voice-dot ${dotClass}`} />
            <span>{connectionLabel}</span>
          </span>

          <span className="aura-voice-pill" data-testid="voice-activity-status">
            <Volume2 size={13} />
            <span>{activityLabel}</span>
          </span>

          <span className="aura-voice-pill">{language}</span>
        </div>

        <VoiceWaveform
          audioLevel={voice.audioLevel}
          isActive={
            (isConnected || voice.hasMicAccess) &&
            !voice.isMuted &&
            !voice.isPaused &&
            !isDisconnected
          }
          isSpeaking={isSpeaking}
          isPaused={voice.isPaused || isUnavailable || isDisconnected}
        />
      </div>

      {(isUnavailable || isDisconnected) && (
        <div className="aura-voice-panel__error" role="alert">
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <AlertTriangle size={17} style={{ flexShrink: 0 }} />
            <span>
              {voice.errorMessage || copy.voiceUnavailable}
            </span>
          </div>
          <button
            type="button"
            className="aura-retry-btn"
            onClick={voice.startCall}
          >
            <RotateCcw size={13} />
            <span>{copy.retry}</span>
          </button>
        </div>
      )}

      <div className="aura-voice-panel__transcript aura-scroll">
        <div
          style={{
            fontWeight: 700,
            fontSize: 12,
            marginBottom: 4,
            color: 'var(--aura-purple-900)',
          }}
        >
          {copy.voiceTranscriptTitle}
        </div>
        {voice.transcript.length === 0 ? (
          <div style={{ color: 'var(--aura-text-muted)', fontSize: 12.5 }}>
            {copy.voiceNoTranscript}
          </div>
        ) : (
          voice.transcript.map((item) => (
            <div key={item.id} style={{ marginBottom: 4 }}>
              <strong>{item.speaker === 'user' ? 'You: ' : 'AUra: '}</strong>
              <span>{item.text}</span>
            </div>
          ))
        )}
      </div>

      <div className="aura-voice-panel__controls">
        <div className="aura-voice-panel__btn-group">
          <button
            type="button"
            className="aura-voice-action-btn"
            onClick={voice.toggleMute}
            disabled={!voice.hasMicAccess}
          >
            {voice.isMuted ? <MicOff size={15} /> : <Mic size={15} />}
            <span>{voice.isMuted ? copy.voiceUnmute : copy.voiceMute}</span>
          </button>

          <button
            type="button"
            className="aura-voice-action-btn"
            onClick={voice.togglePause}
            disabled={!isConnected}
          >
            {voice.isPaused ? <Play size={15} /> : <Pause size={15} />}
            <span>{voice.isPaused ? copy.voiceResume : copy.voicePause}</span>
          </button>

          <button
            type="button"
            className="aura-voice-action-btn"
            onClick={voice.interrupt}
            disabled={!isSpeaking}
          >
            <Hand size={15} />
            <span>{copy.voiceInterrupt}</span>
          </button>
        </div>

        <button
          type="button"
          className="aura-voice-action-btn aura-voice-action-btn--danger"
          onClick={voice.endCall}
        >
          <PhoneOff size={15} />
          <span>{copy.voiceEndCall}</span>
        </button>
      </div>
    </section>
  );
}
