import { FilesetResolver, HandLandmarker } from "./vendor/vision_bundle.mjs";

const $ = (id) => document.getElementById(id);

// localStorage throws in some privacy modes (e.g. storage/cookies blocked).
const store = {
  get(k) { try { return localStorage.getItem(k); } catch { return null; } },
  set(k, v) { try { localStorage.setItem(k, v); } catch { /* ignore */ } },
};

/* ------------------------------------------------------------ page setup */
// Point the hero button at the right download for this visitor.
(() => {
  const ua = navigator.userAgent;
  // iPadOS reports itself as a Mac, so also check for a touch screen.
  const mobile = /Android|iPhone|iPad|iPod|Mobile/i.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1);
  if (mobile) {
    $("mobileNote").hidden = false;
    $("heroDl").textContent = "See downloads";
    return;
  }
  const os = /CrOS/.test(ua) ? null
    : /Windows/.test(ua) ? "win" : /Mac/.test(ua) ? "mac" : /Linux|X11/.test(ua) ? "linux" : null;
  if (!os) return;
  const card = document.querySelector(`.dl .card[data-os="${os}"]`);
  if (!card) return;
  card.classList.add("mine");
  card.querySelector("h3").insertAdjacentHTML("beforeend", '<span class="tag">Your computer</span>');
  const link = card.querySelector("a.btn");
  $("heroDl").href = link.href;
  $("heroDl").textContent = link.textContent;
})();

// Demo widgets (work with a normal mouse and keyboard too).
const emojis = ["🍎", "🚀", "🎧", "🌵", "🎲", "💡", "🐙", "⚡", "🍩"];
for (const e of emojis) {
  const t = document.createElement("button");
  t.type = "button";
  t.className = "tile";
  t.textContent = e;
  t.setAttribute("aria-pressed", "false");
  t.addEventListener("click", () => t.setAttribute("aria-pressed", String(t.classList.toggle("on"))));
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

// Demo context menu.
const menu = $("menu");
const menuItems = [...menu.querySelectorAll("[role=menuitem]")];
function showMenu(x, y) {
  menu.style.display = "block";
  // Keep it inside the viewport (flip to the other side of the pointer if needed).
  const w = menu.offsetWidth, h = menu.offsetHeight;
  if (x + w > innerWidth - 8) x = Math.max(8, x - w);
  if (y + h > innerHeight - 8) y = Math.max(8, y - h);
  menu.style.left = x + "px";
  menu.style.top = y + "px";
  menuItems[0].focus({ preventScroll: true });
}
function hideMenu() {
  if (menu.style.display !== "block") return;
  menu.style.display = "none";
  if (menu.contains(document.activeElement)) $("rctarget").focus({ preventScroll: true });
}
$("rctarget").addEventListener("contextmenu", (e) => {
  e.preventDefault();
  let { clientX: x, clientY: y } = e;
  if (!x && !y) { // keyboard-opened menu: anchor it to the target
    const r = e.currentTarget.getBoundingClientRect();
    x = r.left + r.width / 2; y = r.top + r.height / 2;
  }
  showMenu(x, y);
});
menuItems.forEach((d) => {
  d.addEventListener("click", () => {
    toast(`You chose "${d.textContent}"`);
    hideMenu();
  });
  d.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); d.click(); }
  });
});
menu.addEventListener("keydown", (e) => {
  const i = menuItems.indexOf(document.activeElement);
  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    e.preventDefault();
    const n = menuItems.length;
    menuItems[(i + (e.key === "ArrowDown" ? 1 : n - 1)) % n].focus();
  } else if (e.key === "Escape" || e.key === "Tab") {
    hideMenu();
  }
});
document.addEventListener("click", (e) => { if (!menu.contains(e.target)) hideMenu(); }, true);
document.addEventListener("contextmenu", (e) => { if (!$("rctarget").contains(e.target) && !menu.contains(e.target)) hideMenu(); }, true);
document.addEventListener("keydown", (e) => { if (e.key === "Escape") hideMenu(); });
// The menu is position:fixed, so close it instead of leaving it floating when the page scrolls.
addEventListener("scroll", hideMenu, { passive: true });
addEventListener("resize", hideMenu);

