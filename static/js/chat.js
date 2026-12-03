// The chat window: message rows, tool cards and replay buttons.

import { noteName } from "./music.js";

const chat = document.getElementById("chat");
const REPLAY_ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" ' +
  'stroke-linejoin="round" aria-hidden="true"><path d="M4 9v6h4l5 4V5L8 9z"/><path d="M16.5 8.5a5 5 0 0 1 0 7"/></svg>';
const KEEP_FRESH = 2;  // rows that stay fully visible when there is no question yet
const icon = (paths) => '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" ' +
  `stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${paths}</svg>`;
const TOOL_ICONS = {
  calculate: icon('<rect x="5" y="3" width="14" height="18" rx="2"/><path d="M8 7h8M8 12h.01M12 12h.01M16 12h.01' +
                  'M8 16h.01M12 16h.01M16 16h.01"/>'),
  random: icon('<rect x="4" y="4" width="16" height="16" rx="3"/><path d="M9 9h.01M15 9h.01M12 12h.01M9 15h.01M15 15h.01"/>'),
  convert: icon('<path d="M4 8h13l-3-3M20 16H7l3 3"/>'),
  days: icon('<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/>'),
  get_weather: icon('<circle cx="8" cy="8" r="3"/><path d="M8 2v1.5M2 8h1.5M3.8 3.8l1 1M12.2 3.8l-1 1"/>' +
                    '<path d="M9 20h8a4 4 0 0 0 0-8 5 5 0 0 0-9.5 1.6A3.2 3.2 0 0 0 9 20z"/>'),
  lookup_encyclopedia: icon('<path d="M4 4.5A1.5 1.5 0 0 1 5.5 3H20v16H5.5A1.5 1.5 0 0 0 4 20.5z"/>' +
                            '<path d="M4 20.5A1.5 1.5 0 0 0 5.5 22H20v-3"/><path d="M8 7h8M8 11h6"/>'),
  play_sound: icon('<path d="M4 9v6h4l5 4V5L8 9z"/><path d="M16 9a4 4 0 0 1 0 6M18.5 6.5a7.5 7.5 0 0 1 0 11"/>'),
  play_music: icon('<path d="M9 18V5l11-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="17" cy="16" r="3"/>'),
  word_game: icon('<rect x="2" y="14" width="5" height="6" rx="1"/><rect x="9.5" y="14" width="5" height="6" rx="1"/>' +
                  '<rect x="17" y="14" width="5" height="6" rx="1"/><circle cx="7" cy="6" r="3"/><circle cx="16" cy="7" r="2"/>'),
  draw_picture: icon('<path d="M4 20l4-1 11-11-3-3L5 16z"/><path d="M14 6l3 3"/>'),
  other: icon('<path d="M14.7 6.3a4 4 0 0 0-5.4 5.4L4 17l3 3 5.3-5.3a4 4 0 0 0 5.4-5.4l-2.5 2.5-2.5-2.5z"/>'),
};

// Each message is a row holding one bubble: Bublina's on the left, the child's on
// the right. Returns the bubble element.
export function addBubble(kind, text, extra) {
  const row = document.createElement("div");
  row.className = `row ${kind}`;
  const div = document.createElement("div");
  div.className = `bubble${extra ? " " + extra : ""}`;
  div.textContent = text;
  row.append(div);
  chat.appendChild(row);
  fadeOld();
  chat.scrollTop = chat.scrollHeight;
  return div;
}

export function removeBubble(bubble) {
  (bubble.closest(".row") || bubble).remove();
  fadeOld();
}

export function clearChat() {
  chat.innerHTML = "";
  keyboard = null;
}

// Everything from the latest question on stays bright (question, tool cards, answer).
function fadeOld() {
  const rows = Array.from(chat.querySelectorAll(".row"));
  let fresh = rows.map((r) => r.classList.contains("child")).lastIndexOf(true);
  if (fresh < 0) fresh = rows.length - KEEP_FRESH;
  rows.forEach((r, i) => r.classList.toggle("old", i < fresh));
}

// ---------------------------------------------------------------- tool cards
// Shows which tool Claude called, with what, and what came back: a friendly
// line on top and the real call underneath, the way programmers see it.
const pretty = (expr) => String(expr).replace(/\*\*/g, "^").replace(/\*/g, "×")
                                       .replace(/(^|[^/])\/(?!\/)/g, "$1÷");

