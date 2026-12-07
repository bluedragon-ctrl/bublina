// The easel: a persona with "easel": true (the painter) shows the picture on the
// screen big, next to Bublina, instead of only as cards in the chat. The child
// can undo the last drawing or change (POST /api/picture/undo, no Claude call;
// Claude hears of it on the next turn) and save the picture as a PNG.
//
// The server keeps the picture (app/drawing.py Canvas); this only shows it.

const $ = (id) => document.getElementById(id);
const SAVE_SIZE = 1000;  // pixels of the saved PNG

let t = null;
let canBusy = () => false;   // the page is listening, thinking or speaking
let current = { picture: null, title: "", can_undo: false };

function draw() {
  const img = $("easel-picture");
  const has = Boolean(current.picture);
  img.hidden = !has;
  if (has) img.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(current.picture);
  img.alt = current.title && current.title !== "?" ? current.title : (t ? t.easel.picture : "");
  $("easel-empty").textContent = has ? "" : (t ? t.easel.empty : "");
  $("easel-undo").disabled = !current.can_undo;
  $("easel-save").disabled = !has;
}

export function setEaselTexts(texts) {
  t = texts;
  $("easel-undo-label").textContent = t.easel.undo;
  $("easel-save-label").textContent = t.easel.save;
  $("easel-undo").title = t.easel.undo;
  $("easel-save").title = t.easel.save;
  draw();
}

// Shown or hidden with the persona (another persona starts with an empty easel).
export function useEasel(on) {
  $("easel").hidden = !on;
  document.body.classList.toggle("easel-open", on);
  clearEasel();
}

// After the page is reloaded the server may still have the picture: show it.
export async function loadEasel() {
  try {
    const res = await fetch("/api/picture");
    if (res.ok) { current = await res.json(); draw(); }
  } catch (e) { console.error(e); }
}

// A turn drew or changed the picture: show the newest one.
export function showOnEasel(picture, title) {
  current = { picture, title: title || "", can_undo: true };
  draw();
}

export function clearEasel() {
  current = { picture: null, title: "", can_undo: false };
  draw();
}

async function undo() {
  if (canBusy() || !current.can_undo) return;
  $("easel-undo").disabled = true;
  try {
    const res = await fetch("/api/picture/undo", { method: "POST" });
    if (res.ok) current = await res.json();
    else if (res.status === 409) current.can_undo = false;  // nothing left to undo
  } catch (e) { console.error(e); }
  draw();
}

// The picture as a PNG file: drawn on a white canvas, then downloaded.
function save() {
  if (!current.picture) return;
  const img = new Image();
  img.onload = () => {
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = SAVE_SIZE;
    const ctx = canvas.getContext("2d");
    ctx.fillStyle = "#fff";
    ctx.fillRect(0, 0, SAVE_SIZE, SAVE_SIZE);
    ctx.drawImage(img, 0, 0, SAVE_SIZE, SAVE_SIZE);
    canvas.toBlob((blob) => {
      if (!blob) return;
      const a = document.createElement("a");
      const name = (current.title && current.title !== "?" ? current.title : t.easel.picture)
        .replace(/[\\/:*?"<>|]+/g, "").trim() || "picture";
      a.href = URL.createObjectURL(blob);
      a.download = `${name}.png`;
      document.body.append(a);  // some browsers ignore the file name otherwise
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    }, "image/png");
  };
  // Fixed size, so the browser draws the SVG sharp at the PNG's size.
  img.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(
    current.picture.replace("<svg ", `<svg width="${SAVE_SIZE}" height="${SAVE_SIZE}" `));
}

export function initEasel({ busy }) {
  canBusy = busy;
  $("easel-undo").addEventListener("click", undo);
  $("easel-save").addEventListener("click", save);
}
