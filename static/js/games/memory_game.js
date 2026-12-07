// The memory game's page part (pexeso): a 5×5 grid of bubble cards with
// Bublina in the middle. A tap turns a card; two different cards turn back by
// themselves after a moment (the server forgets them at the next move anyway).
// The window around it, the moves and the end are in game.js.

import { play } from "../game_sfx.js";

const MISS_MS = 1100;  // how long two different cards stay face up
const INK = "#2b2350";
let missSound = 0;

const eye = (x, y) => `<circle cx="${x}" cy="${y}" r="7.5" fill="#fff"/><circle cx="${x + 1}" cy="${y + 1}" r="4" fill="${INK}"/>` +
  `<circle cx="${x + 2.4}" cy="${y - 1}" r="1.4" fill="#fff"/>`;
const line = (d, w = 4.5) => `<path d="${d}" fill="none" stroke="${INK}" stroke-width="${w}" stroke-linecap="round" stroke-linejoin="round"/>`;
const cheeks = '<circle cx="29" cy="62" r="5.5" fill="#ff4f8e" opacity=".45"/><circle cx="71" cy="62" r="5.5" fill="#ff4f8e" opacity=".45"/>';
const smile = line("M38 64 Q50 74 62 64");
const heart = (x, y) => `<path d="M${x} ${y + 6} C${x - 11} ${y - 2} ${x - 7} ${y - 11} ${x} ${y - 5} ` +
  `C${x + 7} ${y - 11} ${x + 11} ${y - 2} ${x} ${y + 6}Z" fill="#e11d48" stroke="#9f1239" stroke-width="1.5"/>`;

// One drawing per face the server can deal (memory_game.py: FACES).
const FACES = {
  happy: eye(38, 48) + eye(62, 48) + cheeks + smile,
  laugh: line("M31 50 Q38 41 45 50") + line("M55 50 Q62 41 69 50") + cheeks +
    `<path d="M35 60 Q50 60 65 60 Q62 78 50 78 Q38 78 35 60Z" fill="${INK}"/>` +
    '<path d="M42 72 Q50 66 58 72 Q54 77 50 77 Q46 77 42 72Z" fill="#ff6b8b"/>',
  surprised: eye(38, 46) + eye(62, 46) + line("M31 34 Q37 30 43 33", 3.5) + line("M57 33 Q63 30 69 34", 3.5) +
    `<ellipse cx="50" cy="67" rx="6" ry="8" fill="${INK}"/>`,
  wink: eye(38, 48) + line("M55 49 Q62 44 69 49") + cheeks + line("M38 63 Q52 74 64 61"),
  silly: eye(37, 47) + eye(63, 47) + line("M36 62 Q50 70 64 62") +
    `<path d="M47 64 Q47 78 54 78 Q61 78 60 64Z" fill="#ff6b8b" stroke="${INK}" stroke-width="2.5"/>`,
  sleepy: line("M31 48 Q38 54 45 48") + line("M55 48 Q62 54 69 48") + cheeks +
    `<ellipse cx="50" cy="66" rx="4.5" ry="3.5" fill="${INK}"/>` +
    `<text x="70" y="30" font-size="15" font-weight="700" fill="${INK}" font-family="sans-serif">z</text>` +
    `<text x="79" y="20" font-size="11" font-weight="700" fill="${INK}" font-family="sans-serif">z</text>`,
  love: heart(38, 48) + heart(62, 48) + cheeks + smile,
  cool: `<path d="M26 42 H74 V46 Q73 58 62 58 Q52 58 51 47 H49 Q48 58 38 58 Q27 58 26 46Z" fill="${INK}"/>` +
    '<path d="M31 46 L37 46 L32 52Z" fill="#fff" opacity=".5"/><path d="M56 46 L62 46 L57 52Z" fill="#fff" opacity=".5"/>' +
    line("M40 67 Q52 73 62 64"),
};

// A bubble in the card's colour with a face on it.
export function bubbleSvg(color, face) {
  return '<svg viewBox="0 0 100 100" aria-hidden="true">' +
    `<circle cx="50" cy="52" r="40" fill="${color}"/>` +
    '<circle cx="50" cy="52" r="40" fill="none" stroke="#fff" stroke-width="4" opacity=".9"/>' +
    `<circle cx="50" cy="52" r="36.5" fill="none" stroke="${INK}" stroke-width="1.5" opacity=".2"/>` +
    '<path d="M24 38 Q30 24 44 20" fill="none" stroke="#fff" stroke-width="5" stroke-linecap="round" opacity=".6"/>' +
    '<ellipse cx="72" cy="28" rx="5" ry="3" transform="rotate(35 72 28)" fill="#fff" opacity=".8"/>' +
    (FACES[face] || FACES.happy) + "</svg>";
}

