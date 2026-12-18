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
  const file = link.href.split("/").pop();
  $("heroDl").href = link.href;
  $("heroDl").textContent = link.textContent;
  // Under the button: what you're getting, and (Windows) where the install steps are.
  const meta = $("dlMeta");
  meta.innerHTML = `${file} <span data-size="${file}" data-prefix="· "></span>` +
    (os === "win" ? ' · <a href="#install">How to install (3 clicks)</a>' : "");
  meta.hidden = false;
  if (os === "win") {
    // The download starts in the background; show the steps for what comes next.
    $("heroDl").addEventListener("click", () => setTimeout(() => {
      $("install").scrollIntoView({ block: "start" });
      $("steps").classList.add("flash");
      setTimeout(() => $("steps").classList.remove("flash"), 2500);
    }, 400));
  }
})();

// File sizes from the latest release (best effort: the page works without them).
(async () => {
  const spans = document.querySelectorAll("[data-size]");
  if (!spans.length) return;
  try {
    const r = await fetch("https://api.github.com/repos/FINLABPH/ghostmouse/releases/latest",
      { headers: { Accept: "application/vnd.github+json" } });
    if (!r.ok) return;
    const sizes = Object.fromEntries(((await r.json()).assets || []).map((a) => [a.name, a.size]));
    for (const el of spans) {
      const n = sizes[el.dataset.size];
      if (n) el.textContent = (el.dataset.prefix || "") + Math.round(n / 1e6) + " MB" + (el.dataset.suffix || "");
    }
  } catch { /* offline or rate-limited: leave the sizes out */ }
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
// A port of GestureMouse in hand_mouse.py (the desktop app), driving a cursor on this page.
const cursorEl = $("hcursor");
const PINCH_ON = 0.28, PINCH_OFF = 0.40;  // pinch distance / palm size to start / end a pinch
const CLICK_FREEZE = 0.18;  // seconds the cursor holds still after a press and after a release
const CONFIRM = 2;          // frames a fist / scroll / right-button pose must persist before it acts
const LOST_GRACE = 0.3;     // seconds a lost hand keeps its state (a dropped frame shouldn't end a drag)
const DEADBAND = 0.0025;    // hand movement (fraction of the page width) ignored while the hand is still
const SPIKE = 0.015;        // a sudden one-frame jump bigger than this (fraction of the frame) waits a frame
const DRAG_PRECISION = 0.5; // while dragging (pinch style), slow moves get this much of the normal gain
// Relative movement, like a trackpad.
const BASE_GAIN = 1.6, MAX_GAIN = 6.0; // cursor px per px of hand motion: slow ... flick
const REF_PALM = 0.18;      // typical palm length (wrist to middle knuckle), fraction of the frame
const PRE_PINCH = 0.5;      // finger mode: hold the cursor once the thumb comes this close
const TRIG_ON = 0.33, TRIG_OFF = 0.45; // trigger style: thumb on the index base = button down / up
const EDGE = 0.10;          // hand this close to the camera's side edge keeps the cursor gliding
const GLIDE = 1.2;          // glide speed at the very edge, in page widths per second
// Joystick scrolling: hold the scroll sign above/below where you started it.
const SCROLL_DEADZONE = 0.035, SCROLL_MAX_PX = 1400; // px per second at full tilt
const SCROLL_HDEADZONE = 0.06; // sideways drift allowed before it scrolls sideways (pinch style)
// [tip, middle joint] of index, middle, ring, pinky
const FINGERS = [[8, 6], [12, 10], [16, 14], [20, 18]];

const hc = {
  x: innerWidth / 2, y: innerHeight / 2, fx: new OneEuro(), fy: new OneEuro(),
  prevH: null, lastT: null, lastSeen: null, palm: null, aspect: 1, speed: 1,
  pointer: store.get("gm-pointer") === "finger" ? "finger" : "hand", // follow the knuckles or the index tip
  style: store.get("gm-style") === "trigger" ? "trigger" : "pinch",  // pinch gestures or finger gun
  leftDown: false, leftSince: 0, leftCount: 0, releasedAt: -1, pressEl: null, dragging: false,
  rightPinched: false, rightCount: 0, rightDown: false, rightConf: 0,
  pose: null, poseCount: 0, scrollRef: null, scrollRefX: null, scrollAxis: null,
  band: null, rawH: null, rawV: 0, spikeWait: false, gliding: false, hoverEl: null, state: "no hand",
};

const clamp = (v, lo, hi) => Math.min(Math.max(v, lo), hi);
// Distances in camera-pixel proportions, so a sideways pinch isn't squashed.
const d = (a, b) => Math.hypot((a.x - b.x) * hc.aspect, a.y - b.y);
const CLICKABLE = "button, a, [role=menuitem], .rctarget";
const clickable = (el) => el && el.closest(CLICKABLE);

function elementAt(x, y) { return document.elementFromPoint(x, y); }

function scrollTarget(el, horizontal = false) {
  for (let n = el; n && n !== document.body; n = n.parentElement) {
    const o = getComputedStyle(n)[horizontal ? "overflowX" : "overflowY"];
    const more = horizontal ? n.scrollWidth > n.clientWidth : n.scrollHeight > n.clientHeight;
    if ((o === "auto" || o === "scroll") && more) return n;
  }
  return window;
}

// Scroll immediately: the page has CSS smooth scrolling, which would otherwise
// restart a smooth animation on every frame and make hand scrolling lag.
function scrollNow(target, dy, dx = 0) {
  try { target.scrollBy({ top: dy, left: dx, behavior: "instant" }); }
  catch { target.scrollBy(dx, dy); }
}

function pressLeft(now) {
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
}

// Let go of the left button. Like a real mouse, it clicks if the cursor is still on
// what was pressed. A fist or a lost hand lets go without clicking.
function releaseLeft(now, click = true) {
  if (!hc.leftDown) return;
  const pressEl = hc.pressEl;
  if (hc.dragging) dragEnd();
  Object.assign(hc, { leftDown: false, pressEl: null, dragging: false });
  if (now !== undefined) hc.releasedAt = now;
  if (!pressEl) return;
  pressEl.classList.remove("pressed");
  const under = elementAt(hc.x, hc.y);
  if (click && under && pressEl.isConnected && pressEl.contains(under) && !pressEl.disabled) {
    pressEl.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true, view: window, detail: 1, clientX: hc.x, clientY: hc.y }));
  }
}