function describeTool(call, t) {
  const input = call.input || {};
  if (call.name === "calculate") {
    const expr = String(input.expression || "").trim();
    let m = expr.match(/^random\(\s*(-?\d+)\s*,\s*(-?\d+)\s*\)$/);
    if (m) return { kind: "random", main: t.tool.randomMain(m[1], m[2], call.result) };
    m = expr.match(/^convert\(\s*(-?[\d.]+)\s*,\s*["']([^"']+)["']\s*,\s*["']([^"']+)["']\s*\)$/);
    if (m) return { kind: "convert", main: `${m[1]} ${m[2]} = ${call.result} ${m[3]}`, hideResult: true };
    m = expr.match(/^days_until\(\s*(\d+)\s*,\s*(\d+)\s*(?:,\s*\d+\s*)?\)$/);
    if (m) return { kind: "days", main: t.tool.daysMain(m[1], m[2], call.result) };
    return { kind: "calculate", main: `${pretty(expr)} = ${call.result}` };
  }
  if (call.name === "get_weather") return { kind: "get_weather", main: call.result };
  if (call.name === "lookup_encyclopedia") {
    // First line: "Title (description)"; the rest: the article's first paragraph.
    const [head, ...rest] = String(call.result || "").split("\n");
    return { kind: "lookup_encyclopedia", main: head, text: rest.join(" ").trim(), hideResult: true };
  }
  if (call.name === "draw_picture") {
    const title = String(input.title || "").trim();
    return { kind: "draw_picture", main: title && title !== "?" ? title : "", picture: call.picture, hideResult: true };
  }
  if (call.name === "play_music") {
    const title = String(input.title || "").trim();
    const secret = title === "?";
    // In a guessing game the song's id would give the answer away.
    const args = secret && input.song ? { ...input, song: "?" } : input;
    return { kind: "play_music", main: secret ? "" : title, music: call.music, args, hideResult: true };
  }
  if (call.name === "play_sound") {
    const guess = Boolean(call.sound && call.sound.guess);
    // In a guessing game the sound's id would give the answer away.
    const args = guess ? { ...input, sounds: (input.sounds || []).map(() => "?") } : input;
    return { kind: "play_sound", main: "", sound: call.sound, args, hideResult: true };
  }
  if (call.name === "word_game") {
    const g = call.game || {};
    let main = g.hint ? t.game.hint(g.hint) : "";
    if (g.status === "won") main = t.game.won;
    else if (g.status === "lost") main = t.game.lost;
    else if (g.status === "given_up") main = t.game.givenUp;
    return { kind: "word_game", main, game: call.game, hideResult: true };
  }
  return { kind: "other", main: call.result };
}

const PLAY_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 4l13 8-13 8z" fill="currentColor"/></svg>';
const STOP_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="6" y="6" width="12" height="12" rx="2" fill="currentColor"/></svg>';

// The tune's notes, named the way the child learns them, light up as they play.
function addMusic(card, tune, t, lang, player) {
  const box = document.createElement("div");
  box.className = "tool-music";
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "tool-play";
  btn.title = t.tool.play;
  btn.setAttribute("aria-label", t.tool.play);
  btn.innerHTML = PLAY_ICON;
  const notes = document.createElement("div");
  notes.className = "tool-notes";
  const spans = (tune.notes || []).map(([midi]) => {
    const span = document.createElement("span");
    span.textContent = Number.isInteger(midi) ? noteName(midi, lang) : "·";
    notes.append(span);
    return span;
  });
  let lit = null;
  const onNote = (i) => {
    if (lit) lit.classList.remove("on");
    lit = spans[i] || null;
    if (lit) lit.classList.add("on");
    if (i < 0) { btn.innerHTML = PLAY_ICON; btn.classList.remove("playing"); }
  };
  const play = () => {
    btn.innerHTML = STOP_ICON;
    btn.classList.add("playing");
    return player.playTune(tune, onNote);
  };
  btn.addEventListener("click", () => {
    if (btn.classList.contains("playing")) player.stop();
    else play();
  });
  box.append(btn, notes);
  card.append(box);
  return play;
}

