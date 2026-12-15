import { FilesetResolver, HandLandmarker } from "./vendor/vision_bundle.mjs";

const $ = (id) => document.getElementById(id);

/* ------------------------------------------------------------ page setup */
// Point the hero button at the right download for this visitor.
(() => {
  const ua = navigator.userAgent;
  const os = /Windows/.test(ua) ? "win" : /Mac/.test(ua) ? "mac" : /Linux|X11/.test(ua) ? "linux" : null;
  if (!os) return;
  const card = document.querySelector(`.dl .card[data-os="${os}"]`);
  card.classList.add("mine");
  card.querySelector("h3").insertAdjacentHTML("beforeend", '<span class="tag">Your computer</span>');
  const link = card.querySelector("a.btn");
  $("heroDl").href = link.href;
  $("heroDl").textContent = link.textContent;
})();

// Demo widgets (work with a normal mouse too).
const emojis = ["🍎", "🚀", "🎧", "🌵", "🎲", "💡", "🐙", "⚡", "🍩"];
for (const e of emojis) {
  const t = document.createElement("div");
  t.className = "tile";
  t.textContent = e;
  t.addEventListener("click", () => t.classList.toggle("on"));
  $("tiles").appendChild(t);
}
$("scrollbox").innerHTML = Array.from({ length: 40 }, (_, i) => `<div>Item ${i + 1}</div>`).join("");

const toastEl = $("toast");
let toastTimer;
function toast(msg) {
  toastEl.textContent = msg;
  toastEl.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toastEl.classList.remove("show"), 1400);
}

const menu = $("menu");
function showMenu(x, y) {
  menu.style.left = x + "px";
  menu.style.top = y + "px";
  menu.style.display = "block";
}
$("rctarget").addEventListener("contextmenu", (e) => {
  e.preventDefault();
  showMenu(e.clientX, e.clientY);
});
menu.querySelectorAll("div").forEach((d) =>
  d.addEventListener("click", () => {
    toast(`You chose "${d.textContent}"`);
    menu.style.display = "none";
  }));
document.addEventListener("click", (e) => { if (!menu.contains(e.target)) menu.style.display = "none"; }, true);

// Dragging, shared by the real mouse and the hand cursor.
const drag = { el: $("draggable"), zone: $("dragzone"), active: false, dx: 0, dy: 0 };
function dragStart(x, y) {
  const r = drag.el.getBoundingClientRect();
  drag.active = true;
  drag.dx = x - r.left;
  drag.dy = y - r.top;
  drag.el.classList.add("dragging");
}
function dragMove(x, y) {
  if (!drag.active) return;
  const z = drag.zone.getBoundingClientRect();
  const maxX = z.width - drag.el.offsetWidth, maxY = z.height - drag.el.offsetHeight;
  drag.el.style.left = Math.min(Math.max(x - z.left - drag.dx, 0), maxX) + "px";
  drag.el.style.top = Math.min(Math.max(y - z.top - drag.dy, 0), maxY) + "px";
}
function dragEnd() {
  drag.active = false;
  drag.el.classList.remove("dragging");
}
drag.el.addEventListener("pointerdown", (e) => { drag.el.setPointerCapture(e.pointerId); dragStart(e.clientX, e.clientY); });
drag.el.addEventListener("pointermove", (e) => dragMove(e.clientX, e.clientY));
drag.el.addEventListener("pointerup", dragEnd);

/* ------------------------------------------------------------ smoothing */
class OneEuro {
  constructor(minCutoff = 1.2, beta = 0.02, dCutoff = 1.0) {
    Object.assign(this, { minCutoff, beta, dCutoff });
    this.reset();
  }
  reset() { this.x = this.dx = this.t = null; }
  static alpha(cutoff, dt) { const tau = 1 / (2 * Math.PI * cutoff); return 1 / (1 + tau / dt); }
  filter(x, t) {
    if (this.t === null) { this.x = x; this.dx = 0; this.t = t; return x; }
    const dt = Math.max(t - this.t, 1e-3);
    const ad = OneEuro.alpha(this.dCutoff, dt);
    this.dx = ad * ((x - this.x) / dt) + (1 - ad) * this.dx;
    const a = OneEuro.alpha(this.minCutoff + this.beta * Math.abs(this.dx), dt);
    this.x = a * x + (1 - a) * this.x;
    this.t = t;
    return this.x;
  }
}

/* ------------------------------------------------------------ hand cursor */
const cursorEl = $("hcursor");
const MARGIN = 0.18, PINCH_ON = 0.28, PINCH_OFF = 0.40, CLICK_FREEZE = 0.18;
const hc = {
  x: innerWidth / 2, y: innerHeight / 2, fx: new OneEuro(), fy: new OneEuro(),
  offx: 0, offy: 0, resume: false,
  leftDown: false, leftSince: 0, pressEl: null, dragging: false,
  rightPinched: false, scrollPrev: null, hoverEl: null, state: "no hand",
};

const d = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);
const clickable = (el) => el && el.closest("button, a, .tile, .menu div, .rctarget");

