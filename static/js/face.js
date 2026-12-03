// Bublina's face. Two layers:
//  - the talk state (idle/listening/thinking/speaking/playing) from main.js drives motion,
//  - the emotion from Claude's reply drives eyes, brows, cheeks and head tilt.
// The emotion stays while speaking and for a few seconds afterwards, then the
// face relaxes back to neutral.

const face = document.getElementById("face");
const body = document.body;
const EMOTIONS = ["neutral", "happy", "excited", "curious", "surprised", "silly", "caring", "thinking"];
const MOUTHS = { neutral: "soft", happy: "smile", excited: "grin", curious: "o", surprised: "o",
                 silly: "silly", caring: "soft", thinking: "flat" };
const EMOTION_HOLD_MS = 4500;
let emotion = "neutral", emotionTimer = null;
let talkState = "idle";

function updateMouth() {
  face.dataset.mouth = talkState === "speaking" ? "open" : talkState === "listening" ? "o"
                     : talkState === "thinking" ? "flat" : talkState === "playing" ? "grin"
                     : MOUTHS[emotion] || "soft";
}

function holdEmotion() {
  clearTimeout(emotionTimer);
  emotionTimer = setTimeout(() => { if (talkState === "idle") setEmotion("neutral"); }, EMOTION_HOLD_MS);
}

export function setEmotion(next) {
  clearTimeout(emotionTimer);
  emotion = EMOTIONS.includes(next) ? next : "neutral";
  body.dataset.emotion = emotion;
  updateMouth();
}

export function setTalkState(next) {
  talkState = next;
  updateMouth();
  if (next === "idle" && emotion !== "neutral") holdEmotion();
}

(function blinkLoop() {
  setTimeout(() => {
    face.classList.add("blink");
    setTimeout(() => face.classList.remove("blink"), 130);
    blinkLoop();
  }, 2200 + Math.random() * 4000);
})();

// ---------------------------------------------------------------- lip sync
// The mouth opens as wide as the voice is loud. If Web Audio is missing (or
// stays silent), the CSS "talk" animation is used instead.
let audioCtx = null, analyser = null, samples = null, lipFrame = 0;

export function setupLipSync(player) {
  if (audioCtx || !(window.AudioContext || window.webkitAudioContext)) return;
  try {
    audioCtx = new (window.AudioContext || window.webkitAudioContext)();
    analyser = audioCtx.createAnalyser();
    analyser.fftSize = 512;
    samples = new Uint8Array(analyser.fftSize);
    const source = audioCtx.createMediaElementSource(player);
    source.connect(analyser);
    analyser.connect(audioCtx.destination);
  } catch (e) {
    console.warn("lip sync off:", e);
    audioCtx = analyser = null;
  }
}

export function resumeLipSync() {
  if (audioCtx && audioCtx.state === "suspended") audioCtx.resume().catch(() => {});
}

export function startLipSync() {
  cancelAnimationFrame(lipFrame);
  if (!analyser) return;
  let open = 0, heard = false;
  const started = performance.now();
  const tick = () => {
    if (talkState !== "speaking") { face.classList.remove("lipsync"); face.style.removeProperty("--open"); return; }
    analyser.getByteTimeDomainData(samples);
    let sum = 0;
    for (let i = 0; i < samples.length; i++) { const v = (samples[i] - 128) / 128; sum += v * v; }
    const level = Math.min(1, Math.sqrt(sum / samples.length) * 5);
    if (level > 0.02) heard = true;
    open += (level - open) * (level > open ? 0.6 : 0.3);  // open fast, close a bit slower
    if (heard) {
      face.classList.add("lipsync");
      face.style.setProperty("--open", open.toFixed(3));
    } else if (performance.now() - started > 600) {
      face.classList.remove("lipsync");  // nothing readable: keep the CSS animation
    }
    lipFrame = requestAnimationFrame(tick);
  };
  lipFrame = requestAnimationFrame(tick);
}