function rightClick() {
  const el = elementAt(hc.x, hc.y);
  const ev = new MouseEvent("contextmenu", { bubbles: true, cancelable: true, view: window, button: 2, buttons: 2, clientX: hc.x, clientY: hc.y });
  if (el && el.dispatchEvent(ev)) toast("Right click");
}

// Fist: freeze the cursor so the hand can move back to a comfy spot.
function freeze() {
  releaseLeft(undefined, false);
  Object.assign(hc, { leftCount: 0, rightPinched: false, rightCount: 0, rightDown: false, rightConf: 0,
    scrollRef: null, scrollAxis: null, prevH: null, gliding: false });
  hc.fx.reset(); hc.fy.reset();
}

function releaseAll() {
  freeze();
  Object.assign(hc, { pose: null, poseCount: 0 });
}

function setHover(el) {
  const target = clickable(el) || null;
  if (target === hc.hoverEl) return;
  hc.hoverEl?.classList.remove("hover");
  target?.classList.add("hover");
  hc.hoverEl = target;
}

// All these fingers clearly straight (or clearly bent). Entering a pose needs this; staying in
// it only the usual test, so a relaxed or tilted hand, whose fingers are half-way, doesn't
// fall into scrolling or the fist.
function clearly(lm, fingers, straight) {
  const k = straight ? 1.2 : 0.95;
  return fingers.every(([t, p]) => (d(lm[t], lm[0]) > d(lm[p], lm[0]) * k) === straight);
}

// A fist or scroll pose must be seen CONFIRM frames in a row (one misdetected frame shouldn't act).
function confirmPose(pose, normal) {
  if (pose === hc.pose) hc.poseCount++;
  else { hc.pose = pose; hc.poseCount = 1; }
  return pose === normal || hc.poseCount >= CONFIRM;
}

function updateHand(lm, now) {
  hc.lastSeen = now;
  const dt = hc.lastT === null ? 1 / 30 : clamp(now - hc.lastT, 1e-3, 0.2);
  hc.lastT = now;
  const size = d(lm[0], lm[9]) || 1e-6;
  const ext = (tip, pip) => d(lm[tip], lm[0]) > d(lm[pip], lm[0]) * 1.1;
  const f = {
    lm, now, dt, size,
    pinchL: d(lm[4], lm[8]) / size, pinchR: d(lm[4], lm[12]) / size,
    idx: ext(8, 6), mid: ext(12, 10), ring: ext(16, 14), pinky: ext(20, 18),
    // Track the knuckles rather than a fingertip: they barely move when you pinch.
    ax: (lm[5].x + lm[9].x) / 2, ay: (lm[5].y + lm[9].y) / 2,
  };
  hc.state = hc.style === "trigger" ? updateTrigger(f) : updatePinch(f);
  return hc.state;
}

