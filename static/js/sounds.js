// Sound effects from the sound tool.
//
// A sound with a recording (static/sounds/<id>.mp3, the server sends its URL)
// is played from that file. Every other sound is made here: each recipe below
// builds it from oscillators, filters and noise, rendered once into a buffer
// (OfflineAudioContext), evened out in loudness and kept for the next time.
// The synthesized sounds are cartoon-like; recordings sound real.

import { audio } from "./music.js";

const GAP = 0.3;            // seconds between sounds of one tool call
const SAMPLE_RATE = 44100;

// ---------------------------------------------------------------- building blocks
const noiseBuffers = new WeakMap();
function noiseBuffer(ac) {
  let b = noiseBuffers.get(ac);
  if (!b) {
    b = ac.createBuffer(1, ac.sampleRate * 2, ac.sampleRate);
    const d = b.getChannelData(0);
    for (let i = 0; i < d.length; i++) d[i] = Math.random() * 2 - 1;
    noiseBuffers.set(ac, b);
  }
  return b;
}

// Sets an AudioParam from [[seconds after t, value], ...], straight lines between.
function curve(param, t, points) {
  if (typeof points === "number") { param.setValueAtTime(points, t); return; }
  param.setValueAtTime(points[0][1], t + points[0][0]);
  for (const [dt, v] of points.slice(1)) param.linearRampToValueAtTime(v, t + dt);
}

function gainNode(ac, dest, t, points) {
  const g = ac.createGain();
  g.gain.value = 0;
  curve(g.gain, t, points);
  g.connect(dest);
  return g;
}

function filter(ac, dest, type, t, freq, q = 1) {
  const f = ac.createBiquadFilter();
  f.type = type;
  curve(f.frequency, t, freq);
  f.Q.value = q;
  f.connect(dest);
  return f;
}

// Wobbles a parameter: rate in Hz, depth (a number or points) in the param's units.
function wobble(ac, param, t, end, rate, depth, type = "sine") {
  const lfo = ac.createOscillator();
  lfo.type = type;
  lfo.frequency.value = rate;
  const g = ac.createGain();
  curve(g.gain, t, depth);
  lfo.connect(g).connect(param);
  lfo.start(t);
  lfo.stop(end);
}

// Amplitude tremolo: a node that goes from fully on to (1 - depth) and back.
function tremolo(ac, dest, t, end, rate, depth) {
  const g = ac.createGain();
  g.gain.value = 1 - depth / 2;
  wobble(ac, g.gain, t, end, rate, depth / 2, "sine");
  g.connect(dest);
  return g;
}

/** A tone. o: {type, freq (Hz or points), gain (points), vib: [rate, depth], trem: [rate, depth], lp, hp} */
function tone(ac, dest, t, dur, o) {
  let out = gainNode(ac, dest, t, o.gain || [[0, 0], [0.01, 0.3], [dur - 0.02, 0.3], [dur, 0]]);
  if (o.trem) out = tremolo(ac, out, t, t + dur, ...o.trem);
  if (o.lp) out = filter(ac, out, "lowpass", t, o.lp, o.lpq || 0.7);
  if (o.hp) out = filter(ac, out, "highpass", t, o.hp);
  const osc = ac.createOscillator();
  osc.type = o.type || "sine";
  curve(osc.frequency, t, o.freq);
  if (o.vib) wobble(ac, osc.frequency, t, t + dur, ...o.vib);
  osc.connect(out);
  osc.start(t);
  osc.stop(t + dur + 0.05);
  return osc;
}

/** Filtered noise. o: {type, freq, q, gain (points), trem, lp} */
function noise(ac, dest, t, dur, o) {
  let out = gainNode(ac, dest, t, o.gain || [[0, 0], [0.01, 0.3], [dur, 0]]);
  if (o.trem) out = tremolo(ac, out, t, t + dur, ...o.trem);
  if (o.lp) out = filter(ac, out, "lowpass", t, o.lp);
  out = filter(ac, out, o.type || "bandpass", t, o.freq || 1000, o.q || 1);
  if (o.twice) out = filter(ac, out, o.type || "bandpass", t, o.freq || 1000, o.q || 1);
  const src = ac.createBufferSource();
  src.buffer = noiseBuffer(ac);
  src.loop = true;
  src.connect(out);
  const offset = Math.random() * 1.5;
  src.start(t, offset);
  src.stop(t + dur + 0.05);
}

