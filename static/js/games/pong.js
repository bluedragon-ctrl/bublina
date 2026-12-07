// Pong's page part: the child (paddle at the bottom) against Bublina (paddle at
// the top), with a bubble as the ball. The rallies run here, on a canvas; after
// each point the totals go to the server (pong.py), which says when it's over.
// The child moves the paddle with a finger, the mouse or the arrow keys.
// The window around it, the moves and the end are in game.js.

import { bubbleSvg } from "./memory_game.js";
import { play } from "../game_sfx.js";

const W = 400, H = 520;                 // the field, in canvas units
const PADDLE_W = 92, PADDLE_H = 16, R = 13;
const CHILD_Y = H - 34, BUBLINA_Y = 34; // the paddles' centres
const SERVE_MS = 1300;                  // the pause before each serve
const KEY_SPEED = 430;                  // the child's paddle with arrow keys, units/s
const LEVELS = {                        // ball speed, its growth per return, top speed; Bublina's speed
  easy: { ball: 210, grow: 1.04, max: 430, bublina: 150, aim: 34 },
  normal: { ball: 280, grow: 1.05, max: 560, bublina: 225, aim: 26 },
};
const INK = "#2b2350";

function roundRect(ctx, x, y, w, h, r) {
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.arcTo(x + w, y, x + w, y + h, r);
  ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r);
  ctx.arcTo(x, y, x + w, y, r);
  ctx.closePath();
}

function paddle(ctx, x, y, fill, edge, face) {
  ctx.fillStyle = edge;
  roundRect(ctx, x - PADDLE_W / 2, y - PADDLE_H / 2 + 3, PADDLE_W, PADDLE_H, 8);
  ctx.fill();
  ctx.fillStyle = fill;
  roundRect(ctx, x - PADDLE_W / 2, y - PADDLE_H / 2, PADDLE_W, PADDLE_H, 8);
  ctx.fill();
  if (face) {  // Bublina's paddle has her eyes
    for (const dx of [-12, 12]) {
      ctx.fillStyle = "#fff";
      ctx.beginPath(); ctx.arc(x + dx, y - 1, 4.5, 0, Math.PI * 2); ctx.fill();
      ctx.fillStyle = INK;
      ctx.beginPath(); ctx.arc(x + dx + 1, y, 2.4, 0, Math.PI * 2); ctx.fill();
    }
  }
}

function ball(ctx, x, y, pop) {
  const r = R * (1 + pop * 0.8);
  ctx.globalAlpha = 1 - pop;
  ctx.fillStyle = "rgba(147, 197, 253, .55)";
  ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.fill();
  ctx.lineWidth = 3; ctx.strokeStyle = "#fff";
  ctx.stroke();
  ctx.lineWidth = 3; ctx.lineCap = "round"; ctx.strokeStyle = "rgba(255,255,255,.85)";
  ctx.beginPath(); ctx.arc(x, y, r * 0.62, Math.PI * 1.05, Math.PI * 1.45); ctx.stroke();
  ctx.globalAlpha = 1;
}

