// The word game's page part: letter boxes, bubbles (a wrong guess pops one)
// and a keyboard. The window around it, the moves and the end are in game.js.

import { play } from "../game_sfx.js";

const BUBBLE_SVG = '<svg viewBox="0 0 40 40" aria-hidden="true"><circle cx="20" cy="20" r="16" fill="#ff8fb8" ' +
  'fill-opacity=".85" stroke="#d63a78" stroke-width="2.5"/><ellipse cx="14" cy="13" rx="5" ry="3" ' +
  'transform="rotate(-30 14 13)" fill="#fff" opacity=".85"/></svg>';
const POPPED_SVG = '<svg viewBox="0 0 40 40" aria-hidden="true"><g stroke="#c4a9b8" stroke-width="2.5" stroke-linecap="round">' +
  '<path d="M20 8v6M20 26v6M8 20h6M26 20h6M11.5 11.5l4 4M24.5 24.5l4 4M28.5 11.5l-4 4M15.5 24.5l-4 4"/></g></svg>';
const LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ".split("");
const base = (ch) => ch.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toUpperCase();

// The board, the bubbles and the wrong letters.
function drawBoard(box, game, t) {
  const view = document.createElement("div");
  view.className = `word-game ${game.status}`;
  box.replaceChildren(view);
  const last = game.last || {};

  const board = document.createElement("div");
  board.className = "wg-board";
  board.style.setProperty("--n", Math.max((game.board || []).length, 1));  // one row, see base.css
  (game.board || []).forEach((ch, i) => {
    const cell = document.createElement("span");
    const shown = ch || (game.word ? game.word[i] : "");
    cell.textContent = shown || "";
    if (!ch && shown) cell.classList.add("missed");  // shown after a lost game
    if (ch && last.hit && base(ch) === last.letter) cell.classList.add("new");
    board.append(cell);
  });
  board.setAttribute("aria-label", (game.board || []).map((ch) => ch || "_").join(" "));

  const bubbles = document.createElement("div");
  bubbles.className = "wg-bubbles";
  bubbles.title = t.wordGame.bubbles(game.bubbles, game.max);
  const left = Number(game.bubbles) || 0;
  const popNow = last.hit === false ? left : -1;  // the bubble this guess popped
  for (let i = 0; i < (Number(game.max) || 0); i++) {
    const b = document.createElement("span");
    b.className = i < left ? "b" : i === popNow ? "b popped popping" : "b popped";
    // The bubble that this guess popped bursts on top of its pop mark.
    b.innerHTML = i < left ? BUBBLE_SVG : POPPED_SVG + (i === popNow ? BUBBLE_SVG : "");
    bubbles.append(b);
  }

  const wrong = document.createElement("div");
  wrong.className = "wg-wrong";
  wrong.textContent = (game.wrong || []).length ? `${t.wordGame.wrong}: ${game.wrong.join(", ")}` : "";
  view.append(board, bubbles, wrong);
}

export default {
  // The line under the window's title, also shown on the tool card in the chat.
  subtitle: (game, t) => (game.hint ? t.wordGame.hint(game.hint) : ""),

  result: (game, t) => (game.status === "won" ? t.wordGame.won : ""),

  // A found letter chimes, a wrong one pops a bubble.
  sound(game) {
    const last = game.last || {};
    if (last.hit === true) play("letterHit");
    else if (last.hit === false) play("letterMiss");
  },

  // Builds the window's content. move(data) sends a move to the server.
  mount(body, game, t, move) {
    body.innerHTML = '<div class="wg-view"></div><div class="wg-keys"></div>';
    const keys = body.querySelector(".wg-keys");
    for (const L of LETTERS) {
      const k = document.createElement("button");
      k.type = "button";
      k.textContent = L;
      k.dataset.letter = L;
      k.addEventListener("click", () => move({ letter: L }));
      keys.append(k);
    }
  },

  // Redraws the window after every move.
  update(body, game, t) {
    drawBoard(body.querySelector(".wg-view"), game, t);
    const guessed = new Set(game.guessed || []), wrong = new Set(game.wrong || []);
    body.querySelectorAll(".wg-keys button").forEach((k) => {
      const L = k.dataset.letter;
      k.disabled = guessed.has(L) || game.status !== "playing";
      k.classList.toggle("yes", guessed.has(L) && !wrong.has(L));
      k.classList.toggle("no", wrong.has(L));
    });
    body.querySelector(".wg-keys").hidden = game.status !== "playing";
  },

  // A key pressed on a real keyboard: true if the game used it.
  key(e, game, move) {
    if (e.key.length !== 1 || !/\p{L}/u.test(e.key)) return false;
    const L = base(e.key);
    if (LETTERS.includes(L) && !(game.guessed || []).includes(L)) move({ letter: L });
    return true;
  },
};
