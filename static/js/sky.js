// The live sky: asks the server for the time of day and the weather and puts
// them on <body> as data-phase and data-weather; sky.css draws the rest.
// No AI call: the server works it out from the sunrise, sunset and weather
// it already has for the weather tool.
//
// Preview any sky with ?sky=dusk-rain (or ?sky=day, ?sky=night-snow…).

const PHASES = ["dawn", "day", "dusk", "night"];
const WEATHERS = ["clear", "cloudy", "fog", "rain", "snow", "storm"];
const REFRESH_MS = 10 * 60 * 1000;
const FIRST_ANSWER_MS = 1500;  // don't keep the greeting waiting for a slow weather service

// Same rough hours the server uses when it has no location.
function clockPhase(d = new Date()) {
  const m = d.getHours() * 60 + d.getMinutes();
  return m >= 6 * 60 + 15 && m < 7 * 60 + 45 ? "dawn" : m >= 7 * 60 + 45 && m < 17 * 60 + 15 ? "day"
       : m >= 17 * 60 + 15 && m < 18 * 60 + 45 ? "dusk" : "night";
}

function preview() {
  const [phase, weather] = (new URLSearchParams(location.search).get("sky") || "").split("-");
  if (!PHASES.includes(phase)) return null;
  return { phase, weather: WEATHERS.includes(weather) ? weather : "clear" };
}

let real = { phase: clockPhase(), weather: "clear" };  // what it is like outside
let mode = "live";
let timer = null;

function draw() {
  const shown = preview() || (mode === "night" ? { phase: "night", weather: "clear" } : real);
  document.body.dataset.phase = shown.phase;
  document.body.dataset.weather = shown.weather;
}

async function refresh() {
  try {
    const res = await fetch("/api/sky");
    const data = await res.json();
    if (PHASES.includes(data.phase)) {
      real = { phase: data.phase, weather: WEATHERS.includes(data.weather) ? data.weather : "clear" };
    }
  } catch (e) {
    real = { phase: clockPhase(), weather: real.weather };
  }
  draw();
}

// Time of day outside, also when the sky is set to "always night" (for the greeting).
export function timeOfDay() {
  return preview()?.phase || real.phase;
}

// "live" follows the time and weather; "night" keeps the night sky.
export function setSkyMode(next) {
  mode = next === "night" ? "night" : "live";
  draw();
}

// Starts the sky; resolves once the first answer is in (or after a short wait).
export function startSky(initialMode) {
  mode = initialMode === "night" ? "night" : "live";
  draw();
  clearInterval(timer);
  timer = setInterval(refresh, REFRESH_MS);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
  return Promise.race([refresh(), new Promise((resolve) => setTimeout(resolve, FIRST_ANSWER_MS))]);
}