function elementAt(x, y) { return document.elementFromPoint(x, y); }

function scrollTarget(el) {
  for (let n = el; n && n !== document.body; n = n.parentElement) {
    const oy = getComputedStyle(n).overflowY;
    if ((oy === "auto" || oy === "scroll") && n.scrollHeight > n.clientHeight) return n;
  }
  return window;
}

function releaseAll() {
  if (hc.dragging) dragEnd();
  if (hc.pressEl) hc.pressEl.classList.remove("pressed");
  Object.assign(hc, { leftDown: false, pressEl: null, dragging: false, rightPinched: false, scrollPrev: null });
  hc.fx.reset(); hc.fy.reset();
}

function setHover(el) {
  const target = el && el.closest(".menu div");
  if (target === hc.hoverEl) return;
  hc.hoverEl?.classList.remove("hover");
  target?.classList.add("hover");
  hc.hoverEl = target;
}

function updateHand(lm, now) {
  const size = d(lm[0], lm[9]) || 1e-6;
  const pinchL = d(lm[4], lm[8]) / size;
  const pinchR = d(lm[4], lm[12]) / size;
  const ext = (tip, pip) => d(lm[tip], lm[0]) > d(lm[pip], lm[0]) * 1.1;
  const idx = ext(8, 6), mid = ext(12, 10), ring = ext(16, 14), pinky = ext(20, 18);
  const ax = (lm[5].x + lm[9].x) / 2, ay = (lm[5].y + lm[9].y) / 2;

  // Fist: clutch
  if (!(idx || mid || ring || pinky) && pinchL > PINCH_OFF) {
    releaseAll();
    hc.resume = true;
    return "clutch";
  }

  // Peace sign: scroll
  if (idx && mid && !ring && !pinky && !hc.leftDown && pinchL > PINCH_OFF) {
    if (hc.scrollPrev !== null) {
      const dy = (ay - hc.scrollPrev) * innerHeight * 2.5;
      scrollTarget(elementAt(hc.x, hc.y)).scrollBy(0, dy);
    }
    hc.scrollPrev = ay;
    hc.fx.reset(); hc.fy.reset();
    hc.resume = true;
    return "scroll";
  }
  hc.scrollPrev = null;

  // Left pinch: press / drag / click
  if (!hc.leftDown && pinchL < PINCH_ON) {
    hc.leftDown = true;
    hc.leftSince = now;
    const el = elementAt(hc.x, hc.y);
    if (el && el.closest(".draggable")) {
      hc.dragging = true;
      dragStart(hc.x, hc.y);
    } else {
      hc.pressEl = clickable(el) || el;
      hc.pressEl?.classList.add("pressed");
    }
  } else if (hc.leftDown && pinchL > PINCH_OFF) {
    if (hc.dragging) dragEnd();
    else if (hc.pressEl) {
      hc.pressEl.classList.remove("pressed");
      const under = elementAt(hc.x, hc.y);
      if (under && (hc.pressEl === under || hc.pressEl.contains(under))) {
        hc.pressEl.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true, clientX: hc.x, clientY: hc.y }));
      }
    }
    Object.assign(hc, { leftDown: false, pressEl: null, dragging: false });
  }

  // Right pinch
  if (!hc.leftDown) {
    if (!hc.rightPinched && pinchR < PINCH_ON) {
      hc.rightPinched = true;
      const el = elementAt(hc.x, hc.y);
      const ev = new MouseEvent("contextmenu", { bubbles: true, cancelable: true, clientX: hc.x, clientY: hc.y });
      if (el && el.dispatchEvent(ev)) toast("Right click");
    } else if (hc.rightPinched && pinchR > PINCH_OFF) {
      hc.rightPinched = false;
    }
  }

  // Move
  const m = MARGIN;
  let sx = Math.min(Math.max((ax - m) / (1 - 2 * m), 0), 1) * (innerWidth - 1);
  let sy = Math.min(Math.max((ay - m) / (1 - 2 * m), 0), 1) * (innerHeight - 1);
  if (hc.resume) { hc.offx = hc.x - sx; hc.offy = hc.y - sy; hc.resume = false; }
  sx = Math.min(Math.max(sx + hc.offx, 0), innerWidth - 1);
  sy = Math.min(Math.max(sy + hc.offy, 0), innerHeight - 1);
  sx = hc.fx.filter(sx, now);
  sy = hc.fy.filter(sy, now);
  const frozen = hc.leftDown && !hc.dragging && now - hc.leftSince < CLICK_FREEZE;
  if (!frozen && !hc.rightPinched) { hc.x = sx; hc.y = sy; }
  if (hc.dragging) dragMove(hc.x, hc.y);
  setHover(elementAt(hc.x, hc.y));

  if (hc.leftDown) return hc.dragging ? "drag" : "click";
  if (hc.rightPinched) return "right click";
  return "move";
}