/**
 * A voice: a buzzing source shaped by formants (the resonances that make
 * vowels), the way animals and people make sounds.
 * o: {f0, type, formants: [[freq, q, gain], ...] (freq may be points), gain, vib, trem, breath}
 */
function voice(ac, dest, t, dur, o) {
  let out = gainNode(ac, dest, t, o.gain || [[0, 0], [0.05, 0.5], [dur - 0.1, 0.5], [dur, 0]]);
  if (o.trem) out = tremolo(ac, out, t, t + dur, ...o.trem);
  const bank = ac.createGain();
  for (const [freq, q, g] of o.formants) {
    const level = ac.createGain();
    level.gain.value = g * 4;    // a narrow band passes little of the source
    level.connect(out);
    const f = filter(ac, level, "bandpass", t, freq, q);
    bank.connect(f);
  }
  const osc = ac.createOscillator();
  osc.type = o.type || "sawtooth";
  curve(osc.frequency, t, o.f0);
  if (o.vib) wobble(ac, osc.frequency, t, t + dur, ...o.vib);
  osc.connect(bank);
  osc.start(t);
  osc.stop(t + dur + 0.05);
  if (o.breath) {
    const src = ac.createBufferSource();
    src.buffer = noiseBuffer(ac);
    src.loop = true;
    const g = ac.createGain();
    g.gain.value = o.breath;
    src.connect(g).connect(bank);
    src.start(t);
    src.stop(t + dur + 0.05);
  }
}

/** A struck bell or bar: partials (frequency ratios) that fade, the higher ones faster. */
function bell(ac, dest, t, freq, { partials = [1, 2, 3, 4.2], decay = 1.5, gain = 0.3 } = {}) {
  partials.forEach((ratio, i) => {
    const d = decay / (1 + i * 0.5);
    tone(ac, dest, t, d, { freq: freq * ratio,
      gain: [[0, 0], [0.003, gain / (1 + i * 0.6)], [d, 0]] });
  });
}

const hz = (midi) => 440 * 2 ** ((midi - 69) / 12);
const rand = (a, b) => a + Math.random() * (b - a);

// Vowel formants (first two, roughly as a child's ear hears them).
const A = [[800, 6, 1], [1250, 8, 0.6]];
const E = [[550, 6, 1], [1800, 9, 0.5]];
const I = [[350, 5, 1], [2300, 10, 0.5]];
const U = [[320, 5, 1], [800, 7, 0.4]];