function updatePinch({ lm, now, dt, size, pinchL, pinchR, idx, mid, ring, pinky, ax, ay }) {
  // Fist: clutch. In a fist the thumb often rests near the curled index tip, so it only
  // counts as a pinch if the index tip reaches out past its knuckle. Mid-drag, only a
  // clearly opened pinch may turn into a fist.
  const held = hc.poseCount >= CONFIRM;
  let curled = !(idx || mid || ring || pinky);
  if (!(hc.pose === "fist" && held)) curled = curled && clearly(lm, FINGERS, false);
  const reaching = d(lm[8], lm[0]) > d(lm[5], lm[0]);
  const isFist = curled && (hc.leftDown ? pinchL > PINCH_OFF : !(pinchL <= PINCH_OFF && reaching));
  const pose = isFist ? "fist"
    : idx && mid && !ring && !pinky && !hc.leftDown && pinchL > PINCH_OFF
      && ((hc.pose === "scroll" && held) || (clearly(lm, FINGERS.slice(0, 2), true) && clearly(lm, FINGERS.slice(2), false)))
      ? "scroll" : "hand";
  if (!confirmPose(pose, "hand")) return hc.state; // not confirmed yet: change nothing
  if (pose === "fist") { freeze(); return "clutch"; }
  // Peace sign: scroll like a joystick (up/down, or sideways).
  if (pose === "scroll") {
    hc.rightPinched = false; hc.rightCount = 0; hc.leftCount = 0;
    scrollJoystick(ax, ay, dt, true);
    return "scroll";
  }
  hc.scrollRef = null;

  // Left pinch: press / drag / click (only if the thumb is nearer the index than the middle).
  // Pressing and letting go both need two frames in a row (a drag three), like the app: one
  // noisy frame, or a hand curling into a fist, must not click or drop a drag.
  const want = hc.leftDown ? pinchL > PINCH_OFF
    : !hc.rightPinched && pinchL < PINCH_ON && pinchL < pinchR && reaching;
  hc.leftCount = want ? hc.leftCount + 1 : 0;
  const dragging = hc.leftDown && now - hc.leftSince > CLICK_FREEZE;
  if (hc.leftCount >= CONFIRM + (dragging ? 1 : 0)) {
    hc.leftCount = 0;
    if (hc.leftDown) releaseLeft(now); else pressLeft(now);
  }

  // Right pinch: thumb clearly nearer the middle tip than the index, for 2 frames, so
  // closing a left pinch (the thumb passes the middle finger) doesn't right-click.
  if (!hc.leftDown) {
    if (!hc.rightPinched) {
      if (pinchR < PINCH_ON && pinchR < 0.8 * pinchL && d(lm[12], lm[0]) > d(lm[9], lm[0])) {
        if (++hc.rightCount >= CONFIRM) { hc.rightPinched = true; rightClick(); }
      } else hc.rightCount = 0;
    } else if (pinchR > PINCH_OFF) {
      hc.rightPinched = false; hc.rightCount = 0;
    }
  }

  // Hold still right after a press and right after a release (the fingers springing open
  // shouldn't nudge the cursor off what you clicked), during a right pinch, and while a
  // press or let-go is being confirmed.
  const frozen = hc.leftDown && now - hc.leftSince < CLICK_FREEZE;
  let hold = frozen || now - hc.releasedAt < CLICK_FREEZE || hc.rightPinched || hc.rightCount > 0 || hc.leftCount > 0;
  let px = ax, py = ay;
  if (hc.pointer === "finger") {
    px = lm[8].x; py = lm[8].y;
    // the index tip moves as the thumb comes in to click: stop before that
    if (!hc.leftDown && Math.min(pinchL, pinchR) < PRE_PINCH) hold = true;
  }
  move(px, py, now, dt, size, hold);

  if (hc.leftDown) return frozen ? "click" : "drag";
  if (hc.rightPinched) return "right click";
  return hc.gliding ? "glide" : "move";
}

