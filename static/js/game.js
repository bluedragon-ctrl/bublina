// Games in a window. Claude starts a game with a tool; the child plays it here,
// and each move goes to /api/game/move without asking Claude. When the window
// closes, main.js calls /api/game/end and Bublina comments on the result.
//
// This file is the window every game shares (title, result, Stop/Done button,
// keyboard). Each game's own part is a module in games/<kind>.js with:
//   subtitle(state, t)          a line under the title, also on the chat's tool card (optional)
//   mount(body, state, t, move) builds the window's content; move(data) sends a move
//   update(body, state, t)      redraws after every move
//   key(e, state, move)         a key on a real keyboard; return true if used (optional)
//   result(state, t)            the line shown when it's over (optional; else t.game.result)
//   sound(state)                a sound for the move just made, via game_sfx.js (optional)
// game.js itself plays a short tune when a game is won or lost.
// The state comes from the server's Game.for_page(): {kind, status, ...}, with
// status playing | won | lost | given_up | done.

import wordGame from "./games/word_game.js";
import memoryGame from "./games/memory_game.js";
import pong from "./games/pong.js";
import { play } from "./game_sfx.js";

const GAMES = { word_game: wordGame, memory_game: memoryGame, pong };

export const gameModule = (state) => (state && GAMES[state.kind]) || null;

let current = null;  // { state, module, t, onChange, onEnd, el, busy }

export const isGameOpen = () => current !== null;

function draw() {
  const { state, module, t, el } = current;
  el.querySelector(".gw-sub").textContent = module.subtitle ? module.subtitle(state, t) : "";
  module.update(el.querySelector(".gw-body"), state, t);
  const done = state.status !== "playing";
  el.classList.toggle("done", done);
  el.querySelector(".gw-result").textContent =
    (done && module.result && module.result(state, t)) || t.game.result[state.status] || "";
  const btn = el.querySelector(".gw-close");
  btn.textContent = done ? t.game.done : t.game.stop;
  if (done) btn.focus();
}

async function move(data) {
  if (!current || current.busy || current.state.status !== "playing") return;
  current.busy = true;
  try {
    const res = await fetch("/api/game/move", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ move: data }),
    });
    if (res.status === 409) { close(); return; }  // the server forgot the game (restart)
    const body = await res.json();
    if (body.game && current) {
      const was = current.state.status;
      current.state = body.game;
      if (current.module.sound) current.module.sound(body.game);
      if (was === "playing" && body.game.status !== "playing") {
        setTimeout(() => play(body.game.status === "won" ? "won" : body.game.status === "lost" ? "lost" : "done"), 250);
      }
      draw();
      current.onChange(body.game);
    }
  } catch (e) { console.error(e); }
  if (current) current.busy = false;
}

// While the window is open, keys belong to the game: no push-to-talk or replay behind it.
// Esc leaves the game at any time, like the Stop/Done button.
function onKey(e) {
  e.stopPropagation();
  if (!current || e.type !== "keydown" || e.ctrlKey || e.metaKey || e.altKey || e.repeat) return;
  if (e.key === "Escape") { e.preventDefault(); close(); return; }
  const { module, state } = current;
  if (state.status === "playing" && module.key && module.key(e, state, move)) e.preventDefault();
}

function close() {
  if (!current) return;
  const { onEnd, el } = current;
  current = null;
  document.removeEventListener("keydown", onKey, true);
  document.removeEventListener("keyup", onKey, true);
  el.remove();
  document.body.classList.remove("game-open");
  onEnd();
}

// Opens the window. onChange(state) after every move; onEnd() once it closes
// (the child finished and pressed Done, or stopped early).
export function openGame(state, t, { onChange = () => {}, onEnd = () => {} } = {}) {
  const module = gameModule(state);
  if (!module) return;
  if (current) close();
  const el = document.createElement("div");
  el.className = `game-window gw-${state.kind}`;
  el.setAttribute("role", "dialog");
  el.setAttribute("aria-label", t.tool[state.kind] || "");
  el.innerHTML = '<div class="gw-panel"><div class="gw-head"><span class="gw-title"></span>' +
    '<span class="gw-sub"></span></div><div class="gw-body"></div><div class="gw-result"></div>' +
    '<button type="button" class="gw-close"></button></div>';
  el.querySelector(".gw-title").textContent = t.tool[state.kind] || "";
  const btn = el.querySelector(".gw-close");
  btn.addEventListener("click", close);
  btn.setAttribute("aria-keyshortcuts", "Escape");
  btn.title = "Esc";
  document.body.append(el);
  document.body.classList.add("game-open");
  document.addEventListener("keydown", onKey, true);
  document.addEventListener("keyup", onKey, true);
  current = { state, module, t, onChange, onEnd, el, busy: false };
  module.mount(el.querySelector(".gw-body"), state, t, move);
  draw();
}