// ---------------------------------------------------------------- recipes
// Each: [length in seconds, (ac, dest, t) => schedules the sound from time t].
export const RECIPES = {
  cow: [1.9, (a, d, t) => {
    voice(a, d, t, 1.8, { f0: [[0, 105], [0.3, 125], [1.3, 112], [1.8, 92]], vib: [5, 2],
      formants: [[[[0, 250], [0.4, 600], [1.4, 520], [1.8, 300]], 4, 1], [[[0, 700], [0.4, 1050], [1.8, 750]], 6, 0.4]],
      gain: [[0, 0], [0.2, 0.5], [1.3, 0.45], [1.8, 0]], breath: 0.05 });
  }],
  pig: [1.3, (a, d, t) => {
    [0, 0.35, 0.8].forEach((s, i) => voice(a, d, t + s, 0.25, {
      f0: [[0, 180 + i * 10], [0.08, 260], [0.25, 170]], type: "square", trem: [45, 0.9],
      formants: [[450, 4, 1], [1100, 6, 0.6]], gain: [[0, 0], [0.02, 0.5], [0.18, 0.4], [0.25, 0]], breath: 0.3 }));
  }],
  sheep: [1.2, (a, d, t) => {
    voice(a, d, t, 1.1, { f0: [[0, 360], [0.2, 400], [1.1, 330]], vib: [7, 22], trem: [7, 0.6],
      formants: [[[[0, 450], [0.15, 700], [1.1, 650]], 6, 1], [[[0, 1500], [0.15, 1700]], 9, 0.5]],
      gain: [[0, 0], [0.06, 0.5], [0.8, 0.45], [1.1, 0]], breath: 0.1 });
  }],
  goat: [1.0, (a, d, t) => {
    voice(a, d, t, 0.9, { f0: [[0, 500], [0.2, 560], [0.9, 470]], vib: [11, 35], trem: [11, 0.7],
      formants: [[520, 6, 1], [1900, 10, 0.6], [2700, 12, 0.3]], gain: [[0, 0], [0.04, 0.5], [0.7, 0.4], [0.9, 0]], breath: 0.15 });
  }],
  horse: [1.6, (a, d, t) => {
    voice(a, d, t, 1.5, { f0: [[0, 480], [0.15, 950], [0.6, 820], [1.5, 420]], vib: [14, [[0, 40], [0.6, 90], [1.5, 40]]],
      formants: [[[[0, 400], [0.3, 750], [1.5, 650]], 5, 1], [[[0, 2200], [0.3, 1400]], 8, 0.5]],
      gain: [[0, 0], [0.1, 0.5], [0.9, 0.4], [1.5, 0]], breath: 0.25 });
  }],
  donkey: [2.4, (a, d, t) => {
    [0, 1.15].forEach((s) => {
      voice(a, d, t + s, 0.45, { f0: [[0, 850], [0.45, 950]], formants: [[600, 5, 0.6], [2500, 8, 1]],
        gain: [[0, 0], [0.1, 0.35], [0.45, 0]], breath: 0.6, trem: [30, 0.5] });
      voice(a, d, t + s + 0.5, 0.55, { f0: [[0, 330], [0.55, 240]], formants: A, trem: [32, 0.7],
        gain: [[0, 0], [0.04, 0.55], [0.45, 0.45], [0.55, 0]], breath: 0.1 });
    });
  }],
  rooster: [2.0, (a, d, t) => {
    const parts = [[0, 0.12, 700], [0.18, 0.14, 820], [0.38, 0.16, 900]];
    for (const [s, len, f] of parts) voice(a, d, t + s, len, { f0: [[0, f], [len, f + 60]], formants: E,
      gain: [[0, 0], [0.02, 0.45], [len - 0.03, 0.4], [len, 0]], breath: 0.1 });
    voice(a, d, t + 0.62, 1.1, { f0: [[0, 950], [0.3, 1080], [0.8, 1000], [1.1, 700]], vib: [6, 18],
      formants: [[[[0, 400], [0.3, 750]], 5, 1], [[[0, 2300], [0.3, 1500]], 9, 0.6]],
      gain: [[0, 0], [0.05, 0.5], [0.85, 0.45], [1.1, 0]], breath: 0.15 });
  }],
  hen: [1.7, (a, d, t) => {
    [0, 0.2, 0.4, 0.6].forEach((s) => voice(a, d, t + s, 0.08, { f0: [[0, 460], [0.08, 420]],
      formants: [[900, 5, 1], [2100, 8, 0.5]], gain: [[0, 0], [0.01, 0.5], [0.08, 0]], breath: 0.2 }));
    voice(a, d, t + 0.85, 0.12, { f0: 480, formants: E, gain: [[0, 0], [0.01, 0.5], [0.12, 0]], breath: 0.2 });
    voice(a, d, t + 1.05, 0.5, { f0: [[0, 650], [0.15, 700], [0.5, 520]], formants: A, vib: [8, 15],
      gain: [[0, 0], [0.02, 0.55], [0.35, 0.45], [0.5, 0]], breath: 0.15 });
  }],
  duck: [1.0, (a, d, t) => {
    [0, 0.3, 0.62].forEach((s) => voice(a, d, t + s, 0.22, { f0: [[0, 270], [0.22, 210]], type: "square",
      formants: [[1100, 7, 1], [2600, 6, 0.8]], trem: [38, 0.6], gain: [[0, 0], [0.015, 0.5], [0.15, 0.45], [0.22, 0]], breath: 0.2 }));
  }],
  dog: [1.0, (a, d, t) => {
    [0, 0.38].forEach((s) => {
      voice(a, d, t + s, 0.2, { f0: [[0, 320], [0.04, 400], [0.2, 210]], formants: [[650, 3, 1], [1300, 4, 0.6]],
        gain: [[0, 0], [0.006, 0.7], [0.08, 0.5], [0.2, 0]], breath: 0.5 });
    });
  }],
  cat: [1.0, (a, d, t) => {
    voice(a, d, t, 0.95, { f0: [[0, 470], [0.3, 720], [0.6, 640], [0.95, 430]], vib: [6, 8],
      formants: [[[[0, 350], [0.3, 850], [0.95, 420]], 5, 1], [[[0, 2300], [0.3, 1500], [0.95, 900]], 8, 0.5]],
      gain: [[0, 0], [0.08, 0.45], [0.6, 0.45], [0.95, 0]], breath: 0.08 });
  }],
  frog: [1.1, (a, d, t) => {
    [0, 0.55].forEach((s) => voice(a, d, t + s, 0.35, { f0: [[0, 120], [0.35, 100]], trem: [32, 1],
      formants: [[600, 3, 1], [1300, 5, 0.5]], gain: [[0, 0], [0.02, 0.6], [0.28, 0.5], [0.35, 0]] }));
  }],
  owl: [1.4, (a, d, t) => {
    tone(a, d, t, 0.28, { freq: [[0, 380], [0.28, 395]], lp: 900, gain: [[0, 0], [0.06, 0.4], [0.2, 0.35], [0.28, 0]] });
    tone(a, d, t + 0.45, 0.8, { freq: [[0, 400], [0.15, 385], [0.8, 360]], vib: [5, 4], lp: 900,
      gain: [[0, 0], [0.12, 0.45], [0.55, 0.35], [0.8, 0]] });
    noise(a, d, t, 1.3, { freq: 380, q: 8, gain: [[0, 0], [0.1, 0.04], [1.3, 0]] });
  }],
  cuckoo: [2.0, (a, d, t) => {
    [0, 1.0].forEach((s) => {
      tone(a, d, t + s, 0.28, { freq: hz(76), gain: [[0, 0], [0.03, 0.4], [0.2, 0.35], [0.28, 0]] });
      tone(a, d, t + s + 0.36, 0.42, { freq: hz(72), gain: [[0, 0], [0.03, 0.4], [0.3, 0.35], [0.42, 0]] });
    });
  }],
  songbird: [2.6, (a, d, t) => {
    let s = 0;
    for (let i = 0; i < 9; i++) {
      const f = rand(2600, 4200), len = rand(0.05, 0.09);
      tone(a, d, t + s, len, { freq: [[0, f], [len, f + rand(-900, 900)]], gain: [[0, 0], [0.01, 0.25], [len, 0]] });
      s += len + rand(0.04, 0.12);
    }
    s += 0.15;
    for (let i = 0; i < 12; i++) {
      tone(a, d, t + s, 0.04, { freq: [[0, 4200], [0.04, 3600]], gain: [[0, 0], [0.005, 0.22], [0.04, 0]] });
      s += 0.06;
    }
    tone(a, d, t + s + 0.1, 0.25, { freq: [[0, 3000], [0.25, 4600]], gain: [[0, 0], [0.02, 0.25], [0.25, 0]] });
  }],
  bee: [2.3, (a, d, t) => {
    tone(a, d, t, 2.2, { type: "sawtooth", freq: [[0, 205], [0.8, 245], [1.5, 200], [2.2, 225]], vib: [9, 6], lp: 1400,
      gain: [[0, 0], [0.6, 0.2], [1.4, 0.25], [2.2, 0]] });
  }],
  cricket: [2.8, (a, d, t) => {
    for (let i = 0; i < 4; i++) tone(a, d, t + i * 0.7, 0.22, { freq: 4400, trem: [28, 1],
      gain: [[0, 0], [0.02, 0.2], [0.2, 0.2], [0.22, 0]] });
  }],
  lion: [2.5, (a, d, t) => {
    noise(a, d, t, 2.4, { type: "lowpass", freq: [[0, 300], [0.5, 900], [2.4, 250]], q: 2, trem: [24, 0.6],
      gain: [[0, 0], [0.4, 0.8], [1.5, 0.6], [2.4, 0]] });
    tone(a, d, t, 2.4, { type: "sawtooth", freq: [[0, 90], [0.5, 130], [2.4, 70]], lp: 600, trem: [24, 0.6],
      gain: [[0, 0], [0.4, 0.3], [1.5, 0.25], [2.4, 0]] });
  }],
  elephant: [1.5, (a, d, t) => {
    voice(a, d, t, 1.4, { f0: [[0, 420], [0.15, 680], [0.9, 620], [1.4, 450]], vib: [7, 25],
      formants: [[1000, 2, 1], [2400, 4, 0.6], [3300, 6, 0.3]], gain: [[0, 0], [0.08, 0.5], [1.0, 0.45], [1.4, 0]], breath: 0.4 });
  }],
  wolf: [3.1, (a, d, t) => {
    tone(a, d, t, 3, { type: "triangle", freq: [[0, 330], [0.7, 620], [2.3, 580], [3, 420]], vib: [5, 6], lp: 1300,
      gain: [[0, 0], [0.5, 0.4], [2.4, 0.32], [3, 0]] });
    noise(a, d, t, 3, { freq: 600, q: 6, gain: [[0, 0], [0.5, 0.03], [3, 0]] });
  }],
  monkey: [1.8, (a, d, t) => {
    [[0, 560, U], [0.24, 600, U], [0.55, 780, A], [0.8, 820, A], [1.05, 860, A], [1.3, 900, A]].forEach(([s, f, v]) =>
      voice(a, d, t + s, 0.18, { f0: [[0, f], [0.18, f + 180]], formants: v,
        gain: [[0, 0], [0.02, 0.5], [0.14, 0.45], [0.18, 0]], breath: 0.15 }));
  }],
  snake: [1.8, (a, d, t) => {
    noise(a, d, t, 1.7, { type: "highpass", freq: 3800, gain: [[0, 0], [0.3, 0.25], [1.3, 0.25], [1.7, 0]] });
    noise(a, d, t, 1.7, { freq: 6500, q: 3, gain: [[0, 0], [0.3, 0.15], [1.3, 0.15], [1.7, 0]] });
  }],

  rain: [4.0, (a, d, t) => {
    noise(a, d, t, 4, { freq: 2500, q: 0.4, gain: [[0, 0], [0.8, 0.14], [3.2, 0.14], [4, 0]] });
    for (let i = 0; i < 140; i++) {
      const s = rand(0.2, 3.7), f = rand(1500, 4500);
      tone(a, d, t + s, 0.025, { freq: [[0, f], [0.025, f * 0.6]], gain: [[0, 0], [0.002, rand(0.03, 0.1)], [0.025, 0]] });
    }
  }],
  thunder: [4.2, (a, d, t) => {
    noise(a, d, t + 0.1, 0.4, { freq: 1500, q: 0.7, gain: [[0, 0], [0.005, 0.5], [0.4, 0]] });
    noise(a, d, t, 4.1, { type: "lowpass", twice: true, freq: [[0, 900], [0.5, 300], [4.1, 120]], q: 0.7,
      gain: [[0, 0], [0.15, 1.6], [0.6, 1.0], [1.0, 1.8], [1.6, 0.9], [2.3, 1.3], [4.1, 0]] });
  }],
  wind: [4.0, (a, d, t) => {
    noise(a, d, t, 4, { freq: [[0, 300], [1, 750], [2, 450], [3, 950], [4, 350]], q: 4,
      gain: [[0, 0], [1, 0.5], [2, 0.3], [3, 0.55], [4, 0]] });
    noise(a, d, t, 4, { type: "lowpass", freq: 250, gain: [[0, 0], [1, 0.3], [3, 0.3], [4, 0]] });
  }],
  sea: [5.0, (a, d, t) => {
    [0, 2.5].forEach((s) => noise(a, d, t + s, 2.5, { type: "lowpass", freq: [[0, 400], [1.0, 2600], [2.5, 500]],
      gain: [[0, 0.02], [1.0, 0.45], [1.4, 0.3], [2.5, 0.02]] }));
  }],
  fire: [4.0, (a, d, t) => {
    noise(a, d, t, 4, { type: "lowpass", freq: 350, gain: [[0, 0], [0.5, 0.35], [3.5, 0.35], [4, 0]] });
    for (let i = 0; i < 70; i++) {
      noise(a, d, t + rand(0.1, 3.8), 0.012, { freq: rand(1500, 5000), q: 2, gain: [[0, 0], [0.001, rand(0.2, 0.8)], [0.012, 0]] });
    }
  }],

  "car-horn": [0.9, (a, d, t) => {
    [0, 0.42].forEach((s) => {
      for (const f of [400, 500]) tone(a, d, t + s, 0.28, { type: "square", freq: f, lp: 2500,
        gain: [[0, 0], [0.01, 0.15], [0.26, 0.15], [0.28, 0]] });
    });
  }],
  train: [4.0, (a, d, t) => {
    for (const f of [700, 880, 1050]) tone(a, d, t, 0.9, { freq: f, vib: [6, 4],
      gain: [[0, 0], [0.06, 0.16], [0.8, 0.14], [0.9, 0]] });
    noise(a, d, t, 0.9, { freq: 900, q: 3, gain: [[0, 0], [0.06, 0.08], [0.9, 0]] });
    for (let i = 0; i < 8; i++) {
      noise(a, d, t + 1.1 + i * 0.32, 0.22, { freq: 1100, q: 0.8,
        gain: [[0, 0], [0.01, i % 2 ? 0.35 : 0.55], [0.22, 0]] });
    }
  }],
  "fire-engine": [3.0, (a, d, t) => {
    for (let i = 0; i < 6; i++) tone(a, d, t + i * 0.5, 0.5, { type: "sawtooth", freq: i % 2 ? 585 : 440, lp: 2500,
      gain: [[0, 0], [0.02, 0.18], [0.48, 0.18], [0.5, 0]] });
  }],
  airplane: [4.0, (a, d, t) => {
    noise(a, d, t, 4, { type: "lowpass", freq: [[0, 300], [2, 1600], [4, 400]], gain: [[0, 0], [2, 0.6], [4, 0]] });
    tone(a, d, t, 4, { freq: [[0, 2900], [2, 2800], [4, 2500]], gain: [[0, 0], [2, 0.04], [4, 0]] });
  }],
  helicopter: [3.5, (a, d, t) => {
    noise(a, d, t, 3.5, { freq: 350, q: 1, trem: [13, 1], gain: [[0, 0], [1.5, 0.8], [3.5, 0]] });
    tone(a, d, t, 3.5, { freq: 65, trem: [13, 1], gain: [[0, 0], [1.5, 0.3], [3.5, 0]] });
  }],
  "bicycle-bell": [1.4, (a, d, t) => {
    [0, 0.55].forEach((s) => {
      for (let i = 0; i < 4; i++) bell(a, d, t + s + i * 0.045, 2200, { partials: [1, 1.34, 1.79, 2.64], decay: 0.6, gain: 0.18 });
    });
  }],
  "ship-horn": [2.8, (a, d, t) => {
    for (const f of [110, 111.5, 165]) tone(a, d, t, 2.7, { type: "sawtooth", freq: f, lp: 500,
      gain: [[0, 0], [0.2, 0.25], [2.2, 0.25], [2.7, 0]] });
  }],

  doorbell: [2.2, (a, d, t) => {
    bell(a, d, t, hz(76), { decay: 1.4, gain: 0.35 });
    bell(a, d, t + 0.55, hz(72), { decay: 1.6, gain: 0.35 });
  }],
  knock: [0.8, (a, d, t) => {
    [0, 0.2, 0.4].forEach((s) => {
      tone(a, d, t + s, 0.09, { freq: [[0, 150], [0.09, 90]], gain: [[0, 0], [0.002, 0.7], [0.09, 0]] });
      noise(a, d, t + s, 0.04, { type: "lowpass", freq: 1200, gain: [[0, 0], [0.002, 0.6], [0.04, 0]] });
    });
  }],
  clock: [3.0, (a, d, t) => {
    for (let i = 0; i < 6; i++) {
      const f = i % 2 ? 2200 : 3200;
      noise(a, d, t + i * 0.5, 0.02, { freq: f, q: 6, gain: [[0, 0], [0.001, 0.8], [0.02, 0]] });
      tone(a, d, t + i * 0.5, 0.03, { freq: f, gain: [[0, 0], [0.001, 0.15], [0.03, 0]] });
    }
  }],
  "alarm-clock": [2.2, (a, d, t) => {
    for (const f of [2400, 3300, 4100]) tone(a, d, t, 2.1, { freq: f, trem: [22, 1],
      gain: [[0, 0], [0.01, 0.15], [2.0, 0.15], [2.1, 0]] });
  }],
  phone: [2.6, (a, d, t) => {
    [0, 1.5].forEach((s) => {
      for (const f of [1000, 1350, 2100]) tone(a, d, t + s, 1.0, { freq: f, trem: [20, 1],
        gain: [[0, 0], [0.01, 0.13], [0.95, 0.13], [1.0, 0]] });
    });
  }],
  "church-bell": [5.0, (a, d, t) => {
    [0, 1.8].forEach((s) => bell(a, d, t + s, 220, { partials: [0.5, 1, 1.19, 1.5, 2, 2.5, 3, 4.2], decay: 3.2, gain: 0.3 }));
  }],
  whistle: [1.0, (a, d, t) => {
    tone(a, d, t, 0.9, { freq: 2900, vib: [32, 120], gain: [[0, 0], [0.01, 0.3], [0.8, 0.3], [0.9, 0]] });
    noise(a, d, t, 0.9, { freq: 2900, q: 8, gain: [[0, 0], [0.01, 0.15], [0.9, 0]] });
  }],

  applause: [3.3, (a, d, t) => {
    for (let i = 0; i < 190; i++) {
      const s = rand(0, 3.2), level = Math.min(1, s * 2, (3.2 - s) * 1.2);
      noise(a, d, t + s, 0.03, { freq: rand(900, 2600), q: 1.5, gain: [[0, 0], [0.002, rand(0.1, 0.3) * level], [0.03, 0]] });
    }
  }],
  fanfare: [2.0, (a, d, t) => {
    const brass = (s, midi, len) => {
      tone(a, d, t + s, len, { type: "sawtooth", freq: hz(midi), vib: len > 0.4 ? [5, 3] : undefined,
        lp: [[0, 600], [0.05, 3000], [len, 1800]], gain: [[0, 0], [0.03, 0.22], [len - 0.05, 0.2], [len, 0]] });
    };
    brass(0, 67, 0.14); brass(0.16, 67, 0.14); brass(0.32, 67, 0.14);
    brass(0.48, 72, 1.2);
    brass(0.48, 76, 1.2); brass(0.48, 79, 1.2);
  }],
  "drum-roll": [3.2, (a, d, t) => {
    for (let s = 0; s < 2.0; s += 0.045) {
      noise(a, d, t + s, 0.06, { type: "highpass", freq: 1500, gain: [[0, 0], [0.002, 0.08 + s * 0.15], [0.06, 0]] });
    }
    noise(a, d, t + 2.05, 1.1, { type: "highpass", freq: 5000, gain: [[0, 0], [0.003, 0.5], [1.1, 0]] });
    tone(a, d, t + 2.05, 0.4, { freq: [[0, 120], [0.4, 70]], gain: [[0, 0], [0.003, 0.6], [0.4, 0]] });
  }],
  boing: [1.0, (a, d, t) => {
    tone(a, d, t, 0.9, { freq: [[0, 120], [0.05, 260], [0.9, 300]], vib: [16, [[0, 110], [0.9, 0]]],
      gain: [[0, 0], [0.01, 0.45], [0.9, 0]] });
  }],
  pop: [0.3, (a, d, t) => {
    tone(a, d, t, 0.07, { freq: [[0, 900], [0.07, 150]], gain: [[0, 0], [0.002, 0.6], [0.07, 0]] });
    noise(a, d, t, 0.015, { type: "highpass", freq: 2000, gain: [[0, 0], [0.001, 0.5], [0.015, 0]] });
  }],
  magic: [2.0, (a, d, t) => {
    const steps = [84, 86, 88, 91, 93, 96, 98, 100, 103, 105];
    steps.forEach((m, i) => bell(a, d, t + i * 0.07, hz(m), { partials: [1, 2.76], decay: 0.8, gain: 0.12 }));
    steps.slice().reverse().forEach((m, i) => bell(a, d, t + 0.8 + i * 0.05, hz(m + rand(-2, 2)), { partials: [1], decay: 0.6, gain: 0.06 }));
  }],
  "slide-whistle": [1.9, (a, d, t) => {
    tone(a, d, t, 1.8, { freq: [[0, 500], [0.8, 1700], [1.0, 1700], [1.8, 450]], vib: [5, 10],
      gain: [[0, 0], [0.05, 0.3], [1.7, 0.3], [1.8, 0]] });
    noise(a, d, t, 1.8, { freq: [[0, 500], [0.8, 1700], [1.0, 1700], [1.8, 450]], q: 10, gain: [[0, 0], [0.05, 0.05], [1.8, 0]] });
  }],
  snore: [4.0, (a, d, t) => {
    [0, 2.0].forEach((s) => {
      noise(a, d, t + s, 1.2, { freq: 450, q: 2, trem: [28, 0.9], gain: [[0, 0], [0.6, 0.45], [1.2, 0]] });
      tone(a, d, t + s, 1.2, { type: "sawtooth", freq: 55, lp: 300, trem: [28, 0.9], gain: [[0, 0], [0.6, 0.25], [1.2, 0]] });
      noise(a, d, t + s + 1.25, 0.7, { freq: 1300, q: 1, gain: [[0, 0], [0.15, 0.15], [0.7, 0]] });
    });
  }],
  sneeze: [1.2, (a, d, t) => {
    voice(a, d, t, 0.45, { f0: [[0, 260], [0.45, 430]], formants: A, gain: [[0, 0], [0.3, 0.3], [0.45, 0.45]], breath: 0.5 });
    noise(a, d, t + 0.52, 0.4, { type: "highpass", freq: 2800, gain: [[0, 0], [0.005, 0.7], [0.4, 0]] });
    voice(a, d, t + 0.52, 0.2, { f0: [[0, 520], [0.2, 400]], formants: I, gain: [[0, 0], [0.01, 0.4], [0.2, 0]] });
  }],
  laugh: [1.3, (a, d, t) => {
    [340, 330, 315, 300, 285, 270].forEach((f, i) => {
      const s = i * 0.19;
      noise(a, d, t + s, 0.04, { freq: 1500, q: 1, gain: [[0, 0], [0.005, 0.15], [0.04, 0]] });
      voice(a, d, t + s + 0.02, 0.12, { f0: [[0, f + 20], [0.12, f - 20]], formants: A,
        gain: [[0, 0], [0.015, 0.5], [0.09, 0.4], [0.12, 0]], breath: 0.15 });
    });
  }],
};