function arrow(e, i, n) {
  const r = Math.floor(i / n), c = i % n;
  const to = { ArrowLeft: [r, c - 1], ArrowRight: [r, c + 1], ArrowUp: [r - 1, c], ArrowDown: [r + 1, c] }[e.key];
  if (!to || to[0] < 0 || to[0] >= n || to[1] < 0 || to[1] >= n) return -1;
  return to[0] * n + to[1];
}

export default {
  subtitle: (game, t) => t.memoryGame.sub(game.total),

  result: (game, t) => (game.status === "won" ? t.memoryGame.won : ""),

  // Every turned card clicks; a pair chimes, two different cards sigh as they turn back.
  sound(game) {
    const last = game.last || {};
    clearTimeout(missSound);  // a card turned before the last two went back: no sigh
    if (last.card === undefined) return;
    play("flip");
    if (last.pair) setTimeout(() => play("pair"), 120);
    else if (last.miss && game.status === "playing") missSound = setTimeout(() => play("noPair"), MISS_MS);
  },

  mount(body, game, t, move) {
    const n = game.size || 5;
    body.innerHTML = '<div class="memory-game"><div class="mg-grid"></div><div class="mg-stats"></div></div>';
    const grid = body.querySelector(".mg-grid");
    grid.style.setProperty("--n", n);
    for (let i = 0; i < n * n; i++) {
      if (i === game.center) {
        const me = document.createElement("div");
        me.className = "mg-me";
        me.title = t.memoryGame.center;
        me.innerHTML = bubbleSvg("#ff8fb8", "happy");
        grid.append(me);
        continue;
      }
      const card = document.createElement("button");
      card.type = "button";
      card.className = "mg-card";
      card.dataset.i = i;
      card.innerHTML = '<span class="mg-inner"><span class="mg-back"></span><span class="mg-front"></span></span>';
      card.addEventListener("click", () => {
        if (!card.classList.contains("up")) move({ card: i });
      });
      grid.append(card);
    }
  },

  update(body, game, t) {
    clearTimeout(body._missTimer);
    const view = body.querySelector(".memory-game");
    view.className = `memory-game ${game.status}`;
    const last = game.last || {};
    const open = new Set(game.open || []), matched = new Set(game.matched || []);
    const pair = new Set(last.pair || []);
    body.querySelectorAll(".mg-card").forEach((card) => {
      const i = Number(card.dataset.i), c = (game.cards || [])[i];
      const front = card.querySelector(".mg-front");
      if (c && front.dataset.key !== `${c.color}/${c.face}`) {
        front.innerHTML = bubbleSvg(c.color, c.face);
        front.dataset.key = `${c.color}/${c.face}`;
      }
      card.classList.toggle("up", Boolean(c));
      card.classList.toggle("found", matched.has(i));
      card.classList.toggle("pair", pair.has(i));
      card.disabled = game.status !== "playing" || matched.has(i);
      card.setAttribute("aria-label", c ? `${t.memoryGame.card(i + 1)}: ${c.face}` : t.memoryGame.card(i + 1));
    });
    // Two different cards: look at them a moment, then they turn back.
    if (last.miss && game.status === "playing") {
      body._missTimer = setTimeout(() => {
        for (const i of last.miss) {
          const card = body.querySelector(`.mg-card[data-i="${i}"]`);
          if (card && open.has(i)) card.classList.remove("up");
        }
      }, MISS_MS);
    }
    body.querySelector(".mg-stats").textContent =
      `${t.memoryGame.pairs}: ${game.pairs} / ${game.total} · ${t.memoryGame.turns}: ${game.turns}`;
  },

  // Arrow keys move between the cards; Enter and space turn the one in focus (a button).
  key(e, game) {
    const card = document.activeElement && document.activeElement.closest &&
      document.activeElement.closest(".mg-grid > *");
    const grid = document.querySelector(".game-window .mg-grid");
    if (!grid || !e.key.startsWith("Arrow")) return false;
    const n = game.size || 5;
    let i = card ? [...grid.children].indexOf(card) : -1;
    if (i < 0) { grid.querySelector(".mg-card:not(:disabled)")?.focus(); return true; }
    for (let next = arrow(e, i, n); next >= 0; next = arrow(e, next, n)) {
      const el = grid.children[next];
      if (el.matches(".mg-card:not(:disabled)")) { el.focus(); break; }
    }
    return true;
  },
};
