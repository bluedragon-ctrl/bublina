// Start-up, talk state, settings, audio, recording and sending questions.
import { UI } from "./i18n.js";
import { setEmotion, setTalkState, setupLipSync, resumeLipSync, startLipSync } from "./face.js";
import { addBubble, removeBubble, clearChat, addToolCard, addReplay, addCorrection } from "./chat.js";
import { openGame, isGameOpen } from "./game.js";
import { bubbleSvg } from "./games/memory_game.js";
import { startSky, setSkyMode, timeOfDay } from "./sky.js";
import { playTune, stopMusic, unlockMusic, preloadMusic } from "./music.js";
import { playSounds, stopSounds, prepareSounds } from "./sounds.js";

const $ = (id) => document.getElementById(id);
const body = document.body, talk = $("talk"), player = $("player");
const textInput = $("text");
const MIN_RECORD_MS = 300, MAX_RECORD_MS = 30000;
const TOOL_PAUSE_MS = 600;  // time to notice each tool card before the answer appears
let t = UI.cs;
let config = { default_input: "voice", default_reply: "spoken", voice_available: true, speech_available: true };
let mode = { input: "voice", reply: "spoken", sky: "live" };
// Who Bublina is (prompts/personas/ on the server) and the level, sent with every turn.
let persona = null;   // the persona from /api/config
let level = "";       // its level id ("" without levels)
let state = "idle";

// ---------------------------------------------------------------- storage
const store = {
  get(key) { try { return window.localStorage.getItem(key); } catch (e) { return null; } },
  set(key, value) { try { window.localStorage.setItem(key, value); } catch (e) { /* private mode */ } },
};

// ---------------------------------------------------------------- state
function setState(next) {
  state = next;
  body.dataset.state = next;
  $("talk-label").textContent = next === "idle" ? t.talk : t[next];
  talk.disabled = next === "thinking";
  $("send").disabled = next === "thinking" || next === "listening";
  setTalkState(next);
}

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const assistantName = () => config.assistant_name || "Bublina";

// ---------------------------------------------------------------- settings
function effectiveMode() {
  return {
    input: mode.input === "voice" && !config.voice_available ? "text" : mode.input,
    reply: mode.reply === "spoken" && !config.speech_available ? "text" : mode.reply,
    sky: mode.sky,
  };
}
function applyMode() {
  const m = effectiveMode();
  body.classList.toggle("text-input", m.input === "text");
  document.querySelectorAll('#settings input').forEach((el) => {
    el.checked = m[el.name] === el.value;
    el.disabled = (el.value === "voice" && !config.voice_available) ||
                  (el.value === "spoken" && !config.speech_available);
  });
  $("settings-note").textContent = (!config.voice_available || !config.speech_available)
    ? "Voice needs ELEVENLABS_API_KEY and ELEVENLABS_VOICE_ID in .env." : "";
}
document.querySelectorAll('#settings input').forEach((el) => el.addEventListener("change", () => {
  mode[el.name] = el.value;
  store.set("bublina." + el.name, el.value);
  applyMode();
  if (el.name === "sky") setSkyMode(mode.sky);
}));
$("gear").addEventListener("click", (e) => {
  e.stopPropagation();
  showGameMenu(false);
  showPersonaMenu(false);
  $("settings").classList.toggle("open");
});
document.addEventListener("click", (e) => {
  if (!$("settings").contains(e.target)) $("settings").classList.remove("open");
  if (!$("game-menu").contains(e.target)) showGameMenu(false);
  if (!$("persona-menu").contains(e.target)) showPersonaMenu(false);
});