// Dragging, shared by the real mouse and the hand cursor. Coordinates are viewport (client) pixels.
const drag = { el: $("draggable"), zone: $("dragzone"), active: false, dx: 0, dy: 0 };
function placeDraggable(left, top) {
  const maxX = drag.zone.clientWidth - drag.el.offsetWidth, maxY = drag.zone.clientHeight - drag.el.offsetHeight;
  drag.el.style.left = Math.min(Math.max(left, 0), Math.max(maxX, 0)) + "px";
  drag.el.style.top = Math.min(Math.max(top, 0), Math.max(maxY, 0)) + "px";
}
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
  // style.left/top are relative to the zone's padding box, i.e. inside its border.
  placeDraggable(x - z.left - drag.zone.clientLeft - drag.dx, y - z.top - drag.zone.clientTop - drag.dy);
}
function dragEnd() {
  drag.active = false;
  drag.el.classList.remove("dragging");
}
drag.el.addEventListener("pointerdown", (e) => {
  if (e.button !== 0) return;
  drag.el.setPointerCapture(e.pointerId);
  dragStart(e.clientX, e.clientY);
});
drag.el.addEventListener("pointermove", (e) => dragMove(e.clientX, e.clientY));
drag.el.addEventListener("pointerup", dragEnd);
drag.el.addEventListener("pointercancel", dragEnd);
drag.el.addEventListener("lostpointercapture", () => { if (!hc.dragging) dragEnd(); });
drag.el.addEventListener("keydown", (e) => {
  const step = e.shiftKey ? 40 : 10;
  const dir = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key];
  if (!dir) return;
  e.preventDefault();
  placeDraggable(drag.el.offsetLeft + dir[0] * step, drag.el.offsetTop + dir[1] * step);
});
addEventListener("resize", () => placeDraggable(drag.el.offsetLeft, drag.el.offsetTop));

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
const CLICKABLE = "button, a, [role=menuitem], .rctarget";
const clickable = (el) => el && el.closest(CLICKABLE);

function elementAt(x, y) { return document.elementFromPoint(x, y); }

function scrollTarget(el) {
  for (let n = el; n && n !== document.body; n = n.parentElement) {
    const oy = getComputedStyle(n).overflowY;
    if ((oy === "auto" || oy === "scroll") && n.scrollHeight > n.clientHeight) return n;
  }
  return window;
}

// Scroll immediately: the page has CSS smooth scrolling, which would otherwise
// restart a smooth animation on every frame and make hand scrolling lag.
function scrollNow(target, dy) {
  try { target.scrollBy({ top: dy, behavior: "instant" }); }
  catch { target.scrollBy(0, dy); }
}

function releaseAll() {
  if (hc.dragging) dragEnd();
  if (hc.pressEl) hc.pressEl.classList.remove("pressed");
  Object.assign(hc, { leftDown: false, pressEl: null, dragging: false, rightPinched: false, scrollPrev: null });
  hc.fx.reset(); hc.fy.reset();
}

