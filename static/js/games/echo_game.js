// Bubble echo's page part: a row of singing bubbles, low to high like piano keys.
// The page plays the sequence the server sends (only the part for this round),
// lights the bubbles up (unless "ears only"), and sends each tap to the server
// (echo_game.py), which checks it. Keys: 1–8 tap a bubble, R plays it again.
// The window around it, the moves and the end are in game.js.

import { playTune, preloadMusic, unlockMusic, stopMusic, noteName } from "../music.js";
import { bubbleSvg } from "./memory_game.js";

const FIRST_MS = 800;    // after the window opens, before the first sequence
const NEXT_MS = 900;     // after a round or a mistake, before the sequence plays again
const GAP = 0.15;        // a short silence after each note (part of a beat), so repeats are heard
// Low notes are warm and big, high notes light and small.
const COLORS = ["#e11d48", "#f97316", "#eab308", "#22c55e", "#14b8a6", "#3b82f6", "#8b5cf6", "#ec4899"];

const colorsFor = (n) => Array.from({ length: n }, (_, i) => COLORS[Math.round(i * (COLORS.length - 1) / Math.max(n - 1, 1))]);

function light(el, ms) {
  if (!el) return;
  el.classList.remove("lit");
  void el.offsetWidth;  // restart the glow for the same bubble twice in a row
  el.classList.add("lit");
  clearTimeout(el._off);
  el._off = setTimeout(() => el.classList.remove("lit"), ms);
}

function bubbles(body) { return [...body.querySelectorAll(".eg-bubble")]; }

function setStatus(body, text) { body.querySelector(".eg-status").textContent = text; }

// Plays the round's sequence; the child can tap once it has finished.
async function playSequence(body, game, t) {
  const s = body._eg;
  const token = ++s.token;
  s.listening = true;
  refreshButtons(body, game, t);
  setStatus(body, game.ears_only ? t.echo.listenEars : t.echo.listen);
  const beatMs = game.note_ms;
  const notes = [];
  game.play.forEach((i, k) => {
    const beats = game.beats[k] || 1;
    notes.push([game.notes[i], beats * (1 - GAP)], [null, beats * GAP]);
  });
  const els = bubbles(body);
  await playTune({ tempo: 60000 / beatMs, notes }, (n) => {
    if (!body.isConnected) { stopMusic(); return; }
    if (n < 0 || n % 2 || game.ears_only) return;
    const k = n / 2;
    light(els[game.play[k]], (game.beats[k] || 1) * beatMs * 0.8);
  });
  if (token !== s.token || !body.isConnected) return;
  s.listening = false;
  s.at = 0;
  setStatus(body, t.echo.yourTurn(game.round));
  refreshButtons(body, game, t);
}

function schedule(body, game, t, ms) {
  const s = body._eg;
  const token = ++s.token;
  s.listening = true;   // no tapping while waiting for the sequence
  refreshButtons(body, game, t);
  setTimeout(() => { if (token === s.token && body.isConnected) playSequence(body, game, t); }, ms);
}

// The reward: the whole song, with the bubbles lighting up where they have the note.
async function playReward(body, game) {
  const els = bubbles(body);
  const tune = game.tune;
  const beatMs = 60000 / tune.tempo;
  await new Promise((r) => setTimeout(r, 600));
  if (!body.isConnected) return;
  playTune(tune, (n) => {
    if (!body.isConnected) { stopMusic(); return; }
    if (n < 0) return;
    const [midi, beats] = tune.notes[n];
    const i = game.notes.indexOf(midi);
    if (i >= 0) light(els[i], beats * beatMs * 0.8);
  });
}

function refreshButtons(body, game, t) {
  const s = body._eg;
  const playing = game.status === "playing";
  bubbles(body).forEach((b) => { b.disabled = !playing; b.classList.toggle("wait", s.listening); });
  const replay = body.querySelector(".eg-replay");
  const left = game.replays_left;
  replay.textContent = left === null || left === undefined ? t.echo.replay : t.echo.replayLeft(left);
  replay.disabled = !playing || s.listening || left === 0;
}

function tap(body, i) {
  const s = body._eg, game = s.game;
  if (!game || game.status !== "playing" || s.listening) return;
  const el = bubbles(body)[i];
  if (!el) return;
  unlockMusic();
  playTune({ tempo: 60000 / game.note_ms, notes: [[game.notes[i], 0.9]] });
  light(el, game.note_ms * 0.7);
  s.move({ tap: i, at: s.at, round: game.round });
  s.at += 1;
}