// ---------------------------------------------------------------- audio out
// iOS/Safari only allow playback started from a user gesture: we "unlock" the
// single <audio> element on the first press and then reuse it.
const SILENCE = "data:audio/wav;base64,UklGRiQAAABXQVZFZm10IBAAAAABAAEAQB8AAEAfAAABAAgAZGF0YQAAAAA=";
let unlocked = false;
function unlockAudio() {
  unlockMusic();
  setupLipSync(player);
  resumeLipSync();
  if (unlocked) return;
  unlocked = true;
  player.src = SILENCE;
  player.play().catch(() => { unlocked = false; });
}
function stopSpeaking() {
  player.pause();
  player.removeAttribute("src");
  stopMusic();
  stopSounds();
  if (state === "speaking" || state === "playing") setState("idle");
}
// Every answer's audio is kept as a blob: URL so its replay button works;
// they are released on "new conversation".
let audioUrls = [];
function audioUrl(b64) {
  // A blob: URL (not data:) keeps the audio same-origin, so the analyser can read it.
  const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
  const url = URL.createObjectURL(new Blob([bytes], { type: "audio/mpeg" }));
  audioUrls.push(url);
  return url;
}
function releaseAudio() {
  audioUrls.forEach((u) => URL.revokeObjectURL(u));
  audioUrls = [];
}
function playUrl(url) {
  return new Promise((resolve) => {
    player.onended = player.onerror = () => resolve();
    player.src = url;
    setState("speaking");
    resumeLipSync();
    player.play().then(startLipSync).catch(() => resolve());
  }).then(() => { if (state === "speaking") setState("idle"); });
}
// Tunes from the music tool and sound effects from the sound tool: played after
// the spoken answer, and again from the play button on their tool card.
// start() plays and resolves when done; reset() puts the card's button back
// when nothing could be played.
const media = {
  async play(start, reset) {
    if (busy()) { reset(); return; }
    stopSpeaking();
    unlockAudio();
    setState("playing");
    await start();
    if (state === "playing") setState("idle");
  },
  playTune: (tune, onNote) => media.play(() => playTune(tune, onNote), () => onNote(-1)),
  playSounds: (list, onSound) => media.play(() => playSounds(list, onSound), () => onSound(-1)),
  stop: () => stopSpeaking(),
};

// The newest answer's replay, for the R key.
let replayLast = null;
const busy = () => state === "thinking" || state === "listening";

function replayButton(bubble, url) {
  const replay = () => {
    if (busy()) return;
    stopSpeaking();
    unlockAudio();
    playUrl(url);
  };
  addReplay(bubble, t.replay, replay);
  replayLast = replay;
}

// A text-only reply can still be heard: the server speaks it on request (only
// replies it gave this browser) and the audio is kept for the next press.
function readAloudButton(bubble, replyId) {
  let url = null, loading = false;
  const readAloud = async () => {
    if (busy() || loading) return;
    stopSpeaking();
    unlockAudio();
    if (!url) {
      loading = true;
      bubble.classList.add("loading");
      try {
        const res = await fetch("/api/speak", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ reply_id: replyId }),
        });
        const data = res.ok ? await res.json() : null;
        if (data && data.audio_base64) url = audioUrl(data.audio_base64);
      } catch (e) { console.error(e); }
      loading = false;
      bubble.classList.remove("loading");
      if (!url || busy()) return;
    }
    playUrl(url);
  };
  addReplay(bubble, t.readAloud, readAloud);
  replayLast = readAloud;
}