// One tile per sound (emoji and name) that lights up as it plays. In a
// guessing game the tiles show "?" until the child taps one to see the answer.
function addSounds(card, sound, t, lang, player) {
  const box = document.createElement("div");
  box.className = "tool-music tool-sounds";
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "tool-play";
  btn.title = t.tool.playSound;
  btn.setAttribute("aria-label", t.tool.playSound);
  btn.innerHTML = PLAY_ICON;
  const tiles = document.createElement("div");
  tiles.className = "tool-notes";
  const spans = (sound.sounds || []).map((s) => {
    const span = document.createElement("span");
    const name = (lang === "en" ? s.en : s.cs) || s.id;
    const show = () => { span.textContent = `${s.emoji} ${name}`; span.classList.remove("hidden"); };
    if (sound.guess) {
      span.textContent = "❓";
      span.classList.add("hidden");
      span.title = t.tool.reveal;
      span.addEventListener("click", show, { once: true });
    } else show();
    tiles.append(span);
    return span;
  });
  let lit = null;
  const onSound = (i) => {
    if (lit) lit.classList.remove("on");
    lit = spans[i] || null;
    if (lit) lit.classList.add("on");
    if (i < 0) { btn.innerHTML = PLAY_ICON; btn.classList.remove("playing"); }
  };
  const play = () => {
    btn.innerHTML = STOP_ICON;
    btn.classList.add("playing");
    return player.playSounds(sound.sounds, onSound);
  };
  btn.addEventListener("click", () => {
    if (btn.classList.contains("playing")) player.stop();
    else play();
  });
  box.append(btn, tiles);
  card.append(box);
  return play;
}

// ---------------------------------------------------------------- word game
// The board (a box per letter), the bubbles left (a wrong guess pops one) and,
// on the newest card only, a keyboard to tap letters instead of saying them.
const LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ".split("");
const base = (ch) => ch.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toUpperCase();
let keyboard = null;  // the newest game card's keyboard

const BUBBLE_SVG = '<svg viewBox="0 0 40 40" aria-hidden="true"><circle cx="20" cy="20" r="16" fill="#ff8fb8" ' +
  'fill-opacity=".85" stroke="#d63a78" stroke-width="2.5"/><ellipse cx="14" cy="13" rx="5" ry="3" ' +
  'transform="rotate(-30 14 13)" fill="#fff" opacity=".85"/></svg>';
const POPPED_SVG = '<svg viewBox="0 0 40 40" aria-hidden="true"><g stroke="#c4a9b8" stroke-width="2.5" stroke-linecap="round">' +
  '<path d="M20 8v6M20 26v6M8 20h6M26 20h6M11.5 11.5l4 4M24.5 24.5l4 4M28.5 11.5l-4 4M15.5 24.5l-4 4"/></g></svg>';

function addGame(card, game, t, onLetter) {
  const box = document.createElement("div");
  box.className = `game ${game.status || "playing"}`;
  const last = game.last || {};

  const board = document.createElement("div");
  board.className = "game-board";
  (game.board || []).forEach((ch, i) => {
    const cell = document.createElement("span");
    const shown = ch || (game.word ? game.word[i] : "");
    cell.textContent = shown || "";
    if (!ch && shown) cell.classList.add("missed");  // revealed after a lost game
    if (ch && last.letter && base(ch) === last.letter) cell.classList.add("new");
    board.append(cell);
  });
  board.setAttribute("aria-label", (game.board || []).map((ch) => ch || "_").join(" "));

  const bubbles = document.createElement("div");
  bubbles.className = "game-bubbles";
  bubbles.title = t.game.bubbles(game.bubbles, game.max);
  const left = Number(game.bubbles) || 0;
  const popNow = last.hit === false ? left : -1;  // the bubble this guess popped
  for (let i = 0; i < (Number(game.max) || 0); i++) {
    const b = document.createElement("span");
    b.className = i < left ? "b" : i === popNow ? "b popped popping" : "b popped";
    // The bubble that this guess popped bursts on top of its pop mark.
    b.innerHTML = i < left ? BUBBLE_SVG : POPPED_SVG + (i === popNow ? BUBBLE_SVG : "");
    bubbles.append(b);
  }

  box.append(board, bubbles);
  if ((game.wrong || []).length) {
    const wrong = document.createElement("div");
    wrong.className = "game-wrong";
    wrong.textContent = `${t.game.wrong}: ${game.wrong.join(", ")}`;
    box.append(wrong);
  }

  if (keyboard) { keyboard.remove(); keyboard = null; }
  if (game.status === "playing" && onLetter) {
    const keys = document.createElement("div");
    keys.className = "game-keys";
    const guessed = new Set(game.guessed || []);
    const wrong = new Set(game.wrong || []);
    for (const L of LETTERS) {
      const k = document.createElement("button");
      k.type = "button";
      k.textContent = L;
      if (guessed.has(L)) {
        k.disabled = true;
        k.classList.add(wrong.has(L) ? "no" : "yes");
      }
      k.addEventListener("click", () => onLetter(L));
      keys.append(k);
    }
    box.append(keys);
    keyboard = keys;
  }
  card.append(box);
}