export default {
  subtitle(game, t) {
    const level = t.echo.levels[game.level] || game.level;
    const title = game.song_title ? game.song_title[t.lang] || game.song_title.en : "";
    return t.echo.sub(level, game.song ? (title || t.echo.secretSong) : "", game.ears_only);
  },

  result(game, t) {
    const next = game.next_level ? ` ${t.echo.next(t.echo.levels[game.next_level] || game.next_level)}` : "";
    const title = game.song_title ? game.song_title[t.lang] || game.song_title.en : "";
    if (game.status === "won") return (title ? t.echo.wonSong(title) : t.echo.won(game.goal)) + next;
    if (game.status === "lost") return t.echo.lost(game.best, game.goal) + next;
    return "";
  },

  mount(body, game, t, move) {
    body.innerHTML = '<div class="echo-game"><div class="eg-top"><div class="eg-lives"></div>' +
      '<div class="eg-progress"></div></div><div class="eg-status" aria-live="polite"></div>' +
      '<div class="eg-bubbles"></div><button type="button" class="eg-replay"></button></div>';
    body._eg = { move, at: 0, token: 0, listening: true, game };
    preloadMusic();
    const lives = body.querySelector(".eg-lives");
    for (let i = 0; i < (game.max_lives || 3); i++) {
      const b = document.createElement("span");
      b.className = "eg-life";
      b.innerHTML = bubbleSvg(["#93c5fd", "#f9a8d4", "#a3e635", "#fde047", "#c084fc"][i % 5], "happy");
      lives.append(b);
    }
    const row = body.querySelector(".eg-bubbles");
    const n = game.notes.length, colors = colorsFor(n);
    row.style.setProperty("--n", n);
    game.notes.forEach((midi, i) => {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "eg-bubble";
      b.style.setProperty("--c", colors[i]);
      b.style.setProperty("--s", String(1 - 0.32 * i / Math.max(n - 1, 1)));  // low = big
      b.innerHTML = '<span class="eg-ball"><span class="eg-shine"></span></span><span class="eg-note"></span>';
      b.querySelector(".eg-note").textContent = noteName(midi, t.lang);
      b.setAttribute("aria-label", t.echo.bubble(i + 1, noteName(midi, t.lang)));
      b.addEventListener("pointerdown", (e) => { e.preventDefault(); tap(body, i); });
      // Enter or space on a bubble in focus (a click with no pointer: detail 0).
      b.addEventListener("click", (e) => { if (e.detail === 0) tap(body, i); });
      row.append(b);
    });
    body.querySelector(".eg-replay").addEventListener("click", () => {
      const s = body._eg;
      if (!s.listening && s.game.status === "playing") move({ replay: true, round: s.game.round });
    });
  },

  update(body, game, t) {
    const s = body._eg;
    s.game = game;
    body.querySelector(".echo-game").className = `echo-game ${game.status}${game.ears_only ? " ears" : ""}`;
    body.querySelectorAll(".eg-life").forEach((b, i) => b.classList.toggle("popped", i >= game.lives));
    body.querySelector(".eg-lives").setAttribute("aria-label", t.echo.lives(game.lives, game.max_lives));
    body.querySelector(".eg-progress").textContent = t.echo.progress(game.round, game.goal);
    const last = game.last || {};
    if (last.stale) { refreshButtons(body, game, t); return; }

    if (last.wrong !== undefined) {
      const el = bubbles(body)[last.wrong];
      if (el) { el.classList.remove("wobble"); void el.offsetWidth; el.classList.add("wobble"); }
      s.at = 0;
    }
    if (game.status === "won") {
      s.token++;
      s.listening = false;
      setStatus(body, "");
      if (game.tune) playReward(body, game);
    } else if (game.status === "lost") {
      s.token++;
      setStatus(body, "");
    } else if (last.play) {
      s.at = 0;
      const ms = last.replay ? 150 : last.round_done ? NEXT_MS : last.wrong !== undefined ? NEXT_MS : FIRST_MS;
      if (last.round_done) setStatus(body, t.echo.good);
      else if (last.wrong !== undefined) setStatus(body, t.echo.oops);
      schedule(body, game, t, ms);
      return;
    } else if (last.wrong !== undefined) {
      setStatus(body, t.echo.oopsReplay);
    }
    refreshButtons(body, game, t);
  },

  key(e, game) {
    const body = document.querySelector(".game-window .gw-body");
    if (!body || !body._eg) return false;
    if (/^[1-8]$/.test(e.key)) { tap(body, Number(e.key) - 1); return true; }
    if (e.key === "r" || e.key === "R") { body.querySelector(".eg-replay").click(); return true; }
    if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
      const list = bubbles(body);
      const i = list.indexOf(document.activeElement);
      const next = i < 0 ? 0 : (i + (e.key === "ArrowRight" ? 1 : -1) + list.length) % list.length;
      list[next]?.focus();
      return true;
    }
    return false;
  },
};