// ---------------------------------------------------------------- turns
async function handleResponse(res, pendingBubble) {
  let data;
  try { data = await res.json(); } catch (e) { data = { reply: t.oops, filtered: "error" }; }
  if (pendingBubble) {
    if (data.transcript) { pendingBubble.textContent = data.transcript; pendingBubble.classList.remove("pending"); }
    else removeBubble(pendingBubble);
  }
  // Correction cards go right under the child's words, before Bublina answers.
  if (!data.filtered) for (const fix of Array.isArray(data.corrections) ? data.corrections : []) addCorrection(fix, t);
  const calls = Array.isArray(data.tools) ? data.tools : [];
  if (calls.some((c) => c.music)) preloadMusic();  // loads while Bublina speaks
  for (const c of calls) if (c.sound) prepareSounds(c.sound.sounds);
  const toPlay = [];  // tunes and sounds, played after the answer in order
  for (const call of calls) {
    const play = addToolCard(call, t, assistantName(), { lang: data.language || t.lang, player: media });
    if (play) toPlay.push(play);
    await sleep(TOOL_PAUSE_MS);
  }
  const botBubble = addBubble("bot", data.reply || t.oops, data.filtered === "error" ? "oops" : "");
  setEmotion(data.emotion || "neutral");
  if (data.audio_base64) {
    const url = audioUrl(data.audio_base64);
    replayButton(botBubble, url);
    await playUrl(url);
  } else {
    if (data.reply_id) readAloudButton(botBubble, data.reply_id);
    setState("idle");
  }
  for (const play of toPlay) {
    if (state !== "idle") break;  // the child started something else
    await play();
  }
  // A new game opens its window once Bublina has said what it is.
  const game = calls.find((c) => c.game && c.game.status === "playing");
  if (game && state === "idle") {
    const lang = data.language || t.lang;
    openGame(game.game, t, { onEnd: () => endGame(lang) });
  }
}

// The game window closed: Bublina hears how it went and says something about it.
async function endGame(lang) {
  if (state === "thinking") return;
  stopSpeaking();
  unlockAudio();
  setState("thinking");
  try {
    const res = await fetch("/api/game/end", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ speak: effectiveMode().reply === "spoken", language: lang, ...personaChoice() }),
    });
    if (res.status === 409) { setState("idle"); return; }  // nothing to report
    await handleResponse(res, null);
  } catch (e) { console.error(e); oops(null); }
}

function oops(pendingBubble) {
  if (pendingBubble) removeBubble(pendingBubble);
  addBubble("bot", t.oops, "oops");
  setEmotion("surprised");
  setState("idle");
}

async function sendText(text) {
  text = text.trim();
  if (!text || state === "thinking") return;
  stopSpeaking();
  unlockAudio();
  setEmotion("neutral");
  addBubble("child", text);
  setState("thinking");
  try {
    const res = await fetch("/api/chat", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text, speak: effectiveMode().reply === "spoken", ...personaChoice() }),
    });
    await handleResponse(res, null);
  } catch (e) { console.error(e); oops(null); }
}

async function sendAudio(blob, ext) {
  const pending = addBubble("child", "…", "pending");
  setState("thinking");
  const form = new FormData();
  form.append("audio", blob, "speech." + ext);
  form.append("speak", effectiveMode().reply === "spoken" ? "true" : "false");
  const choice = personaChoice();
  form.append("persona", choice.persona);
  form.append("level", choice.level);
  try {
    const res = await fetch("/api/voice", { method: "POST", body: form });
    await handleResponse(res, pending);
  } catch (e) { console.error(e); oops(pending); }
}

$("textbox").addEventListener("submit", (e) => {
  e.preventDefault();
  const text = textInput.value;
  textInput.value = "";
  sendText(text);
});

// ---------------------------------------------------------------- recording
let recorder = null, stream = null, chunks = [], startedAt = 0, holding = false, maxTimer = null;

function pickMime() {
  if (!window.MediaRecorder) return null;
  const options = [["audio/webm;codecs=opus", "webm"], ["audio/webm", "webm"],
                   ["audio/mp4", "mp4"], ["audio/ogg;codecs=opus", "ogg"]];
  for (const [type, ext] of options) {
    if (MediaRecorder.isTypeSupported && MediaRecorder.isTypeSupported(type)) return { type, ext };
  }
  return { type: "", ext: "webm" };
}

