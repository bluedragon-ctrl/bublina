// The word game: a window where the child guesses letters. Each letter is
// checked by the server (/api/game/guess) without asking Claude; only when the
// window closes does Bublina hear how it went (/api/game/end, in main.js).

const BUBBLE_SVG = '<svg viewBox="0 0 40 40" aria-hidden="true"><circle cx="20" cy="20" r="16" fill="#ff8fb8" ' +
  'fill-opacity=".85" stroke="#d63a78" stroke-width="2.5"/><ellipse cx="14" cy="13" rx="5" ry="3" ' +
  'transform="rotate(-30 14 13)" fill="#fff" opacity=".85"/></svg>';
const POPPED_SVG = '<svg viewBox="0 0 40 40" aria-hidden="true"><g stroke="#c4a9b8" stroke-width="2.5" stroke-linecap="round">' +
  '<path d="M20 8v6M20 26v6M8 20h6M26 20h6M11.5 11.5l4 4M24.5 24.5l4 4M28.5 11.5l-4 4M15.5 24.5l-4 4"/></g></svg>';
const LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ".split("");
const base = (ch) => ch.normalize("NFD").replace(/[̀-ͯ]/g, "").toUpperCase();

// The board (a box per letter), the bubbles left and the wrong letters.
// Used in the window and, smaller, on the tool card in the chat.
export function renderGame(box, game, t) {
  box.innerHTML = "";
  box.className = `game ${game.status || "playing"}`;
  const last = game.last || {};

  const board = document.createElement("div");
  board.className = "game-board";
  (game.board || []).forEach((ch, i) => {
    const cell = document.createElement("span");
    const shown = ch || (game.word ? game.word[i] : "");
    cell.textContent = shown || "";
    if (!ch && shown) cell.classList.add("missed");  // shown after a lost game
    if (ch && last.letter && last.hit && base(ch) === last.letter) cell.classList.add("new");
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

  const wrong = document.createElement("div");
  wrong.className = "game-wrong";
  wrong.textContent = (game.wrong || []).length ? `${t.game.wrong}: ${game.wrong.join(", ")}` : "";
  box.append(wrong);
}

// ---------------------------------------------------------------- the window
let current = null;  // { game, t, onChange, onEnd, el, busy }

export const isGameOpen = () => current !== null;

function draw() {
  const { game, t, el } = current;
  el.querySelector(".gw-hint").textContent = game.hint ? t.game.hint(game.hint) : "";
  renderGame(el.querySelector(".game"), game, t);
  const guessed = new Set(game.guessed || []), wrong = new Set(game.wrong || []);
  el.querySelectorAll(".game-keys button").forEach((k) => {
    const L = k.dataset.letter;
    k.disabled = guessed.has(L) || game.status !== "playing";
    k.classList.toggle("yes", guessed.has(L) && !wrong.has(L));
    k.classList.toggle("no", wrong.has(L));
  });
  const done = game.status !== "playing";
  el.classList.toggle("done", done);
  el.querySelector(".gw-result").textContent =
    game.status === "won" ? t.game.won : game.status === "lost" ? t.game.lost : "";
  el.querySelector(".gw-close").textContent = done ? t.game.done : t.game.stop;
  if (done) el.querySelector(".gw-close").focus();
}

async function guess(letter) {
  if (!current || current.busy || current.game.status !== "playing") return;
  letter = base(letter);
  if (!LETTERS.includes(letter) || (current.game.guessed || []).includes(letter)) return;
  current.busy = true;
  try {
    const res = await fetch("/api/game/guess", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ letter }),
    });
    const data = await res.json();
    if (res.status === 409) { close(); return; }  // the server forgot the game (restart)
    if (data.game && current) {
      current.game = data.game;
      draw();
      current.onChange(data.game);
    }
  } catch (e) { console.error(e); }
  if (current) current.busy = false;
}

function onKey(e) {
  e.stopPropagation();  // no push-to-talk or replay key behind the window
  if (e.ctrlKey || e.metaKey || e.altKey || e.repeat) return;
  if (e.key && e.key.length === 1 && /\p{L}/u.test(e.key)) {
    e.preventDefault();
    guess(e.key);
  }
}

function close() {
  if (!current) return;
  const { onEnd, el } = current;
  current = null;
  document.removeEventListener("keydown", onKey, true);
  el.remove();
  document.body.classList.remove("game-open");
  onEnd();
}

// Opens the window. onChange(game) after every guess; onEnd() once it closes
// (the child finished and pressed "Done", or stopped early).
export function openGame(game, t, { onChange = () => {}, onEnd = () => {} } = {}) {
  if (current) close();
  const el = document.createElement("div");
  el.className = "game-window";
  el.setAttribute("role", "dialog");
  el.setAttribute("aria-label", t.tool.word_game);
  el.innerHTML = '<div class="gw-panel"><div class="gw-head"><span class="gw-title"></span>' +
    '<span class="gw-hint"></span></div><div class="game"></div><div class="gw-result"></div>' +
    '<div class="game-keys"></div><button type="button" class="gw-close"></button></div>';
  el.querySelector(".gw-title").textContent = t.tool.word_game;
  const keys = el.querySelector(".game-keys");
  for (const L of LETTERS) {
    const k = document.createElement("button");
    k.type = "button";
    k.textContent = L;
    k.dataset.letter = L;
    k.addEventListener("click", () => guess(L));
    keys.append(k);
  }
  el.querySelector(".gw-close").addEventListener("click", close);
  document.body.append(el);
  document.body.classList.add("game-open");
  document.addEventListener("keydown", onKey, true);
  current = { game, t, onChange, onEnd, el, busy: false };
  draw();
}