// ---------------------------------------------------------------- rendering
/** Render a recipe into an AudioBuffer, evened out so sounds are about as loud. */
export async function synthBuffer(id, sampleRate = SAMPLE_RATE) {
  const recipe = RECIPES[id];
  if (!recipe) return null;
  const [seconds, build] = recipe;
  const Offline = window.OfflineAudioContext || window.webkitOfflineAudioContext;
  if (!Offline) return null;
  const ac = new Offline(1, Math.ceil((seconds + 0.2) * sampleRate), sampleRate);
  build(ac, ac.destination, 0.02);
  const buffer = await ac.startRendering();
  const data = buffer.getChannelData(0);
  let peak = 0, sum = 0, loud = 0;
  for (const x of data) {
    const v = Math.abs(x);
    if (v > peak) peak = v;
    if (v > 0.01) { sum += x * x; loud++; }
  }
  if (peak > 0) {
    const rms = Math.sqrt(sum / Math.max(1, loud));
    const gain = Math.min(0.9 / peak, 0.2 / Math.max(rms, 1e-6));
    for (let i = 0; i < data.length; i++) data[i] *= gain;
  }
  return buffer;
}

// ---------------------------------------------------------------- playing
const buffers = new Map();   // id or url -> Promise<AudioBuffer|null>