async function startRecording() {
  if (holding || state === "thinking") return;
  holding = true;
  stopSpeaking();
  unlockAudio();
  setEmotion("neutral");
  const mime = pickMime();
  if (!mime || !navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    holding = false; addBubble("bot", t.mic, "oops"); return;
  }
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
  } catch (e) {
    console.error(e); holding = false; addBubble("bot", t.mic, "oops"); return;
  }
  if (!holding) { releaseMic(); return; } // let go before the mic was ready
  chunks = [];
  recorder = new MediaRecorder(stream, mime.type ? { mimeType: mime.type } : undefined);
  recorder.ondataavailable = (e) => { if (e.data && e.data.size) chunks.push(e.data); };
  recorder.onstop = () => {
    const duration = Date.now() - startedAt;
    const type = recorder.mimeType || mime.type || "audio/webm";
    releaseMic();
    if (duration < MIN_RECORD_MS || !chunks.length) { setState("idle"); return; }
    sendAudio(new Blob(chunks, { type }), type.includes("mp4") ? "mp4" : type.includes("ogg") ? "ogg" : "webm");
  };
  startedAt = Date.now();
  recorder.start();
  setState("listening");
  maxTimer = setTimeout(stopRecording, MAX_RECORD_MS);
}

function stopRecording() {
  holding = false;
  clearTimeout(maxTimer);
  if (recorder && recorder.state === "recording") recorder.stop();
}

function releaseMic() {
  if (stream) stream.getTracks().forEach((tr) => tr.stop());
  stream = null;
}

talk.addEventListener("pointerdown", (e) => { e.preventDefault(); talk.setPointerCapture?.(e.pointerId); startRecording(); });
talk.addEventListener("pointerup", stopRecording);
talk.addEventListener("pointercancel", stopRecording);
talk.addEventListener("contextmenu", (e) => e.preventDefault());

// Space bar = push-to-talk, except while typing in a text field.
const typing = () => ["INPUT", "TEXTAREA"].includes(document.activeElement?.tagName) &&
                     document.activeElement.type !== "radio";
document.addEventListener("keydown", (e) => {
  if (e.code !== "Space" || typing() || effectiveMode().input !== "voice") return;
  e.preventDefault();
  if (!e.repeat) startRecording();
});
document.addEventListener("keyup", (e) => {
  if (e.code !== "Space" || typing() || effectiveMode().input !== "voice") return;
  e.preventDefault();
  stopRecording();
});
window.addEventListener("blur", stopRecording);

// R = hear the last answer again (pressing it while she speaks starts it over).
document.addEventListener("keydown", (e) => {
  if (e.code !== "KeyR" || e.repeat || typing() || e.ctrlKey || e.metaKey || e.altKey) return;
  if (replayLast) { e.preventDefault(); replayLast(); }
});

// ---------------------------------------------------------------- greeting
// Bublina's first line in the chat. It only lives in the page: it is not sent
// to Claude and does not count as a turn.
function greet() {
  const line = (persona && persona.greeting) || t.greeting[timeOfDay()] || t.greeting.day;
  addBubble("bot", line, "greeting");
}

// ---------------------------------------------------------------- game menu
// The child picks a game here and it starts at once, without asking Claude (no
// turn, nothing spent). When the window closes, Bublina says a fixed line.
const LETTER_ICON = '<svg viewBox="0 0 40 40" aria-hidden="true"><rect x="6" y="5" width="28" height="30" rx="5" fill="#fff" ' +
  'stroke="#a8790f" stroke-width="2.5"/><text x="20" y="28" text-anchor="middle" font-size="21" font-weight="700" ' +
  'fill="#2b2350" font-family="sans-serif">A</text></svg>';
const PONG_ICON = '<svg viewBox="0 0 40 40" aria-hidden="true"><rect x="9" y="4" width="22" height="6" rx="3" fill="#ff8fb8"/>' +
  '<circle cx="23" cy="20" r="6" fill="#bfdbfe" stroke="#fff" stroke-width="2"/>' +
  '<rect x="9" y="30" width="22" height="6" rx="3" fill="#60a5fa"/></svg>';
