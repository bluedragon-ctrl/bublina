// The chat window: message rows, tool cards and replay buttons.

const chat = document.getElementById("chat");
const BOT_AVATAR = '<svg viewBox="0 0 200 200" aria-hidden="true"><circle cx="72" cy="90" r="16" fill="#fff"/>' +
  '<circle cx="128" cy="90" r="16" fill="#fff"/><path d="M75 125 Q100 150 125 125" fill="none" stroke="#fff" ' +
  'stroke-width="12" stroke-linecap="round"/></svg>';
const REPLAY_ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" ' +
  'stroke-linejoin="round" aria-hidden="true"><path d="M4 9v6h4l5 4V5L8 9z"/><path d="M16.5 8.5a5 5 0 0 1 0 7"/></svg>';
const KEEP_FRESH = 2;  // rows that stay fully visible when there is no question yet
const TOOL_ICONS = { calculate: "🧮", random: "🎲", days: "📅", get_weather: "🌤️", other: "🔧" };

// Each message is a row: avatar + bubble. Returns the bubble element.
export function addBubble(kind, text, extra) {
  const row = document.createElement("div");
  row.className = `row ${kind}`;
  const avatar = document.createElement("div");
  avatar.className = "avatar";
  if (kind === "bot") avatar.innerHTML = BOT_AVATAR; else avatar.textContent = "🧒";
  const div = document.createElement("div");
  div.className = `bubble${extra ? " " + extra : ""}`;
  div.textContent = text;
  row.append(avatar, div);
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
    m = expr.match(/^days_until\(\s*(\d+)\s*,\s*(\d+)\s*(?:,\s*\d+\s*)?\)$/);
    if (m) return { kind: "days", main: t.tool.daysMain(m[1], m[2], call.result) };
    return { kind: "calculate", main: `${pretty(expr)} = ${call.result}` };
  }
  if (call.name === "get_weather") return { kind: "get_weather", main: call.result };
  return { kind: "other", main: call.result };
}

export function addToolCard(call, t, assistantName) {
  const row = document.createElement("div");
  row.className = "row tool";
  const card = document.createElement("div");
  card.className = "toolcard" + (call.ok === false ? " err" : "");
  const info = describeTool(call, t);

  const head = document.createElement("div");
  head.className = "tool-head";
  const icon = document.createElement("span");
  icon.className = "icon";
  icon.textContent = TOOL_ICONS[info.kind] || TOOL_ICONS.other;
  const label = document.createElement("span");
  label.textContent = `${assistantName} ${t.tool.used}: ${t.tool[info.kind] || t.tool.other}`;
  const whyBtn = document.createElement("button");
  whyBtn.type = "button";
  whyBtn.className = "tool-why-btn";
  whyBtn.textContent = "?";
  whyBtn.title = t.tool.whyTitle;
  whyBtn.setAttribute("aria-label", t.tool.whyTitle);
  whyBtn.addEventListener("click", () => card.classList.toggle("why-open"));
  head.append(icon, label, whyBtn);
  const why = document.createElement("div");
  why.className = "tool-why";
  why.textContent = t.tool.why;

  const main = document.createElement("div");
  main.className = "tool-main";
  main.textContent = call.ok === false ? t.tool.failed : info.main;

  const code = document.createElement("code");
  code.className = "tool-call";
  const args = Object.entries(call.input || {}).map(([k, v]) => `${k}=${JSON.stringify(v)}`).join(", ");
  // When the friendly line already is the result, don't print it twice.
  const shown = call.ok !== false && info.main === call.result;
  code.textContent = `${call.name}(${args})` + (shown ? "" : ` → ${JSON.stringify(call.result)}`);

  card.append(head, why, main, code);
  row.append(card);
  chat.appendChild(row);
  fadeOld();
  chat.scrollTop = chat.scrollHeight;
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
