// Synthesised sound effects (no audio files to download).
import { store } from './store.js';

let ctx = null;

function audio() {
  if (!ctx) {
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return null;
    ctx = new AC();
  }
  if (ctx.state === 'suspended') ctx.resume();
  return ctx;
}

// Browsers only allow audio after a user gesture.
addEventListener('pointerdown', () => { if (store.settings.sound) audio(); }, { once: true });

function tone(freq, start, dur, { type = 'sine', gain = 0.12, slide = 0 } = {}) {
  const t = ctx.currentTime + start;
  const osc = ctx.createOscillator();
  const g = ctx.createGain();
  osc.type = type;
  osc.frequency.setValueAtTime(freq, t);
  if (slide) osc.frequency.exponentialRampToValueAtTime(freq * slide, t + dur);
  g.gain.setValueAtTime(0.0001, t);
  g.gain.exponentialRampToValueAtTime(gain, t + 0.006);
  g.gain.exponentialRampToValueAtTime(0.0001, t + dur);
  osc.connect(g).connect(ctx.destination);
  osc.start(t);
  osc.stop(t + dur + 0.02);
}

function noise(start, dur, { gain = 0.1, freq = 3000, q = 1 } = {}) {
  const t = ctx.currentTime + start;
  const len = Math.ceil(ctx.sampleRate * dur);
  const buffer = ctx.createBuffer(1, len, ctx.sampleRate);
  const data = buffer.getChannelData(0);
  for (let i = 0; i < len; i++) data[i] = (Math.random() * 2 - 1) * (1 - i / len) ** 2;
  const src = ctx.createBufferSource();
  src.buffer = buffer;
  const filter = ctx.createBiquadFilter();
  filter.type = 'bandpass';
  filter.frequency.value = freq;
  filter.Q.value = q;
  const g = ctx.createGain();
  g.gain.value = gain;
  src.connect(filter).connect(g).connect(ctx.destination);
  src.start(t);
}

const SOUNDS = {
  card: () => noise(0, 0.09, { gain: 0.22, freq: 5200, q: 0.8 }),
  deal: () => { for (let i = 0; i < 4; i++) noise(i * 0.08, 0.07, { gain: 0.16, freq: 4800 + i * 300 }); },
  check: () => { tone(190, 0, 0.06, { type: 'triangle', gain: 0.25 }); tone(170, 0.11, 0.07, { type: 'triangle', gain: 0.22 }); },
  bet: () => { noise(0, 0.05, { gain: 0.2, freq: 6500, q: 3 }); tone(2100, 0.01, 0.05, { gain: 0.05 }); noise(0.06, 0.05, { gain: 0.14, freq: 7200, q: 3 }); },
  chips: () => { for (let i = 0; i < 5; i++) noise(i * 0.045, 0.05, { gain: 0.15, freq: 6000 + Math.random() * 2000, q: 3 }); },
  fold: () => noise(0, 0.16, { gain: 0.1, freq: 1400, q: 0.6 }),
  turn: () => { tone(880, 0, 0.12, { gain: 0.12 }); tone(1320, 0.1, 0.2, { gain: 0.12 }); },
  win: () => { [523, 659, 784, 1047].forEach((f, i) => tone(f, i * 0.09, 0.3, { type: 'triangle', gain: 0.14 })); },
  tick: () => tone(1000, 0, 0.04, { type: 'square', gain: 0.04 }),
};

export function play(name) {
  if (!store.settings.sound || document.hidden || !audio()) return;
  try { SOUNDS[name](); } catch { /* audio is a nicety */ }
}