// Returns a function that plays the card's tune or sounds, if it has any.
export function addToolCard(call, t, assistantName, { lang = "cs", player = null, onLetter = null } = {}) {
  const row = document.createElement("div");
  row.className = "row tool";
  const card = document.createElement("div");
  card.className = "toolcard" + (call.ok === false ? " err" : "");
  const info = describeTool(call, t);

  const head = document.createElement("div");
  head.className = "tool-head";
  const iconEl = document.createElement("span");
  iconEl.className = "icon";
  iconEl.innerHTML = TOOL_ICONS[info.kind] || TOOL_ICONS.other;
  const label = document.createElement("span");
  label.textContent = `${assistantName} ${t.tool.used}: ${t.tool[info.kind] || t.tool.other}`;
  const whyBtn = document.createElement("button");
  whyBtn.type = "button";
  whyBtn.className = "tool-why-btn";
  whyBtn.textContent = "?";
  whyBtn.title = t.tool.whyTitle;
  whyBtn.setAttribute("aria-label", t.tool.whyTitle);
  whyBtn.addEventListener("click", () => card.classList.toggle("why-open"));
  head.append(iconEl, label, whyBtn);
  const why = document.createElement("div");
  why.className = "tool-why";
  why.textContent = t.tool.why;

  const main = document.createElement("div");
  main.className = "tool-main";
  main.textContent = call.ok === false ? t.tool.failed : info.main;

  const text = document.createElement("div");
  text.className = "tool-text";
  if (call.ok !== false && info.text) text.textContent = info.text;

  const code = document.createElement("code");
  code.className = "tool-call";
  const args = Object.entries(info.args || call.input || {})
    .map(([k, v]) => `${k}=${JSON.stringify(v)}`).join(", ");
  // When the friendly lines already show the result, don't print it twice.
  const shown = call.ok !== false && (info.hideResult || info.main === call.result);
  code.textContent = `${call.name}(${args})` + (shown ? "" : ` → ${JSON.stringify(call.result)}`);

  card.append(head, why);
  if (main.textContent) card.append(main);
  if (call.ok !== false && info.picture) {
    // The server rebuilt the SVG from safe shapes; as an <img> it cannot run anything either.
    const img = document.createElement("img");
    img.className = "tool-picture";
    img.alt = info.main || t.tool.draw_picture;
    img.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(info.picture);
    card.append(img);
  }
  let play = null;
  if (call.ok !== false && info.music && player) play = addMusic(card, info.music, t, lang, player);
  if (call.ok !== false && info.sound && player) play = addSounds(card, info.sound, t, lang, player);
  if (call.ok !== false && info.game) {
    card.classList.add("gamecard");
    addGame(card, info.game, t, onLetter);
  }
  if (text.textContent) card.append(text);
  card.append(code);
  row.append(card);
  chat.appendChild(row);
  fadeOld();
  chat.scrollTop = chat.scrollHeight;
  return play;
}

export function addReplay(bubble, label, onClick) {
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "replay";
  btn.title = label;
  btn.setAttribute("aria-label", label);
  btn.innerHTML = REPLAY_ICON;
  btn.addEventListener("click", onClick);
  bubble.appendChild(btn);
}