function renderCursor(state) {
  cursorEl.style.transform = `translate(${hc.x}px, ${hc.y}px)`;
  cursorEl.className = state === "clutch" ? "clutch" : state === "scroll" ? "scroll" : hc.leftDown ? "down" : "";
  const st = $("state");
  st.textContent = state;
  st.classList.toggle("live", state !== "no hand");
  const legendKey = state === "drag" ? "click" : state;
  document.querySelectorAll("#legend li").forEach((li) => li.classList.toggle("active", li.dataset.s === legendKey));
}

/* ------------------------------------------------------------ camera + model */
const video = $("video"), canvas = $("overlay"), ctx = canvas.getContext("2d");
let landmarker = null, running = false, stream = null, lastVideoTime = -1;
// Video is not mirrored before detection, so MediaPipe reports your right hand as "Left".
let wantLabel = localStorage.getItem("gm-hand") || "Left";

const CONNECTIONS = HandLandmarker.HAND_CONNECTIONS;

async function loadModel() {
  const fileset = await FilesetResolver.forVisionTasks(new URL("./vendor/wasm", import.meta.url).href);
  const opts = (delegate) => ({
    baseOptions: { modelAssetPath: new URL("./models/hand_landmarker.task", import.meta.url).href, delegate },
    runningMode: "VIDEO", numHands: 2,
    minHandDetectionConfidence: 0.6, minTrackingConfidence: 0.5,
  });
  try { return await HandLandmarker.createFromOptions(fileset, opts("GPU")); }
  catch { return await HandLandmarker.createFromOptions(fileset, opts("CPU")); }
}

async function start() {
  const btn = $("startBtn");
  btn.disabled = true;
  try {
    btn.textContent = "Loading…";
    landmarker ??= await loadModel();
    stream = await navigator.mediaDevices.getUserMedia({ video: { width: 640, height: 480, facingMode: "user" } });
    video.srcObject = stream;
    await video.play();
    $("placeholder").style.display = "none";
    cursorEl.style.display = "block";
    running = true;
    btn.textContent = "Stop camera";
    requestAnimationFrame(loop);
  } catch (err) {
    console.error(err);
    btn.textContent = "Start camera";
    $("placeholder").innerHTML = err.name === "NotAllowedError"
      ? "Camera permission was blocked.<br>Allow it in your browser's address bar and try again."
      : `Couldn't start: ${err.message || err}`;
  } finally {
    btn.disabled = false;
  }
}

function stop() {
  running = false;
  stream?.getTracks().forEach((t) => t.stop());
  releaseAll();
  setHover(null);
  cursorEl.style.display = "none";
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  $("placeholder").style.display = "";
  $("placeholder").innerHTML = "Camera is off.<br>Video never leaves your computer.";
  $("startBtn").textContent = "Start camera";
  renderCursor("off");
}

let fps = 0, tPrev = performance.now();
function loop() {
  if (!running) return;
  if (video.currentTime !== lastVideoTime && video.readyState >= 2) {
    lastVideoTime = video.currentTime;
    const nowMs = performance.now();
    const res = landmarker.detectForVideo(video, nowMs);

    let lm = null;
    res.handedness.forEach((h, i) => {
      if (!lm && h[0].categoryName === wantLabel) lm = res.landmarks[i].map((p) => ({ x: 1 - p.x, y: p.y }));
    });

    let state = "no hand";
    if (lm) state = updateHand(lm, nowMs / 1000);
    else releaseAll();
    renderCursor(state);
    drawHand(lm);

    fps = 0.9 * fps + 0.1 * (1000 / Math.max(nowMs - tPrev, 1));
    tPrev = nowMs;
    $("fps").textContent = `${fps.toFixed(0)} fps`;
  }
  requestAnimationFrame(loop);
}

function drawHand(lm) {
  const w = (canvas.width = canvas.clientWidth * devicePixelRatio);
  const h = (canvas.height = canvas.clientHeight * devicePixelRatio);
  ctx.clearRect(0, 0, w, h);
  ctx.strokeStyle = "rgba(255,255,255,.25)";
  ctx.strokeRect(MARGIN * w, MARGIN * h, (1 - 2 * MARGIN) * w, (1 - 2 * MARGIN) * h);
  if (!lm) return;
  ctx.lineWidth = 3 * devicePixelRatio;
  ctx.strokeStyle = "#36d6b5";
  for (const { start, end } of CONNECTIONS) {
    ctx.beginPath();
    ctx.moveTo(lm[start].x * w, lm[start].y * h);
    ctx.lineTo(lm[end].x * w, lm[end].y * h);
    ctx.stroke();
  }
  ctx.fillStyle = "#7c6cff";
  for (const p of lm) {
    ctx.beginPath();
    ctx.arc(p.x * w, p.y * h, 4 * devicePixelRatio, 0, Math.PI * 2);
    ctx.fill();
  }
}

$("startBtn").addEventListener("click", () => (running ? stop() : start()));
$("swapBtn").addEventListener("click", () => {
  wantLabel = wantLabel === "Left" ? "Right" : "Left";
  localStorage.setItem("gm-hand", wantLabel);
  releaseAll();
  toast("Switched hands");
});
document.addEventListener("visibilitychange", () => { if (document.hidden && running) releaseAll(); });
