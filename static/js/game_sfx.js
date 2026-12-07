// Small sound effects for the games in a window: short, soft blips made with
// oscillators on the shared audio context (music.js), so there are no files to
// load. game.js plays the end of a game (won / lost); each game plays its own
// moves through play(name).

import { audio, unlockMusic } from "./music.js";

const VOLUME = 0.22;  // quiet: under Bublina's voice, never startling

// One note: frequency (Hz, or [from, to] for a slide), start after `at` seconds,
// length in seconds, waveform and loudness (0..1 of VOLUME).
function note(ac, out, t, { f, at = 0, len = 0.12, type = "sine", gain = 1 }) {
  const start = t + at, end = start + len;
  const osc = ac.createOscillator();
  osc.type = type;
  const [from, to] = Array.isArray(f) ? f : [f, f];
  osc.frequency.setValueAtTime(from, start);
  if (to !== from) osc.frequency.exponentialRampToValueAtTime(to, end);
  const g = ac.createGain();
  g.gain.setValueAtTime(0.0001, start);
  g.gain.exponentialRampToValueAtTime(VOLUME * gain, start + 0.008);
  g.gain.exponentialRampToValueAtTime(0.0001, end);
  osc.connect(g).connect(out);
  osc.start(start);
  osc.stop(end + 0.02);
}

// C major, for chimes and little tunes.
const C5 = 523.25, D5 = 587.33, E5 = 659.25, G5 = 783.99, A5 = 880, C6 = 1046.5, G4 = 392, E4 = 329.63, C4 = 261.63;

const SOUNDS = {
  // the word game
  letterHit: [{ f: E5, len: 0.1, type: "triangle" }, { f: A5, at: 0.07, len: 0.16, type: "triangle" }],
  letterMiss: [{ f: [900, 180], len: 0.09, gain: 0.9 }, { f: 160, at: 0.05, len: 0.14, type: "triangle", gain: 0.6 }],
  // pexeso
  flip: [{ f: [500, 760], len: 0.06, type: "triangle", gain: 0.6 }],
  pair: [{ f: C5, len: 0.14, type: "triangle" }, { f: E5, at: 0.08, len: 0.14, type: "triangle" },
    { f: G5, at: 0.16, len: 0.24, type: "triangle" }],
  noPair: [{ f: [330, 250], len: 0.18, type: "triangle", gain: 0.6 }],
  // pong
  hitChild: [{ f: [440, 620], len: 0.07, type: "square", gain: 0.35 }],
  hitBublina: [{ f: [330, 440], len: 0.07, type: "square", gain: 0.35 }],
  wall: [{ f: 900, len: 0.03, type: "triangle", gain: 0.4 }],
  scored: [{ f: G5, len: 0.1, type: "triangle" }, { f: C6, at: 0.09, len: 0.2, type: "triangle" }],
  popped: [{ f: [1000, 150], len: 0.12, gain: 0.9 }, { f: [300, 120], at: 0.1, len: 0.2, type: "triangle", gain: 0.6 }],
  // the end of any game
  won: [C5, E5, G5].map((f, i) => ({ f, at: i * 0.11, len: 0.14, type: "triangle" }))
    .concat([{ f: C6, at: 0.33, len: 0.45, type: "triangle" }, { f: G5, at: 0.33, len: 0.45, gain: 0.5 }]),
  lost: [G4, E4, C4].map((f, i) => ({ f, at: i * 0.2, len: 0.22, type: "triangle", gain: 0.8 }))
    .concat([{ f: [C4, 220], at: 0.6, len: 0.4, type: "triangle", gain: 0.7 }]),
  done: [{ f: G5, len: 0.12, type: "triangle" }, { f: D5, at: 0.1, len: 0.25, type: "triangle" }],
};

// Plays one of the SOUNDS by name; silently nothing if the browser has no Web Audio.
export function play(name) {
  const notes = SOUNDS[name];
  const a = notes && audio();
  if (!a) return;
  unlockMusic();
  const t = a.ctx.currentTime + 0.01;
  for (const n of notes) note(a.ctx, a.out, t, n);
}