// Finger gun: point to aim, thumb down onto the index = left button (held), middle finger
// up too = right button (held), index + pinky up = scroll, fist = freeze.
function updateTrigger({ lm, now, dt, size, idx, mid, ring, pinky, ax, ay }) {
  const thumb = Math.min(d(lm[4], lm[6]), d(lm[4], lm[5])) / size;
  const held = hc.poseCount >= CONFIRM;
  const pose = !(idx || mid || ring || pinky) && ((hc.pose === "fist" && held) || clearly(lm, FINGERS, false)) ? "fist"
    : idx && pinky && !mid && !ring && ((hc.pose === "scroll" && held)
      || (clearly(lm, [FINGERS[0], FINGERS[3]], true) && clearly(lm, [FINGERS[1], FINGERS[2]], false))) ? "scroll" : "aim";
  if (!confirmPose(pose, "aim")) return hc.state;
  if (pose === "fist") { freeze(); return "clutch"; }
  if (pose === "scroll") {
    releaseLeft(now, false);
    hc.leftCount = 0; hc.rightDown = false; hc.rightConf = 0;
    scrollJoystick(ax, ay, dt, false);
    return "scroll";
  }
  hc.scrollRef = null;

  // left button: thumb pressed against the side of the straight index finger, two frames in
  // a row (curling into a fist folds the thumb over the index too: that's no shot)
  const want = hc.leftDown ? thumb > TRIG_OFF : thumb < TRIG_ON && clearly(lm, FINGERS.slice(0, 1), true);
  hc.leftCount = want ? hc.leftCount + 1 : 0;
  if (hc.leftCount >= CONFIRM) {
    hc.leftCount = 0;
    if (hc.leftDown) releaseLeft(now); else pressLeft(now);
  }
  // right button: middle finger raised next to the index (2 frames to confirm). On a page,
  // pressing it opens the context menu, like a real right button.
  const wantRight = idx && mid && !ring && !pinky && (hc.rightDown || clearly(lm, [FINGERS[1]], true));
  hc.rightConf = wantRight !== hc.rightDown ? hc.rightConf + 1 : 0;
  if (hc.rightConf >= CONFIRM) {
    hc.rightDown = wantRight; hc.rightConf = 0;
    if (wantRight) rightClick();
  }

  const frozen = hc.leftDown && now - hc.leftSince < CLICK_FREEZE;
  const hold = frozen || now - hc.releasedAt < CLICK_FREEZE;
  const [px, py] = hc.pointer === "finger" ? [lm[8].x, lm[8].y] : [ax, ay];
  move(px, py, now, dt, size, hold);

  if (hc.leftDown) return "shoot";
  if (hc.rightDown) return "aim (right)";
  return hc.gliding ? "glide" : "aim";
}

// Joystick: where you make the scroll sign is neutral. Hold your hand a little above it
// to keep scrolling up, below to scroll down. Further = faster. With sideways (pinch style),
// holding it to the left/right scrolls sideways. A scroll sticks to the direction it started
// in until the hand is back at neutral, so drifting sideways while scrolling down does nothing.
function scrollJoystick(ax, ay, dt, sideways) {
  if (hc.scrollRef === null) { hc.scrollRef = ay; hc.scrollRefX = ax; hc.scrollAxis = null; }
  const off = hc.scrollRef - ay; // > 0: hand is higher than where it started
  const mag = Math.max(Math.abs(off) - SCROLL_DEADZONE, 0);
  const offx = sideways ? (ax - hc.scrollRefX) * hc.aspect : 0; // > 0: hand to the right
  const magx = Math.max(Math.abs(offx) - SCROLL_HDEADZONE, 0);
  if (hc.scrollAxis === null) { if (mag > 0 || magx > 0) hc.scrollAxis = magx > mag ? "h" : "v"; }
  else if (mag === 0 && magx === 0) hc.scrollAxis = null; // back at neutral: free to pick again
  const px = (m) => SCROLL_MAX_PX * Math.min(m / 0.15, 1) ** 1.5 * dt;
  const el = elementAt(hc.x, hc.y);
  if (hc.scrollAxis === "v") scrollNow(scrollTarget(el), -Math.sign(off) * px(mag));
  else if (hc.scrollAxis === "h") scrollNow(scrollTarget(el, true), 0, Math.sign(offx) * px(magx));
  hc.prevH = null; hc.gliding = false;
  hc.fx.reset(); hc.fy.reset();
}