const GAME_MENU = [
  { kind: "word_game", label: "word_game", icon: () => LETTER_ICON },
  { kind: "memory_game", label: "memory_easy", options: { level: "easy" }, icon: () => bubbleSvg("#93c5fd", "happy") },
  { kind: "memory_game", label: "memory_normal", options: { level: "normal" },
    icon: () => bubbleSvg("#c084fc", "cool") + bubbleSvg("#c084fc", "wink") },
  { kind: "pong", label: "pong_easy", options: { level: "easy" }, icon: () => PONG_ICON },
  { kind: "pong", label: "pong_normal", options: { level: "normal" }, icon: () => PONG_ICON + PONG_ICON },
  // Games with a ladder of levels: one entry, a row of level chips under it (a chip
  // starts that level; the entry starts the last one picked), and on/off chips.
  { kind: "number_bubbles", label: "numbers", icon: () => NUMBERS_ICON, chips: "numbers",
    levels: ["count_10", "add_10", "addsub_10", "addsub_20", "tens_100", "addsub_100",
             "times_easy", "times_all", "divide", "muldiv_mix"], defaultLevel: "add_10" },
  { kind: "echo_game", label: "echo", icon: () => ECHO_ICON, chips: "echo",
    levels: ["tiny", "easy", "normal", "hard", "expert"], defaultLevel: "easy",
    toggles: [{ id: "song", label: "song" },
              { id: "ears_only", label: "ears", from: "normal" }] },  // ears only: from level normal up
];
const NUMBERS_ICON = '<svg viewBox="0 0 40 40" aria-hidden="true"><circle cx="13" cy="15" r="10" fill="#93c5fd" stroke="#fff" stroke-width="2"/>' +
  '<circle cx="28" cy="25" r="10" fill="#f9a8d4" stroke="#fff" stroke-width="2"/>' +
  '<text x="13" y="20" text-anchor="middle" font-size="13" font-weight="700" fill="#2b2350" font-family="sans-serif">2</text>' +
  '<text x="28" y="30" text-anchor="middle" font-size="13" font-weight="700" fill="#2b2350" font-family="sans-serif">+</text></svg>';
const ECHO_ICON = '<svg viewBox="0 0 40 40" aria-hidden="true"><circle cx="9" cy="25" r="7.5" fill="#e11d48" stroke="#fff" stroke-width="2"/>' +
  '<circle cx="21" cy="23" r="6.5" fill="#eab308" stroke="#fff" stroke-width="2"/>' +
  '<circle cx="32" cy="21" r="5.5" fill="#3b82f6" stroke="#fff" stroke-width="2"/>' +
  '<path d="M19 4v10.5a3 3 0 1 1-2-2.8V4h7v3h-5z" fill="#2b2350"/></svg>';

// The level and on/off chips the child last picked for a game, remembered in this browser.
function menuOptions(item) {
  const saved = store.get("bublina.game." + item.kind);
  let opts = {};
  try { opts = JSON.parse(saved) || {}; } catch (e) { opts = {}; }
  if (!item.levels.includes(opts.level)) opts.level = item.defaultLevel;
  for (const tg of item.toggles || []) {
    opts[tg.id] = opts[tg.id] === true && toggleShown(item, tg, opts.level);
  }
  return opts;
}
const toggleShown = (item, tg, lvl) => !tg.from || item.levels.indexOf(lvl) >= item.levels.indexOf(tg.from);
const saveOptions = (item, opts) => store.set("bublina.game." + item.kind, JSON.stringify(opts));

function chipRow(label) {
  const row = document.createElement("div");
  row.className = "pm-levels";
  if (label) {
    const l = document.createElement("span");
    l.className = "pm-label";
    l.textContent = label;
    row.append(l);
  }
  return row;
}

function chip(text, on, onClick) {
  const c = document.createElement("button");
  c.type = "button";
  c.setAttribute("role", "menuitemradio");
  c.setAttribute("aria-checked", String(on));
  c.classList.toggle("on", on);
  c.textContent = text;
  c.addEventListener("click", onClick);
  return c;
}