async function loadRecording(ctx, url) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`${res.status}`);
  return ctx.decodeAudioData(await res.arrayBuffer());
}

function bufferFor(ctx, sound) {
  const key = sound.url || sound.id;
  if (!buffers.has(key)) {
    const made = sound.url
      ? loadRecording(ctx, sound.url).catch((err) => {
          console.warn(`Recording ${sound.url} not played; synthesizing it.`, err);
          return synthBuffer(sound.id);
        })
      : synthBuffer(sound.id);
    buffers.set(key, made.catch(() => null));
  }
  return buffers.get(key);
}

/** Start loading or making the sounds, e.g. while Bublina speaks. */
export function prepareSounds(list) {
  const a = audio();
  if (a) for (const s of list || []) bufferFor(a.ctx, s);
}

let current = null;  // {sources, timers, finish}

export function stopSounds() {
  if (!current) return;
  const { sources, timers, finish } = current;
  current = null;
  timers.forEach(clearTimeout);
  sources.forEach((s) => { try { s.stop(); } catch (e) { /* not started */ } });
  finish();
}

/**
 * Play sounds one after another. onSound(i) is called as sound i starts
 * (-1 at the end). Resolves when they have finished or were stopped.
 */
export async function playSounds(list, onSound = () => {}) {
  stopSounds();
  const a = audio();
  if (!a || !Array.isArray(list) || !list.length) { onSound(-1); return; }
  const { ctx, out } = a;
  if (ctx.state === "suspended") ctx.resume().catch(() => {});
  const me = { sources: [], timers: [], finish: () => {} };
  current = me;
  const loaded = await Promise.all(list.map((s) => bufferFor(ctx, s)));
  if (current !== me) return;
  return new Promise((resolve) => {
    me.finish = () => { onSound(-1); resolve(); };
    let at = 0.05;
    loaded.forEach((buffer, i) => {
      me.timers.push(setTimeout(() => onSound(i), at * 1000));
      if (!buffer) return;
      const src = ctx.createBufferSource();
      src.buffer = buffer;
      src.connect(out);
      src.start(ctx.currentTime + at);
      me.sources.push(src);
      at += buffer.duration + GAP;
    });
    me.timers.push(setTimeout(() => {
      if (current === me) { current = null; me.finish(); }
    }, at * 1000));
  });
}