function setHover(el) {
  const target = clickable(el) || null;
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
      if (dy) scrollNow(scrollTarget(elementAt(hc.x, hc.y)), dy);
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
      if (under && hc.pressEl.isConnected && hc.pressEl.contains(under) && !hc.pressEl.disabled) {
        hc.pressEl.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true, view: window, detail: 1, clientX: hc.x, clientY: hc.y }));
      }
    }
    Object.assign(hc, { leftDown: false, pressEl: null, dragging: false });
  }

  // Right pinch
  if (!hc.leftDown) {
    if (!hc.rightPinched && pinchR < PINCH_ON) {
      hc.rightPinched = true;
      const el = elementAt(hc.x, hc.y);
      const ev = new MouseEvent("contextmenu", { bubbles: true, cancelable: true, view: window, button: 2, buttons: 2, clientX: hc.x, clientY: hc.y });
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

const stateEl = $("state"), fpsEl = $("fps");
const legendItems = [...document.querySelectorAll("#legend li")];
let lastState = null;
function renderCursor(state) {
  cursorEl.style.transform = `translate(${hc.x}px, ${hc.y}px)`;
  cursorEl.className = state === "clutch" ? "clutch" : state === "scroll" ? "scroll"
    : hc.leftDown ? "down" : state === "no hand" ? "idle" : "";
  if (state === lastState) return;
  lastState = state;
  stateEl.textContent = state;
  stateEl.classList.toggle("live", state !== "no hand" && state !== "off");
  const legendKey = state === "drag" ? "click" : state;
  legendItems.forEach((li) => li.classList.toggle("active", li.dataset.s === legendKey));
}

/* ------------------------------------------------------------ camera + model */
const video = $("video"), canvas = $("overlay"), ctx = canvas.getContext("2d");
const placeholder = $("placeholder"), startBtn = $("startBtn");
let landmarker = null, useCPU = false, running = false, stream = null, rafId = 0;
let lastVideoTime = -1, lastTs = 0;
// Video is not mirrored before detection, so MediaPipe reports your right hand as "Left".
let wantLabel = store.get("gm-hand") === "Right" ? "Right" : "Left";

const CONNECTIONS = HandLandmarker.HAND_CONNECTIONS;

async function loadModel() {
  const fileset = await FilesetResolver.forVisionTasks(new URL("./vendor/wasm", import.meta.url).href);
  const opts = (delegate) => ({
    baseOptions: { modelAssetPath: new URL("./models/hand_landmarker.task", import.meta.url).href, delegate },
    runningMode: "VIDEO", numHands: 2,
    minHandDetectionConfidence: 0.6, minTrackingConfidence: 0.5,
  });
  if (!useCPU) {
    try { return await HandLandmarker.createFromOptions(fileset, opts("GPU")); }
    catch (err) { console.warn("GPU hand tracking unavailable, using CPU", err); useCPU = true; }
  }
  return await HandLandmarker.createFromOptions(fileset, opts("CPU"));
}

function cameraError(err) {
  if (!navigator.mediaDevices?.getUserMedia) return "This browser can't use the camera on this page.<br>Try a recent Chrome, Edge, Firefox or Safari.";
  switch (err?.name) {
    case "NotAllowedError": case "SecurityError":
      return "Camera permission was blocked.<br>Allow it in your browser's address bar and try again.";
    case "NotFoundError": case "OverconstrainedError":
      return "No camera was found.<br>Plug one in and try again.";
    case "NotReadableError": case "AbortError":
      return "The camera is busy.<br>Close other apps that use it and try again.";
    default: {
      const div = document.createElement("div");
      div.textContent = `Couldn't start: ${err?.message || err}`;
      return div.innerHTML;
    }
  }
}

function stopStream() {
  stream?.getTracks().forEach((t) => t.stop());
  stream = null;
  video.srcObject = null;
}

async function start() {
  startBtn.disabled = true;
  startBtn.textContent = "Starting…";
  let phase = "camera";
  try {
    if (!navigator.mediaDevices?.getUserMedia) throw new TypeError("getUserMedia is not available");
    // Ask for the camera first so the permission prompt shows up right away.
    stream = await navigator.mediaDevices.getUserMedia({ video: { width: 640, height: 480, facingMode: "user" }, audio: false });
    stream.getVideoTracks()[0]?.addEventListener("ended", () => { if (running) stop("The camera was disconnected."); });
    video.srcObject = stream;
    await video.play();
    if (!landmarker) {
      phase = "model";
      placeholder.textContent = "Loading hand tracking…";
      placeholder.classList.add("over");
      landmarker = await loadModel();
    }
    placeholder.style.display = "none";
    placeholder.classList.remove("over");
    cursorEl.style.display = "block";
    running = true;
    lastVideoTime = -1;
    startBtn.textContent = "Stop camera";
    cancelAnimationFrame(rafId);
    rafId = requestAnimationFrame(loop);
  } catch (err) {
    console.error(err);
    stopStream();
    startBtn.textContent = "Start camera";
    placeholder.classList.remove("over");
    placeholder.style.display = "";
    placeholder.innerHTML = phase === "model"
      ? "Couldn't load hand tracking.<br>Check your connection and try again, or try another browser."
      : cameraError(err);
  } finally {
    startBtn.disabled = false;
  }
}

function stop(message) {
  running = false;
  cancelAnimationFrame(rafId);
  stopStream();
  releaseAll();
  setHover(null);
  cursorEl.style.display = "none";
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  placeholder.style.display = "";
  placeholder.innerHTML = message || "Camera is off.<br>Video never leaves your computer.";
  startBtn.textContent = "Start camera";
  fpsEl.textContent = "";
  renderCursor("off");
}

let fps = 0, tPrev = performance.now();
function loop() {
  if (!running) return;
  rafId = requestAnimationFrame(loop);
  if (video.currentTime === lastVideoTime || video.readyState < 2) return;
  lastVideoTime = video.currentTime;
  // detectForVideo needs strictly increasing timestamps (ms).
  const nowMs = Math.max(performance.now(), lastTs + 1);
  lastTs = nowMs;
  let res;
  try {
    res = landmarker.detectForVideo(video, nowMs);
  } catch (err) {
    console.error(err);
    // Most likely the GPU/WebGL backend failed. Fall back to CPU on the next start.
    try { landmarker.close(); } catch { /* ignore */ }
    landmarker = null;
    const retry = !useCPU;
    useCPU = true;
    stop(retry ? "Hand tracking hit a graphics error.<br>Press Start camera to try again without the GPU."
      : "Hand tracking stopped unexpectedly.<br>Reload the page to try again.");
    return;
  }

  let lm = null;
  res.handedness.forEach((h, i) => {
    if (!lm && h[0]?.categoryName === wantLabel) lm = res.landmarks[i].map((p) => ({ x: 1 - p.x, y: p.y }));
  });

  let state = "no hand";
  if (lm) state = updateHand(lm, nowMs / 1000);
  else releaseAll();
  if (!running) return; // a hand click may have pressed "Stop camera"
  renderCursor(state);
  drawHand(lm);

  fps = 0.9 * fps + 0.1 * (1000 / Math.max(nowMs - tPrev, 1));
  tPrev = nowMs;
  fpsEl.textContent = `${fps.toFixed(0)} fps`;
}

function drawHand(lm) {
  // Only resize the canvas when its displayed size changes (resizing clears it and is slow).
  const w = Math.round(canvas.clientWidth * devicePixelRatio);
  const h = Math.round(canvas.clientHeight * devicePixelRatio);
  if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
  ctx.clearRect(0, 0, w, h);
  // The video is shown with object-fit: cover, so map normalized video coords the same way.
  const vw = video.videoWidth || 4, vh = video.videoHeight || 3;
  const s = Math.max(w / vw, h / vh), dw = vw * s, dh = vh * s, ox = (w - dw) / 2, oy = (h - dh) / 2;
  const X = (x) => ox + x * dw, Y = (y) => oy + y * dh;
  ctx.lineWidth = devicePixelRatio;
  ctx.strokeStyle = "rgba(255,255,255,.25)";
  ctx.strokeRect(X(MARGIN), Y(MARGIN), (1 - 2 * MARGIN) * dw, (1 - 2 * MARGIN) * dh);
  if (!lm) return;
  ctx.lineWidth = 3 * devicePixelRatio;
  ctx.strokeStyle = "#36d6b5";
  ctx.beginPath();
  for (const { start, end } of CONNECTIONS) {
    ctx.moveTo(X(lm[start].x), Y(lm[start].y));
    ctx.lineTo(X(lm[end].x), Y(lm[end].y));
  }
  ctx.stroke();
  ctx.fillStyle = "#7c6cff";
  ctx.beginPath();
  for (const p of lm) {
    ctx.moveTo(X(p.x) + 4 * devicePixelRatio, Y(p.y));
    ctx.arc(X(p.x), Y(p.y), 4 * devicePixelRatio, 0, Math.PI * 2);
  }
  ctx.fill();
}

startBtn.addEventListener("click", () => (running ? stop() : start()));
$("swapBtn").addEventListener("click", () => {
  wantLabel = wantLabel === "Left" ? "Right" : "Left";
  store.set("gm-hand", wantLabel);
  releaseAll();
  toast(`Now following your ${wantLabel === "Left" ? "right" : "left"} hand`);
});
document.addEventListener("visibilitychange", () => { if (document.hidden && running) releaseAll(); });

// Test hook: open the page with #debug to drive the gesture logic from the console.
if (location.hash === "#debug") window.__gm = { updateHand, renderCursor, releaseAll, hc, drag };