// The chips under a game with levels.
function levelChips(menu, item) {
  const opts = menuOptions(item);
  const texts = t[item.chips];
  const row = chipRow(t.menu.level);
  for (const lvl of item.levels) {
    row.append(chip(texts.chips ? texts.chips[lvl] : texts.levels[lvl], lvl === opts.level, () => {
      const next = { ...menuOptions(item), level: lvl };
      saveOptions(item, next);
      startMenuGame({ ...item, options: menuOptions(item) });
    }));
  }
  menu.append(row);
  const toggles = (item.toggles || []).filter((tg) => toggleShown(item, tg, opts.level));
  if (!toggles.length) return;
  const extra = chipRow("");
  for (const tg of toggles) {
    const c = chip(t.menu[tg.label], opts[tg.id], (e) => {
      e.stopPropagation();  // keep the menu open: only switches the option
      saveOptions(item, { ...menuOptions(item), [tg.id]: !opts[tg.id] });
      buildGameMenu();
    });
    c.setAttribute("role", "menuitemcheckbox");
    extra.append(c);
  }
  menu.append(extra);
}

function showMenu(menuId, buttonId, open) {
  const menu = $(menuId);
  if (open && window.innerWidth > 520) {  // under its button (on a phone: full width, see base.css)
    menu.style.right = `${Math.max(window.innerWidth - $(buttonId).getBoundingClientRect().right, 8)}px`;
  } else menu.style.right = "";
  menu.classList.toggle("open", open);
  $(buttonId).setAttribute("aria-expanded", String(open));
}
const showGameMenu = (open) => showMenu("game-menu", "games", open);
const showPersonaMenu = (open) => showMenu("persona-menu", "persona", open);

function buildGameMenu() {
  const items = GAME_MENU.filter((g) => (config.games || []).includes(g.kind));
  $("games").hidden = !items.length;
  const menu = $("game-menu");
  menu.replaceChildren();
  const title = document.createElement("div");
  title.className = "gm-title";
  title.textContent = t.menu.title;
  menu.append(title);
  for (const item of items) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.setAttribute("role", "menuitem");
    btn.innerHTML = `<span class="gm-icon">${item.icon()}</span><span></span>`;
    btn.lastChild.textContent = t.menu[item.label];
    btn.addEventListener("click", () => startMenuGame(item.levels ? { ...item, options: menuOptions(item) } : item));
    menu.append(btn);
    if (item.levels) levelChips(menu, item);
  }
}

async function startMenuGame(item) {
  showGameMenu(false);
  if (busy() || isGameOpen()) return;
  stopSpeaking();
  unlockAudio();
  const lang = (persona && persona.language) || t.lang;  // the English teacher picks English words
  try {
    const res = await fetch("/api/game/start", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ kind: item.kind, options: item.options || {}, language: lang, ...personaChoice() }),
    });
    const data = await res.json();
    if (res.ok && data.game) openGame(data.game, t, { onEnd: () => endGame(lang) });
  } catch (e) { console.error(e); }
}

$("games").addEventListener("click", (e) => {
  e.stopPropagation();
  $("settings").classList.remove("open");
  showPersonaMenu(false);
  showGameMenu(!$("game-menu").classList.contains("open"));
});

// ---------------------------------------------------------------- personas
// Bublina herself, or another persona such as the English teacher, each with its
// own prompt on the server. Another persona starts a new conversation; another
// level of the same persona just changes the next replies. Both are remembered.
const personas = () => config.personas || [];
const personaChoice = () => ({ persona: persona ? persona.id : "", level });
const personaTitle = (p) => (p.title && (p.title[t.lang] || p.title.en)) || p.id;

function storedLevel(p) {
  const levels = p.levels || [];
  const saved = store.get("bublina.level." + p.id);
  return levels.some((lv) => lv.id === saved) ? saved : (levels[0] ? levels[0].id : "");
}

function showPersona() {
  const list = personas();
  $("persona").hidden = list.length < 2;
  if (!persona) return;
  const lv = (persona.levels || []).find((x) => x.id === level);
  $("persona-icon").textContent = persona.icon || "";
  $("persona-label").textContent = personaTitle(persona) + (lv ? ` · ${lv.title}` : "");
  $("persona").title = t.persona.title;
  $("persona").setAttribute("aria-label", `${t.persona.title} ${$("persona-label").textContent}`);
  document.body.dataset.persona = persona.id;
  buildPersonaMenu();
}