// Move like a trackpad: the cursor follows how much the hand moves, with acceleration.
// Slow, small movements are precise; a quick flick crosses the page. Movement is measured in
// palm lengths, so it feels the same close to the camera or far away. Holding the hand at
// the left/right edge of the camera's view keeps the cursor gliding that way.
function move(px, py, now, dt, size, hold) {
  hc.palm = hc.palm === null ? size : 0.9 * hc.palm + 0.1 * size;
  const W = innerWidth, H = innerHeight;
  // A lone jump (the tracker misplacing the hand for one frame) is held back a frame: if the
  // hand really is there it's taken on the next frame, otherwise it never shows.
  if (hc.prevH === null || hc.rawH === null) Object.assign(hc, { rawH: [px, py], rawV: 0, spikeWait: false });
  else {
    const jump = Math.hypot((px - hc.rawH[0]) * hc.aspect, py - hc.rawH[1]);
    if (jump > SPIKE && hc.rawV < SPIKE / 2 && !hc.spikeWait) { hc.spikeWait = true; [px, py] = hc.rawH; }
    else Object.assign(hc, { rawH: [px, py], rawV: jump, spikeWait: false });
  }
  let hx = hc.fx.filter(px * W, now), hy = hc.fy.filter(py * H, now);
  hc.gliding = false;
  if (hc.prevH === null) {
    hc.prevH = hc.band = [hx, hy];
  } else {
    // Rubber band: the hand must pull this anchor further than the tracking noise before the
    // cursor moves, so a hand held still leaves the cursor still.
    const ex = hx - hc.band[0], ey = hy - hc.band[1], e = Math.hypot(ex, ey), r = DEADBAND * W;
    if (e > r) hc.band = [hx - ex * r / e, hy - ey * r / e];
    [hx, hy] = hc.band;
    const prev = hc.prevH;
    hc.prevH = [hx, hy];
    if (!hold) {
      const scale = clamp(REF_PALM / hc.palm, 0.6, 3);
      const dx = (hx - prev[0]) * scale, dy = (hy - prev[1]) * scale;
      const v = Math.hypot(dx / W, dy / H) / dt;
      const t = clamp((v - 0.15) / 1.2, 0, 1);
      // dragging: slow moves are finer (selecting text); flicks aren't
      const base = hc.leftDown && hc.style === "pinch" ? BASE_GAIN * DRAG_PRECISION : BASE_GAIN;
      const gain = hc.speed * (base + (MAX_GAIN - base) * t * t * (3 - 2 * t));
      // Edge glide, left/right only (a relaxed, low hand often sits near the bottom edge).
      const gx = px < EDGE ? -(EDGE - px) / EDGE : px > 1 - EDGE ? (px - (1 - EDGE)) / EDGE : 0;
      hc.gliding = gx !== 0;
      hc.x = clamp(hc.x + dx * gain + gx * GLIDE * hc.speed * W * dt, 0, W - 1);
      hc.y = clamp(hc.y + dy * gain, 0, H - 1);
    }
  }
  if (hc.dragging) dragMove(hc.x, hc.y);
  setHover(elementAt(hc.x, hc.y));
}

/* ------------------------------------------------------------ demo options + legend */
const LEGENDS = {
  pinch: [
    ["move", "Open hand", "move (flick to go far)"],
    ["click", "Thumb + index", "click / hold to drag"],
    ["right click", "Thumb + middle", "right click"],
    ["scroll", "Peace sign", "tilt and hold to scroll"],
    ["clutch", "Fist", "freeze cursor, move hand back"],
    ["glide", "Hand at side edge", "cursor keeps gliding"],
  ],
  trigger: [
    ["aim", "Point index (finger gun)", "aim / move"],
    ["shoot", "Thumb down on index", "left button, held (drag)"],
    ["aim (right)", "Middle finger up too", "right button, held"],
    ["scroll", "Index + pinky up", "tilt and hold to scroll"],
    ["clutch", "Fist", "freeze cursor, move hand back"],
    ["glide", "Hand at side edge", "keeps turning that way"],
  ],
};
const POINTER_HINT = {
  hand: "Move your whole hand, like a trackpad.",
  finger: "Rest your wrist and steer with your fingertip. Least arm movement.",
};
const legendEl = $("legend");
let legendItems = [];
const stateEl = $("state"), fpsEl = $("fps");
let lastState = null;

