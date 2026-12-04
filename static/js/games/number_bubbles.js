// Number bubbles' page part: a problem at the top, number bubbles floating under
// it, the child's bubbles (lives) and how far the round has got. A tap pops a
// bubble; the server (number_bubbles.py) says if it was right. Keys: arrows move
// between the bubbles, Enter or space pops one, or type the number.
// The window around it, the moves and the end are in game.js.

import { bubbleSvg } from "./memory_game.js";

const SOLVED_MS = 900;   // how long the solved problem stays before the next one
const COLORS = ["#93c5fd", "#f9a8d4", "#a3e635", "#fde047", "#c084fc", "#fb923c"];
const THINGS = { duck: "🦆", apple: "🍎", star: "⭐", fish: "🐟", flower: "🌸", ladybird: "🐞" };

function equation(p, t, withAnswer) {
  if (p.op === "count") return "";
  const ans = withAnswer && p.answer !== undefined ? p.answer : "?";
  return `${p.a} ${t.numbers.ops[p.op]} ${p.b} = ${ans}`;
}

function drawProblem(box, p, t, solved) {
  box.replaceChildren();
  box.classList.toggle("solved", Boolean(solved));
  if (p.op === "count") {
    const things = document.createElement("div");
    things.className = "nb-things";
    things.style.setProperty("--n", p.a > 5 ? 5 : p.a);
    things.textContent = (THINGS[p.thing] || "⭐").repeat(p.a);
    things.setAttribute("role", "img");
    things.setAttribute("aria-label", t.numbers.things(p.a));
    const q = document.createElement("div");
    q.className = "nb-question";
    q.textContent = solved ? String(p.answer) : t.numbers.howMany;
    box.append(things, q);
  } else {
    const eq = document.createElement("div");
    eq.className = "nb-equation";
    eq.textContent = equation(p, t, solved);
    box.append(eq);
  }
}

function drawChoices(box, game, t, move) {
  box.replaceChildren();
  const p = game.problem;
  p.choices.forEach((n, i) => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "nb-bubble";
    b.dataset.n = n;
    b.style.setProperty("--c", COLORS[(i + game.index) % COLORS.length]);
    b.style.setProperty("--d", `${(i * 0.7 + game.index * 0.3) % 2.2}s`);   // not all float alike
    b.innerHTML = '<span class="nb-shine"></span><span class="nb-num"></span>';
    b.querySelector(".nb-num").textContent = n;
    b.addEventListener("click", () => {
      if (!b.disabled) move({ problem: game.index, answer: n });
    });
    box.append(b);
  });
  box.dataset.index = game.index;
}

export default {
  subtitle: (game, t) => t.numbers.sub(t.numbers.levels[game.level] || game.level, game.table),

  result(game, t) {
    const next = game.next_level ? ` ${t.numbers.next(t.numbers.levels[game.next_level] || game.next_level)}` : "";
    if (game.status === "won") return t.numbers.won(game.right, game.total) + next;
    if (game.status === "lost") return t.numbers.lost + next;
    return "";
  },

  mount(body, game, t, move) {
    body.innerHTML = '<div class="number-bubbles"><div class="nb-top"><div class="nb-lives"></div>' +
      '<div class="nb-progress"></div></div><div class="nb-problem" aria-live="polite"></div>' +
      '<div class="nb-choices"></div></div>';
    const lives = body.querySelector(".nb-lives");
    for (let i = 0; i < (game.max_lives || 5); i++) {
      const b = document.createElement("span");
      b.className = "nb-life";
      b.innerHTML = bubbleSvg(COLORS[i % COLORS.length], "happy");
      lives.append(b);
    }
    body._move = move;
    body._typed = "";
  },

  update(body, game, t) {
    const view = body.querySelector(".number-bubbles");
    view.className = `number-bubbles ${game.status}`;
    body.querySelectorAll(".nb-life").forEach((b, i) => b.classList.toggle("popped", i >= game.lives));
    const lives = body.querySelector(".nb-lives");
    lives.setAttribute("aria-label", t.numbers.lives(game.lives, game.max_lives));
    body.querySelector(".nb-progress").textContent =
      `${Math.min(game.index + (game.status === "won" ? 0 : 1), game.total)} / ${game.total}`;

    const last = game.last || {};
    if (last.stale) return;
    const problemBox = body.querySelector(".nb-problem"), choices = body.querySelector(".nb-choices");
    clearTimeout(body._next);

    const showCurrent = () => {
      if (!game.problem) { choices.replaceChildren(); return; }
      if (choices.dataset.index !== String(game.index)) {
        drawProblem(problemBox, game.problem, t, false);
        drawChoices(choices, game, t, body._move);
      }
      const tried = new Set(game.tried || []);
      choices.querySelectorAll(".nb-bubble").forEach((b) => {
        const n = Number(b.dataset.n);
        b.classList.toggle("popped", tried.has(n));
        b.classList.toggle("wobble", n === last.wrong);
        b.classList.toggle("answer", game.status === "lost" && n === game.problem.answer);
        b.disabled = game.status !== "playing" || tried.has(n);
      });
      if (game.status === "lost") drawProblem(problemBox, game.problem, t, true);
    };

    if (last.right !== undefined && last.solved) {
      // The right bubble pops, the solved problem shows a moment, then the next one.
      const hit = choices.querySelector(`.nb-bubble[data-n="${last.right}"]`);
      if (hit) hit.classList.add("right");
      choices.querySelectorAll(".nb-bubble").forEach((b) => { b.disabled = true; });
      drawProblem(problemBox, last.solved, t, true);
      body._next = setTimeout(showCurrent, SOLVED_MS);
    } else showCurrent();
  },

  key(e, game, move) {
    const grid = document.querySelector(".game-window .nb-choices");
    if (!grid) return false;
    const buttons = [...grid.querySelectorAll(".nb-bubble:not(:disabled)")];
    if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
      const i = buttons.indexOf(document.activeElement);
      const next = i < 0 ? 0 : (i + (e.key === "ArrowRight" ? 1 : -1) + buttons.length) % buttons.length;
      buttons[next]?.focus();
      return true;
    }
    if (/^[0-9]$/.test(e.key)) {  // type the answer: picks it once only one bubble can match
      const box = grid.closest(".gw-body");
      clearTimeout(box._typedTimer);
      box._typed = (box._typed || "") + e.key;
      const typed = box._typed;
      const starts = buttons.filter((b) => b.dataset.n.startsWith(typed));
      const exact = buttons.find((b) => b.dataset.n === typed);
      if (exact && starts.length === 1) { box._typed = ""; exact.click(); }
      else if (!starts.length) box._typed = "";
      else box._typedTimer = setTimeout(() => { if (exact) exact.click(); box._typed = ""; }, 1200);
      return true;
    }
    return false;
  },
};