function buildPersonaMenu() {
  const menu = $("persona-menu");
  menu.replaceChildren();
  const title = document.createElement("div");
  title.className = "gm-title";
  title.textContent = t.persona.title;
  menu.append(title);
  for (const p of personas()) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.setAttribute("role", "menuitemradio");
    btn.setAttribute("aria-checked", String(persona && p.id === persona.id));
    btn.classList.toggle("on", Boolean(persona && p.id === persona.id));
    btn.innerHTML = '<span class="gm-icon emoji" aria-hidden="true"></span><span></span>';
    btn.firstChild.textContent = p.icon || "";
    btn.lastChild.textContent = personaTitle(p);
    btn.addEventListener("click", () => pickPersona(p, storedLevel(p)));
    menu.append(btn);
    if ((p.levels || []).length) {
      const row = document.createElement("div");
      row.className = "pm-levels";
      const label = document.createElement("span");
      label.className = "pm-label";
      label.textContent = t.persona.level;
      row.append(label);
      const current = persona && p.id === persona.id ? level : null;
      for (const lv of p.levels) {
        const chip = document.createElement("button");
        chip.type = "button";
        chip.setAttribute("role", "menuitemradio");
        chip.setAttribute("aria-checked", String(lv.id === current));
        chip.classList.toggle("on", lv.id === current);
        chip.textContent = lv.title;
        chip.addEventListener("click", () => pickPersona(p, lv.id));
        row.append(chip);
      }
      menu.append(row);
    }
  }
}

function pickPersona(p, levelId) {
  showPersonaMenu(false);
  if (busy() || isGameOpen()) return;
  const changed = !persona || p.id !== persona.id;
  persona = p;
  level = levelId || "";
  store.set("bublina.persona", p.id);
  if (level) store.set("bublina.level." + p.id, level);
  showPersona();
  if (changed) newConversation();  // the server starts afresh too when it sees the new persona
}

$("persona").addEventListener("click", (e) => {
  e.stopPropagation();
  $("settings").classList.remove("open");
  showGameMenu(false);
  showPersonaMenu(!$("persona-menu").classList.contains("open"));
});

// ---------------------------------------------------------------- new conversation
async function newConversation() {
  stopSpeaking();
  setEmotion("neutral");
  clearChat();
  releaseAudio();
  replayLast = null;
  greet();
  try { await fetch("/api/reset", { method: "POST" }); } catch (e) { console.error(e); }
}
$("new").addEventListener("click", newConversation);

// ---------------------------------------------------------------- init

function applyLanguage(lang) {
  t = UI[lang] || UI.cs;
  document.documentElement.lang = lang;
  $("new-label").textContent = t.newConv;
  $("new").title = t.newConvTitle;
  $("games-label").textContent = t.menu.button;
  $("games").title = t.menu.title;
  $("games").setAttribute("aria-label", t.menu.button);
  buildGameMenu();
  showPersona();
  $("hint").innerHTML = t.hint;
  textInput.placeholder = t.placeholder;
  $("send").textContent = t.send;
  setState("idle");
}

mode.sky = store.get("bublina.sky") === "night" ? "night" : "live";
const skyReady = startSky(mode.sky);

(async () => {
  try {
    const res = await fetch("/api/config");
    config = await res.json();
  } catch (e) { console.error(e); }
  const savedPersona = store.get("bublina.persona");
  persona = personas().find((p) => p.id === savedPersona) || personas()[0] || null;
  level = persona ? storedLevel(persona) : "";
  document.title = config.assistant_name || "Bublina";
  $("title").textContent = config.assistant_name || "Bublina";
  applyLanguage(config.language === "en" ? "en" : "cs");
  mode.input = store.get("bublina.input") || config.default_input || "voice";
  mode.reply = store.get("bublina.reply") || config.default_reply || "spoken";
  applyMode();
  await skyReady;  // the greeting follows the real time of day
  greet();
})();