function showOptions() {
  for (const b of document.querySelectorAll(".seg button")) {
    const cur = { hand: hc.pointer, style: hc.style, side: wantLabel }[b.parentElement.dataset.opt];
    b.setAttribute("aria-pressed", String(b.dataset.v === cur));
  }
  $("pointerHint").textContent = POINTER_HINT[hc.pointer];
  legendEl.innerHTML = "";
  for (const [s, g, what] of LEGENDS[hc.style]) {
    const li = document.createElement("li");
    li.dataset.s = s;
    li.append(Object.assign(document.createElement("b"), { textContent: g }),
      Object.assign(document.createElement("span"), { textContent: what }));
    legendEl.appendChild(li);
  }
  legendItems = [...legendEl.children];
  for (const h of document.querySelectorAll("[data-pinch]")) h.textContent = h.dataset[hc.style];
  lastState = null; // repaint the legend highlight
  renderCursor(running ? hc.state : "off");
}

function setPointer(p) {
  hc.pointer = p === "finger" ? "finger" : "hand";
  store.set("gm-pointer", hc.pointer);
  releaseAll();
  showOptions();
}
function setStyle(s) {
  hc.style = s === "trigger" ? "trigger" : "pinch";
  store.set("gm-style", hc.style);
  releaseAll();
  hc.state = "no hand";
  showOptions();
}
function setSide(label) {
  // Video is not mirrored before detection, so MediaPipe reports your right hand as "Left".
  wantLabel = label === "Right" ? "Right" : "Left";
  store.set("gm-hand", wantLabel);
  releaseAll();
  showOptions();
}

function renderCursor(state) {
  cursorEl.style.transform = `translate(${hc.x}px, ${hc.y}px)`;
  cursorEl.className = state === "clutch" ? "clutch" : state === "scroll" ? "scroll"
    : hc.leftDown ? "down" : hc.rightDown ? "rdown" : state === "no hand" ? "idle" : "";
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
let wantLabel = store.get("gm-hand") === "Right" ? "Right" : "Left";

let CONNECTIONS = [];
// MediaPipe (about 160 KB of script, then 15 MB of wasm and an 8 MB model) only loads when
// the demo starts. Hovering or focusing Start camera fetches the script early.
let vision = null;
const loadVision = () => (vision ||= import("./vendor/vision_bundle.mjs").catch((e) => { vision = null; throw e; }));
for (const ev of ["pointerenter", "focus"]) startBtn.addEventListener(ev, () => loadVision().catch(() => {}), { once: true });

async function loadModel() {
  const { FilesetResolver, HandLandmarker } = await loadVision();
  CONNECTIONS = HandLandmarker.HAND_CONNECTIONS;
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
    releaseAll();
    Object.assign(hc, { state: "no hand", lastSeen: null, lastT: null });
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
  hc.state = "no hand"; hc.lastSeen = null;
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

  const now = nowMs / 1000;
  hc.aspect = video.videoWidth && video.videoHeight ? video.videoWidth / video.videoHeight : 1;
  let state;
  if (lm) state = updateHand(lm, now);
  else if (hc.lastSeen !== null && now - hc.lastSeen <= LOST_GRACE) state = hc.state; // brief dropout
  else { releaseAll(); state = hc.state = "no hand"; }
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
  if (hc.scrollRef !== null && lm) {
    // Scroll joystick: neutral band. Above it scrolls up, below scrolls down.
    ctx.fillStyle = "rgba(124,108,255,.25)";
    ctx.fillRect(0, Y(hc.scrollRef - SCROLL_DEADZONE), w, Y(hc.scrollRef + SCROLL_DEADZONE) - Y(hc.scrollRef - SCROLL_DEADZONE));
  }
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
for (const b of document.querySelectorAll(".seg button")) {
  b.addEventListener("click", () => {
    const v = b.dataset.v;
    ({ hand: setPointer, style: setStyle, side: setSide })[b.parentElement.dataset.opt](v);
  });
}
// Links elsewhere on the page that switch the demo's style, e.g. "Try the finger gun".
for (const a of document.querySelectorAll("[data-try-style]")) a.addEventListener("click", () => setStyle(a.dataset.tryStyle));
showOptions();
// A hidden tab gets no frames: let go of any held button instead of leaving it stuck.
document.addEventListener("visibilitychange", () => { if (document.hidden) releaseAll(); });

// Test hook: open the page with #debug to drive the gesture logic from the console.
if (location.hash === "#debug") {
  window.__gm = {
    updateHand, renderCursor, releaseAll, setStyle, setPointer, setSide, hc, drag,
    // One camera frame: update + draw, like the real loop. lm: 21 {x, y} in mirrored view coords.
    step(lm, t) { const s = updateHand(lm, t); renderCursor(s); return s; },
    legend: () => legendItems.map((li) => li.dataset.s),
    active: () => legendItems.find((li) => li.classList.contains("active"))?.dataset.s ?? null,
  };
}
