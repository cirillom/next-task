import type { PomodoroPhase } from './api/types';

let audioContext: AudioContext | null = null;

export function ensureAudioContext(): AudioContext | null {
  if (typeof AudioContext === 'undefined') return null;
  if (!audioContext) audioContext = new AudioContext();
  if (audioContext.state === 'suspended') void audioContext.resume();
  return audioContext;
}

export function playNotificationSound(completedPhase: PomodoroPhase) {
  const context = ensureAudioContext();
  if (!context) return;

  const frequencies = completedPhase === 'focus' ? [660, 880] : [880, 660];
  const now = context.currentTime;
  frequencies.forEach((frequency, index) => {
    const oscillator = context.createOscillator();
    const gain = context.createGain();
    const start = now + index * .17;
    oscillator.type = 'sine';
    oscillator.frequency.setValueAtTime(frequency, start);
    gain.gain.setValueAtTime(.0001, start);
    gain.gain.exponentialRampToValueAtTime(.16, start + .015);
    gain.gain.exponentialRampToValueAtTime(.0001, start + .15);
    oscillator.connect(gain);
    gain.connect(context.destination);
    oscillator.start(start);
    oscillator.stop(start + .16);
  });
}

export function playAlarmSound(completedPhase: PomodoroPhase) {
  const context = ensureAudioContext();
  if (!context) return;

  const base = completedPhase === 'focus' ? 740 : 620;
  const now = context.currentTime;
  [0, .16, .32].forEach((offset, index) => {
    const oscillator = context.createOscillator();
    const gain = context.createGain();
    const start = now + offset;
    oscillator.type = index % 2 === 0 ? 'square' : 'sine';
    oscillator.frequency.setValueAtTime(base + (index % 2) * 180, start);
    gain.gain.setValueAtTime(.0001, start);
    gain.gain.exponentialRampToValueAtTime(.2, start + .015);
    gain.gain.exponentialRampToValueAtTime(.0001, start + .13);
    oscillator.connect(gain);
    gain.connect(context.destination);
    oscillator.start(start);
    oscillator.stop(start + .14);
  });
}

export function closeAudio() {
  if (audioContext) void audioContext.close();
  audioContext = null;
}
