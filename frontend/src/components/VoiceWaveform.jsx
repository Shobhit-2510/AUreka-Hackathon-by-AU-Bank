import React, { useMemo } from 'react';

const BAR_PATTERN = [0.35, 0.55, 0.45, 0.8, 0.65, 1.0, 0.72, 0.9, 0.5, 0.75, 0.6, 0.42, 0.85, 0.52, 0.35];

/**
 * Animated audio waveform bar visualizer driven by live audio input levels or call activity state.
 */
export default function VoiceWaveform({
  audioLevel = 0,
  isActive = false,
  isSpeaking = false,
  isPaused = false,
}) {
  const heights = useMemo(() => {
    const baseAmplitude = isPaused
      ? 0.14
      : isSpeaking
      ? 0.72
      : isActive
      ? Math.max(0.24, Math.min(1, audioLevel * 1.45 + 0.18))
      : 0.18;

    return BAR_PATTERN.map((weight, index) => {
      const wobble = isActive && !isPaused ? ((index % 3) + 1) * 0.08 : 0;
      const px = Math.round(Math.max(4, Math.min(26, (weight * baseAmplitude + wobble) * 26)));
      return px;
    });
  }, [audioLevel, isActive, isPaused, isSpeaking]);

  return (
    <div
      className={`aura-waveform ${!isActive || isPaused ? 'aura-waveform--idle' : ''}`}
      aria-hidden="true"
    >
      {heights.map((height, idx) => (
        <span
          key={idx}
          className="aura-waveform__bar"
          style={{ height: `${height}px` }}
        />
      ))}
    </div>
  );
}