// One game on one canvas. Stops by itself once the canvas leaves the page.
function createGame(canvas, game, move) {
  const level = LEVELS[game.level] || LEVELS.easy;
  const ctx = canvas.getContext("2d");
  const s = {
    child: W / 2, bublina: W / 2, aim: 0,
    x: W / 2, y: H / 2, vx: 0, vy: 0, speed: level.ball,
    serveAt: performance.now() + SERVE_MS + 400, pop: 0, popX: 0, popY: 0,
    score: game.score || 0, missed: game.missed || 0, hits: game.hits || 0,
    over: false, keys: { left: false, right: false }, last: performance.now(), flash: "",
  };

  function resize() {
    const dpr = window.devicePixelRatio || 1;
    canvas.width = Math.round(W * dpr);
    canvas.height = Math.round(H * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }
  resize();

  function serve() {
    s.x = W / 2; s.y = H / 2; s.speed = level.ball;
    const angle = (Math.random() * 0.8 - 0.4);         // always towards the child, gently
    s.vx = Math.sin(angle) * s.speed; s.vy = Math.cos(angle) * s.speed;
    s.serveAt = 0; s.flash = "";
    s.aim = 0;
  }

  function point(childScored, now) {
    if (childScored) s.score += 1; else s.missed += 1;
    s.pop = 0.01; s.popX = s.x; s.popY = s.y;
    s.flash = childScored ? "+1" : "";
    play(childScored ? "scored" : "popped");
    s.vx = s.vy = 0;
    s.serveAt = now + SERVE_MS;
    move({ score: s.score, missed: s.missed, hits: s.hits });
  }

  function bounce(paddleX, down) {
    const off = Math.max(-1, Math.min(1, (s.x - paddleX) / (PADDLE_W / 2 + R)));
    s.speed = Math.min(s.speed * level.grow, level.max);
    const angle = off * 1.0;                             // up to ~57° from straight
    s.vx = Math.sin(angle) * s.speed;
    s.vy = Math.cos(angle) * s.speed * (down ? 1 : -1);
  }

  function step(dt, now) {
    // the child's paddle: keys (a pointer sets it directly)
    const dir = (s.keys.right ? 1 : 0) - (s.keys.left ? 1 : 0);
    s.child = Math.max(PADDLE_W / 2, Math.min(W - PADDLE_W / 2, s.child + dir * KEY_SPEED * dt));

    // Bublina follows the ball when it comes to her, a little off; else drifts to the middle
    const target = s.vy < 0 ? s.x + s.aim : W / 2;
    const d = target - s.bublina, max = level.bublina * dt;
    s.bublina += Math.max(-max, Math.min(max, d));
    s.bublina = Math.max(PADDLE_W / 2, Math.min(W - PADDLE_W / 2, s.bublina));

    if (s.pop) s.pop = Math.min(1, s.pop + dt * 3);
    if (s.serveAt) { if (now >= s.serveAt && !s.over) serve(); return; }

    s.x += s.vx * dt; s.y += s.vy * dt;
    if (s.x < R) { s.x = R; s.vx = Math.abs(s.vx); play("wall"); }
    if (s.x > W - R) { s.x = W - R; s.vx = -Math.abs(s.vx); play("wall"); }

    // the child's paddle
    if (s.vy > 0 && s.y + R >= CHILD_Y - PADDLE_H / 2 && s.y < CHILD_Y + PADDLE_H / 2
        && Math.abs(s.x - s.child) <= PADDLE_W / 2 + R * 0.8) {
      s.y = CHILD_Y - PADDLE_H / 2 - R;
      bounce(s.child, false);
      play("hitChild");
      s.hits += 1;
      s.aim = (Math.random() * 2 - 1) * (PADDLE_W / 2 + level.aim);  // where Bublina will aim to meet it
    }
    // Bublina's paddle
    if (s.vy < 0 && s.y - R <= BUBLINA_Y + PADDLE_H / 2 && s.y > BUBLINA_Y - PADDLE_H / 2
        && Math.abs(s.x - s.bublina) <= PADDLE_W / 2 + R * 0.8) {
      s.y = BUBLINA_Y + PADDLE_H / 2 + R;
      bounce(s.bublina, true);
      play("hitBublina");
    }
    if (s.y > H + R) point(false, now);
    else if (s.y < -R) point(true, now);
  }

  function draw() {
    const sky = ctx.createLinearGradient(0, 0, 0, H);
    sky.addColorStop(0, "#dbeafe"); sky.addColorStop(1, "#fef3c7");
    ctx.fillStyle = sky;
    ctx.fillRect(0, 0, W, H);
    ctx.setLineDash([10, 12]); ctx.lineWidth = 3; ctx.strokeStyle = "rgba(43,35,80,.15)";
    ctx.beginPath(); ctx.moveTo(0, H / 2); ctx.lineTo(W, H / 2); ctx.stroke();
    ctx.setLineDash([]);

    ctx.fillStyle = "rgba(43,35,80,.18)";
    ctx.font = "700 64px system-ui, sans-serif"; ctx.textAlign = "center"; ctx.textBaseline = "middle";
    ctx.fillText(String(s.missed), W / 2, H / 4);
    ctx.fillText(String(s.score), W / 2, H * 3 / 4);

    paddle(ctx, s.bublina, BUBLINA_Y, "#ff8fb8", "#d63a78", true);
    paddle(ctx, s.child, CHILD_Y, "#60a5fa", "#2563eb", false);

    if (s.serveAt) {
      if (s.pop && s.pop < 1) ball(ctx, s.popX, s.popY, s.pop);
      if (!s.over) {
        ctx.fillStyle = "#16a34a"; ctx.font = "700 30px system-ui, sans-serif";
        if (s.flash) ctx.fillText(s.flash, W / 2, H / 2 - 40);
        ball(ctx, W / 2, H / 2, 0);
      }
    } else ball(ctx, s.x, s.y, 0);
  }

  function frame(now) {
    if (!canvas.isConnected) { stop(); return; }
    // Small steps, so the ball can't jump through a paddle on a slow device;
    // after a long pause (a hidden tab) the game just carries on.
    let dt = Math.min((now - s.last) / 1000, 0.1);
    s.last = now;
    if (!s.over) {
      for (; dt > 0; dt -= 1 / 120) step(Math.min(dt, 1 / 120), now);
    } else if (s.pop && s.pop < 1) s.pop = Math.min(1, s.pop + dt * 3);
    draw();
    s.raf = requestAnimationFrame(frame);
  }

  // A finger or the mouse moves the paddle to where it points.
  function pointer(e) {
    const box = canvas.getBoundingClientRect();
    if (!box.width) return;
    const x = (e.clientX - box.left) / box.width * W;
    s.child = Math.max(PADDLE_W / 2, Math.min(W - PADDLE_W / 2, x));
  }
  canvas.addEventListener("pointermove", pointer);
  canvas.addEventListener("pointerdown", (e) => { pointer(e); canvas.setPointerCapture?.(e.pointerId); });

  // Held arrow keys (game.js passes only the first press to module.key, so listen here too).
  function keys(e) {
    const side = { ArrowLeft: "left", ArrowRight: "right", a: "left", d: "right" }[e.key];
    if (!side) return;
    s.keys[side] = e.type === "keydown";
    e.preventDefault();
  }
  document.addEventListener("keydown", keys, true);
  document.addEventListener("keyup", keys, true);
  const blur = () => { s.keys.left = s.keys.right = false; };
  window.addEventListener("blur", blur);

  function stop() {
    cancelAnimationFrame(s.raf);
    document.removeEventListener("keydown", keys, true);
    document.removeEventListener("keyup", keys, true);
    window.removeEventListener("blur", blur);
  }

  s.raf = requestAnimationFrame(frame);
  return {
    // The server's state after a move: when it says the game is over, the ball stops.
    sync(game) {
      if (game.status !== "playing") { s.over = true; s.vx = s.vy = 0; if (!s.serveAt) s.serveAt = 1; }
    },
  };
}

export default {
  subtitle: (game, t) => t.pong.sub(game.goal),

  result: (game, t) => (game.status === "won" ? t.pong.won : game.status === "lost" ? t.pong.lost : ""),

  mount(body, game, t, move) {
    body.innerHTML = '<div class="pong-game"><div class="pg-lives"></div>' +
      '<canvas class="pg-field"></canvas><div class="pg-help"></div></div>';
    const canvas = body.querySelector(".pg-field");
    canvas.setAttribute("aria-label", t.pong.field);
    canvas.setAttribute("role", "img");
    body.querySelector(".pg-help").textContent = t.pong.help;
    const lives = body.querySelector(".pg-lives");
    for (let i = 0; i < (game.max_lives || 3); i++) {
      const b = document.createElement("span");
      b.className = "pg-life";
      b.innerHTML = bubbleSvg(["#93c5fd", "#f9a8d4", "#a3e635"][i % 3], "happy");
      lives.append(b);
    }
    body._pong = createGame(canvas, game, move);
  },

  update(body, game, t) {
    body.querySelector(".pong-game").className = `pong-game ${game.status}`;
    body.querySelectorAll(".pg-life").forEach((b, i) => b.classList.toggle("popped", i >= game.lives));
    const lives = body.querySelector(".pg-lives");
    lives.setAttribute("aria-label", t.pong.lives(game.lives, game.max_lives, game.score, game.goal));
    if (body._pong) body._pong.sync(game);
  },

  // The arrow keys are handled by the game itself (held down, not pressed once).
  key: (e) => ["ArrowLeft", "ArrowRight", "a", "d"].includes(e.key),
};
