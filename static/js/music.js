// Plays tunes from the music tool on a sampled grand piano.
//
// The samples (static/piano, C4-B5) and the smplr library (static/vendor/smplr)
// come from the Piano project and are served from here, so nothing is fetched
// from other sites. Until the samples are loaded, or if they can't be (e.g. a
// browser without Ogg support), a small built-in synth plays instead.
//
// A tune is {title, tempo, notes: [[midi or null, beats], ...]}, beats in
// quarter notes, as the server's music module sends it.

const SMPLR_URL = "/static/vendor/smplr/index.mjs";
const SAMPLES_URL = "/static/piano";
const VELOCITY = 90;
const LOWEST = 60, HIGHEST = 83;       // the samples cover C4-B5
const WAIT_FOR_SAMPLES_MS = 2500;      // then the synth plays this tune instead
const LEAD_IN = 0.08;                  // seconds before the first note
const LEGATO = 0.92;                   // a note sounds for this part of its length

let ctx = null, out = null, piano = null, loading = null;
let current = null;  // {timers, voices, finish} of the tune playing now

function context() {
  if (ctx) return ctx;
  const AC = window.AudioContext || window.webkitAudioContext;
  if (!AC) return null;
  ctx = new AC();
  const compressor = ctx.createDynamicsCompressor();
  out = ctx.createGain();
  out.gain.value = 0.9;
  out.connect(compressor).connect(ctx.destination);
  return ctx;
}

// The shared audio context and output (for sound effects), or null.
export function audio() {
  const c = context();
  return c ? { ctx: c, out } : null;
}

// Call from a button press or key press: browsers only start audio after one.
export function unlockMusic() {
  const c = context();
  if (c && c.state === "suspended") c.resume().catch(() => {});
}

// Starts loading the samples (about 1.4 MB, once). Resolves to true when ready.
export function preloadMusic() {
  if (loading) return loading;
  const c = context();
  if (!c) return (loading = Promise.resolve(false));
  const notes = [];
  for (let m = LOWEST; m <= HIGHEST; m++) notes.push(m);
  loading = import(SMPLR_URL)
    .then(async ({ SplendidGrandPiano }) => {
      const instrument = SplendidGrandPiano(c, {
        baseUrl: SAMPLES_URL, formats: ["ogg"], velocity: VELOCITY, decayTime: 0.4,
        notesToLoad: { notes, velocityRange: [VELOCITY, VELOCITY] }, destination: out,
      });
      await instrument.ready;
      piano = instrument;
      return true;
    })
    .catch((err) => { console.warn("Piano samples not loaded; using the built-in synth.", err); return false; });
  return loading;
}

// ---------------------------------------------------------------- fallback synth
// One oscillator with a few soft harmonics and a piano-like fading envelope.
let wave = null;
function synthNote(midi, when, length) {
  if (!wave) {
    const harmonics = [0, 1, 0.5, 0.25, 0.14, 0.07, 0.03];
    wave = ctx.createPeriodicWave(new Float32Array(harmonics.length), new Float32Array(harmonics));
  }
  const osc = ctx.createOscillator();
  osc.setPeriodicWave(wave);
  osc.frequency.value = 440 * 2 ** ((midi - 69) / 12);
  const gain = ctx.createGain();
  const g = gain.gain;
  g.setValueAtTime(0.0001, when);
  g.exponentialRampToValueAtTime(0.3, when + 0.01);
  g.exponentialRampToValueAtTime(0.08, when + Math.max(0.05, length));
  g.exponentialRampToValueAtTime(0.0001, when + length + 0.25);
  osc.connect(gain).connect(out);
  osc.start(when);
  osc.stop(when + length + 0.3);
  return { stop: () => { try { osc.stop(); } catch (e) { /* not started yet */ } } };
}

// ---------------------------------------------------------------- playing

/** Stop the tune that is playing, if any. */
export function stopMusic() {
  if (!current) return;
  const { timers, voices, finish } = current;
  current = null;
  timers.forEach(clearTimeout);
  voices.forEach((v) => v.stop());
  if (piano) piano.stop();
  finish();
}

export const isPlaying = () => current !== null;

/**
 * Play a tune. onNote(i) is called as note i starts (-1 at the end).
 * Resolves when the tune has finished or was stopped.
 */
export async function playTune(tune, onNote = () => {}) {
  stopMusic();
  const c = context();
  if (!c || !tune || !Array.isArray(tune.notes)) return;
  unlockMusic();
  const ready = preloadMusic();
  const me = { timers: [], voices: [], finish: () => {} };
  current = me;
  await Promise.race([ready, new Promise((r) => setTimeout(r, WAIT_FOR_SAMPLES_MS))]);
  if (current !== me) return;  // stopped while the samples were loading

  return new Promise((resolve) => {
    me.finish = () => { onNote(-1); resolve(); };
    const beat = 60 / (Number(tune.tempo) || 100);
    const start = c.currentTime + LEAD_IN;
    let t = 0;
    tune.notes.forEach(([midi, beats], i) => {
      const length = Math.max(0.02, Number(beats) * beat);
      if (Number.isInteger(midi)) {
        const when = start + t, sounding = length * LEGATO;
        if (piano) piano.start({ note: midi, velocity: VELOCITY, time: when, duration: sounding });
        else me.voices.push(synthNote(midi, when, sounding));
      }
      me.timers.push(setTimeout(() => onNote(i), (LEAD_IN + t) * 1000));
      t += length;
    });
    me.timers.push(setTimeout(() => {
      if (current === me) { current = null; me.finish(); }
    }, (LEAD_IN + t + 0.3) * 1000));
  });
}

// ---------------------------------------------------------------- note names
// Czech children learn c¹ d¹ … h¹ c² on the recorder (H is the English B,
// and B is B flat); in English: C4 D4 … B4 C5.
const CS = ["c", "cis", "d", "dis", "e", "f", "fis", "g", "gis", "a", "b", "h"];
const EN = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"];
const SUP = ["⁰", "¹", "²", "³", "⁴"];

export function noteName(midi, lang) {
  if (!Number.isInteger(midi)) return lang === "cs" ? "pauza" : "rest";
  const octave = Math.floor(midi / 12) - 1;
  if (lang === "cs") return CS[midi % 12] + (SUP[octave - 3] || "");
  return EN[midi % 12] + octave;
}
