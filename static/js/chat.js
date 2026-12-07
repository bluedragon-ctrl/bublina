// The chat window: message rows, tool cards and replay buttons.

import { noteName } from "./music.js";
import { gameModule } from "./game.js";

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
  game: icon('<rect x="2" y="14" width="5" height="6" rx="1"/><rect x="9.5" y="14" width="5" height="6" rx="1"/>' +
                  '<rect x="17" y="14" width="5" height="6" rx="1"/><circle cx="7" cy="6" r="3"/><circle cx="16" cy="7" r="2"/>'),
  draw_picture: icon('<path d="M4 20l4-1 11-11-3-3L5 16z"/><path d="M14 6l3 3"/>'),
  edit_picture: icon('<path d="M4 20l4-1 11-11-3-3L5 16z"/><path d="M14 6l3 3"/>'),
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
}

// Everything from the latest question on stays bright (question, tool cards, answer).
function fadeOld() {
  const rows = Array.from(chat.querySelectorAll(".row"));
  let fresh = rows.map((r) => r.classList.contains("child")).lastIndexOf(true);
  if (fresh < 0) fresh = rows.length - KEEP_FRESH;
  rows.forEach((r, i) => r.classList.toggle("old", i < fresh));
}

// ---------------------------------------------------------------- correction cards
// The English teacher's "say it like this" card, under the child's own words.
// Never spoken: the spoken reply already says the right version.
export function addCorrection(fix, t) {
  const row = document.createElement("div");
  row.className = "row fix";
  const card = document.createElement("div");
  card.className = "fixcard";
  const head = document.createElement("div");
  head.className = "fix-head";
  head.textContent = t.fix.title;
  const line = document.createElement("div");
  line.className = "fix-line";
  const wrong = document.createElement("span");
  wrong.className = "fix-wrong";
  wrong.textContent = fix.wrong;
  wrong.title = t.fix.wrong;
  const arrow = document.createElement("span");
  arrow.className = "fix-arrow";
  arrow.setAttribute("aria-hidden", "true");
  arrow.textContent = "→";
  const right = document.createElement("span");
  right.className = "fix-right";
  right.textContent = fix.right;
  right.title = t.fix.right;
  line.append(wrong, arrow, right);
  card.append(head, line);
  if (fix.note) {
    const note = document.createElement("div");
    note.className = "fix-note";
    note.textContent = fix.note;
    card.append(note);
  }
  row.append(card);
  chat.appendChild(row);
  fadeOld();
  chat.scrollTop = chat.scrollHeight;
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
  if (call.name === "draw_picture" || call.name === "edit_picture") {
    const title = String(input.title || "").trim();
    return { kind: call.name, main: title && title !== "?" ? title : "", picture: call.picture, hideResult: true };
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
  const game = gameModule(call.game);
  if (game) {  // a game in a window (see game.js)
    return { kind: call.name, main: game.subtitle ? game.subtitle(call.game, t) : "",
             game: call.game, hideResult: true };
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

// Returns a function that plays the card's tune or sounds, if it has any.
export function addToolCard(call, t, assistantName, { lang = "cs", player = null } = {}) {
  const row = document.createElement("div");
  row.className = "row tool";
  const card = document.createElement("div");
  card.className = "toolcard" + (call.ok === false ? " err" : "");
  const info = describeTool(call, t);

  const head = document.createElement("div");
  head.className = "tool-head";
  const iconEl = document.createElement("span");
  iconEl.className = "icon";
  iconEl.innerHTML = TOOL_ICONS[info.kind] || (info.game ? TOOL_ICONS.game : TOOL_ICONS.other);
  const label = document.createElement("span");
  label.textContent = `${assistantName} ${t.tool.used}: ${t.tool[info.kind] || t.tool.other}`;
  // "?" shows the real call underneath, the way programmers see it.
  const detailsBtn = document.createElement("button");
  detailsBtn.type = "button";
  detailsBtn.className = "tool-details-btn";
  detailsBtn.textContent = "?";
  detailsBtn.title = t.tool.details;
  detailsBtn.setAttribute("aria-label", t.tool.details);
  detailsBtn.setAttribute("aria-expanded", "false");
  detailsBtn.addEventListener("click", () => {
    const open = card.classList.toggle("details-open");
    detailsBtn.setAttribute("aria-expanded", String(open));
  });
  head.append(iconEl, label, detailsBtn);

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

  card.append(head);
  if (main.textContent) card.append(main);
  if (call.ok !== false && info.picture) {
    // The server rebuilt the SVG from safe shapes; as an <img> it cannot run anything either.
    const img = document.createElement("img");
    img.className = "tool-picture";
    img.alt = info.main || t.tool.draw_picture;
    img.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(info.picture);
    img.addEventListener("click", () => img.classList.toggle("big"));  // tap to see the details
    card.append(img);
  }
  let play = null;
  if (call.ok !== false && info.music && player) play = addMusic(card, info.music, t, lang, player);
  if (call.ok !== false && info.sound && player) play = addSounds(card, info.sound, t, lang, player);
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
