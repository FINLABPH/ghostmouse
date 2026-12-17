"""Realistic hand-landmark simulator for testing the Ghost Mouse gesture engine offline.

Produces 21 MediaPipe-style landmarks (normalized x in frame widths, y in frame heights,
z roughly in x units) from a small kinematic hand model:

  * poses: open, relaxed, pinch (thumb-index), pinch_middle, peace, fist, point,
    gun_up / gun_down (finger gun, thumb up / pressed on the index), gun2_up / gun2_down
    (index + middle), rock (index + pinky, thumb tucked) / rock_up (thumb up)
  * position (palm centre), scale (palm length as a fraction of frame height = distance
    from the camera), in-plane roll, out-of-plane pitch/yaw (foreshortening), left/right hand
  * temporally correlated per-landmark jitter (AR(1)), plus shared whole-hand jitter,
    stronger on fingertips (like the real model)
  * occasional one-frame glitches: a landmark outlier, a finger misread as curled/straight,
    the thumb tip snapping towards the index tip (occlusion), or the whole hand shifted
  * dropped frames (hand not detected), frame timing jitter and camera hiccups
  * smooth pose transitions over several frames, with per-finger timing offsets so the hand
    passes through realistic intermediate shapes

Also contains `load_engine()` (imports hand_mouse with pynput stubbed out, no display
needed) and `Rig`, which feeds a simulated hand to a GestureMouse frame by frame and
records every mouse event.
"""

import math
import os
import random
import sys
import types

# ------------------------------------------------------------------ hand geometry
# Hand-local frame in palm lengths (wrist -> middle knuckle = 1): wrist at the origin,
# +y towards the fingers, +x towards the pinky (right hand, mirrored camera view: the
# thumb is on the left), -z towards the camera (palm faces the camera).
MCP = {0: (-0.30, 0.95, 0.0), 1: (0.0, 1.0, 0.0), 2: (0.26, 0.93, 0.0), 3: (0.48, 0.82, 0.0)}
SEG = {0: (0.42, 0.25, 0.20), 1: (0.47, 0.29, 0.22), 2: (0.44, 0.28, 0.21), 3: (0.34, 0.20, 0.18)}
SPLAY = {0: -0.13, 1: 0.0, 2: 0.10, 3: 0.24}       # radians at full spread
CURL = (math.radians(88), math.radians(105), math.radians(62))  # MCP, PIP, DIP at flex 1
CMC = (-0.22, 0.25, -0.02)
BASE = {0: 5, 1: 9, 2: 13, 3: 17}                  # landmark index of each finger's MCP
TIPS = (4, 8, 12, 16, 20)

# Thumb specs: ("abs", point) | ("rel", landmark, gap) = touching that landmark, `gap`
# palm lengths away (landmarks sit inside the fingers, so touching pads are ~0.1 apart)
# | ("on", [landmarks], offset) = resting on the mean of those landmarks.
POSES = {
    "open":         dict(flex=(0.05, 0.05, 0.05, 0.05), splay=1.0, thumb=("abs", (-0.78, 0.72, -0.10))),
    "relaxed":      dict(flex=(0.15, 0.20, 0.28, 0.32), splay=0.6, thumb=("abs", (-0.62, 0.62, -0.20))),
    "pinch":        dict(flex=(0.34, 0.24, 0.30, 0.34), splay=0.5, thumb=("rel", 8, 0.12)),
    "pinch_middle": dict(flex=(0.12, 0.36, 0.32, 0.34), splay=0.5, thumb=("rel", 12, 0.12)),
    "peace":        dict(flex=(0.02, 0.02, 1.0, 1.0), splay=1.0, thumb=("on", [15, 19], (0.0, 0.0, -0.10))),
    "fist":         dict(flex=(1.0, 1.0, 1.0, 1.0), splay=0.3, thumb=("on", [6, 10], (0.0, -0.05, -0.12))),
    "point":        dict(flex=(0.02, 1.0, 1.0, 1.0), splay=0.5, thumb=("on", [11, 15], (0.0, 0.0, -0.10))),
    "gun_up":       dict(flex=(0.02, 1.0, 1.0, 1.0), splay=0.4, thumb=("abs", (-0.85, 1.18, -0.10))),
    "gun_down":     dict(flex=(0.02, 1.0, 1.0, 1.0), splay=0.4, thumb=("on", [5, 6], (-0.13, 0.02, -0.06))),
    "gun2_up":      dict(flex=(0.02, 0.02, 1.0, 1.0), splay=0.3, thumb=("abs", (-0.85, 1.18, -0.10))),
    "gun2_down":    dict(flex=(0.02, 0.02, 1.0, 1.0), splay=0.3, thumb=("on", [5, 6], (-0.13, 0.02, -0.06))),
    "rock":         dict(flex=(0.02, 1.0, 1.0, 0.02), splay=0.8, thumb=("on", [10, 14], (0.0, 0.0, -0.10))),
    "rock_up":      dict(flex=(0.02, 1.0, 1.0, 0.02), splay=0.8, thumb=("abs", (-0.85, 1.18, -0.10))),
}
POSES["index_middle"] = POSES["peace"]
POSES["index_pinky"] = POSES["rock"]


def _add(a, b): return (a[0] + b[0], a[1] + b[1], a[2] + b[2])
def _sub(a, b): return (a[0] - b[0], a[1] - b[1], a[2] - b[2])
def _mul(a, k): return (a[0] * k, a[1] * k, a[2] * k)
def _lerp(a, b, w): return a + (b - a) * w
def _lerp3(a, b, w): return tuple(_lerp(a[i], b[i], w) for i in range(3))
def _norm(a):
    n = math.sqrt(a[0] ** 2 + a[1] ** 2 + a[2] ** 2) or 1e-9
    return _mul(a, 1.0 / n)
def _smooth(w):
    w = min(max(w, 0.0), 1.0)
    return w * w * (3 - 2 * w)


def finger_points(flex, splay):
    """Landmarks 0 and 5..20 for the given finger flexes (0 straight .. 1 fist)."""
    pts = [None] * 21
    pts[0] = (0.0, 0.0, 0.0)
    for f in range(4):
        p = MCP[f]
        base = BASE[f]
        pts[base] = p
        s = SPLAY[f] * splay
        phi = 0.0
        for j in range(3):
            # PIP leads the curl a little, like a real finger
            phi += CURL[j] * min(1.0, flex[f] * (1.15 if j == 1 else 1.0))
            d = (math.sin(s) * math.cos(phi), math.cos(s) * math.cos(phi), -math.sin(phi))
            p = _add(p, _mul(d, SEG[f][j]))
            pts[base + 1 + j] = p
    return pts


def thumb_target(spec, pts):
    kind = spec[0]
    if kind == "abs":
        return spec[1]
    if kind == "rel":
        lm, gap = spec[1], spec[2]
        return _add(pts[lm], _mul(_norm(_sub(CMC, pts[lm])), gap))
    lms, off = spec[1], spec[2]
    m = tuple(sum(pts[i][k] for i in lms) / len(lms) for k in range(3))
    return _add(m, off)


def thumb_chain(pts, tip):
    """Fill thumb landmarks 1..4 for a given tip, bulging outwards (towards -x)."""
    v = _sub(tip, CMC)
    pts[1] = CMC
    pts[2] = _add(_add(CMC, _mul(v, 0.40)), (-0.10, 0.0, -0.03))
    pts[3] = _add(_add(CMC, _mul(v, 0.72)), (-0.05, 0.0, -0.02))
    pts[4] = tip
    return pts


def _rot(p, roll, pitch, yaw):
    x, y, z = p
    # pitch: about x (top of the hand tilts away from / towards the camera)
    c, s = math.cos(pitch), math.sin(pitch)
    y, z = y * c - z * s, y * s + z * c
    # yaw: about y (hand turns sideways)
    c, s = math.cos(yaw), math.sin(yaw)
    x, z = x * c + z * s, -x * s + z * c
    # roll: in the image plane
    c, s = math.cos(roll), math.sin(roll)
    x, y = x * c - y * s, x * s + y * c
    return (x, y, z)


class LM:
    __slots__ = ("x", "y", "z")

    def __init__(self, x, y, z):
        self.x, self.y, self.z = x, y, z

    def __repr__(self):
        return f"LM({self.x:.3f},{self.y:.3f})"


class SimHand:
    """One simulated hand. Call step() once per camera frame; it returns
    (timestamp, landmarks or None when the hand isn't detected this frame)."""

    CONTINUOUS = ("x", "y", "scale", "roll", "pitch", "yaw", "gap")

    def __init__(self, seed=0, pose="relaxed", x=0.5, y=0.55, scale=0.15, roll=0.0, pitch=0.0,
                 yaw=0.0, noise=0.004, rho=0.75, glitch=0.0, drop=0.0, aspect=4 / 3, fps=30.0,
                 frame_jitter=0.003, hiccup=0.0, gap=0.12, hand="Right", finger_lag=2):
        self.rng = random.Random(seed)
        self.p = dict(x=x, y=y, scale=scale, roll=roll, pitch=pitch, yaw=yaw, gap=gap)
        self.anims = {}
        self.noise, self.rho = noise, rho
        self.glitch, self.drop, self.hiccup = glitch, drop, hiccup
        self.aspect, self.fps, self.frame_jitter = aspect, fps, frame_jitter
        self.mirror = -1.0 if hand == "Left" else 1.0
        self.finger_lag = finger_lag
        self.visible = True
        self.frame = 0
        self.t = 0.0
        self.n = [[0.0, 0.0, 0.0] for _ in range(21)]
        self.common = [0.0, 0.0]
        self.target = pose
        self.from_flex = list(POSES[pose]["flex"])
        self.from_splay = POSES[pose]["splay"]
        self.from_thumb = None
        self.trans = None  # (start_frame, duration, delays)
        self.glitches = self.drops = 0
        self.last_glitch = None

    # ---- controls
    def pose(self, name, frames=6):
        """Start changing to another pose over `frames` frames (fingers slightly out of step)."""
        flex, splay, thumb = self._shape()
        self.from_flex, self.from_splay, self.from_thumb = list(flex), splay, thumb[4]
        self.target = name
        lag = self.finger_lag
        delays = [self.rng.uniform(0, lag) for _ in range(5)]
        self.trans = (self.frame, max(frames, 1), delays)

    def set(self, frames=0, ease=True, **kw):
        """Change x, y, scale, roll, pitch, yaw or gap, instantly or over `frames`, with a
        human-like bell-shaped speed profile (ease=True) or at constant speed."""
        for k, v in kw.items():
            assert k in self.CONTINUOUS, k
            if frames <= 0:
                self.p[k] = v
                self.anims.pop(k, None)
            else:
                self.anims[k] = (self.p[k], v, self.frame, frames, ease)

    move = set

    def settled(self):
        return not self.anims and (self.trans is None or
                                   self.frame >= self.trans[0] + self.trans[1] + self.finger_lag + 1)

    # ---- model
    def _shape(self):
        """Current noise-free (flex, splay, landmarks-in-palm-units)."""
        tgt = POSES[self.target]
        if self.trans is None:
            ws = [1.0] * 5
        else:
            k0, dur, delays = self.trans
            ws = [_smooth((self.frame - k0 - d) / dur) for d in delays]
        flex = [_lerp(self.from_flex[i], tgt["flex"][i], ws[i]) for i in range(4)]
        splay = _lerp(self.from_splay, tgt["splay"], sum(ws[:4]) / 4)
        pts = finger_points(flex, splay)
        spec = tgt["thumb"]
        if spec[0] == "rel":
            spec = (spec[0], spec[1], self.p["gap"])
        tip = thumb_target(spec, pts)
        if self.from_thumb is not None and ws[4] < 1.0:
            tip = _lerp3(self.from_thumb, tip, ws[4])
        return flex, splay, thumb_chain(pts, tip)

    def _project(self, pts):
        p = self.p
        c = _rot((0.0, 0.5, 0.0), p["roll"], p["pitch"], p["yaw"])
        out = []
        for q in pts:
            q = (q[0] * self.mirror, q[1], q[2])
            r = _rot(q, p["roll"], p["pitch"], p["yaw"])
            out.append([p["x"] + p["scale"] * (r[0] - c[0]) / self.aspect,
                        p["y"] - p["scale"] * (r[1] - c[1]),
                        p["scale"] * r[2]])
        return out

    def _tick_anims(self):
        for k, (a, b, k0, n, ease) in list(self.anims.items()):
            w = min((self.frame - k0) / n, 1.0)
            self.p[k] = _lerp(a, b, _smooth(w) if ease else w)
            if w >= 1.0:
                del self.anims[k]

    def clean(self):
        """Noise-free landmarks for the current state (no time advance)."""
        return [LM(*q) for q in self._project(self._shape()[2])]

    def step(self):
        """Advance one camera frame. Returns (t, landmarks or None)."""
        rng = self.rng
        self.frame += 1
        period = 1.0 / self.fps
        if self.hiccup and rng.random() < self.hiccup:
            period *= 2  # camera delivered late
        self.t += period + rng.uniform(-self.frame_jitter, self.frame_jitter)
        self._tick_anims()
        # noise keeps evolving even when the frame is dropped
        a, b = self.rho, math.sqrt(1 - self.rho ** 2)
        for i in range(21):
            k = 1.6 if i in TIPS else 1.2 if i in (3, 7, 11, 15, 19) else 1.0
            for ax in range(3):
                self.n[i][ax] = a * self.n[i][ax] + b * rng.gauss(0, self.noise * k * (2 if ax == 2 else 1))
        for ax in range(2):
            self.common[ax] = a * self.common[ax] + b * rng.gauss(0, self.noise * 0.7)
        if not self.visible:
            return self.t, None
        if self.drop and rng.random() < self.drop:
            self.drops += 1
            return self.t, None
        flex, splay, pts = self._shape()
        g = None
        if self.glitch and rng.random() < self.glitch:
            g = rng.choice(("point", "finger", "thumb", "shift"))
            self.glitches += 1
            if g == "finger":  # one finger misread as curled / straight
                f = rng.randrange(4)
                flex = list(flex)
                flex[f] = 1.0 - flex[f] if abs(flex[f] - 0.5) > 0.2 else rng.random()
                pts2 = finger_points(flex, splay)
                for i in range(BASE[f], BASE[f] + 4):
                    pts[i] = pts2[i]
            elif g == "thumb":  # thumb tip pulled towards the index tip (occlusion)
                w = rng.uniform(0.4, 0.7)
                pts[4] = _lerp3(pts[4], pts[8], w)
        self.last_glitch = g
        out = self._project(pts)
        if g == "point":
            i = rng.randrange(21)
            ang, r = rng.uniform(0, 2 * math.pi), rng.uniform(0.02, 0.05)
            out[i][0] += r * math.cos(ang) / self.aspect
            out[i][1] += r * math.sin(ang)
        elif g == "shift":
            ang, r = rng.uniform(0, 2 * math.pi), rng.uniform(0.015, 0.04)
            for q in out:
                q[0] += r * math.cos(ang) / self.aspect
                q[1] += r * math.sin(ang)
        lms = []
        for i, q in enumerate(out):
            lms.append(LM(q[0] + (self.n[i][0] + self.common[0]) / self.aspect,
                          q[1] + self.n[i][1] + self.common[1],
                          q[2] + self.n[i][2]))
        return self.t, lms


# ------------------------------------------------------------------ engine harness
# hand_mouse.py to test; GHOSTMOUSE_SRC can point at another copy (e.g. to compare versions)
REPO = os.environ.get("GHOSTMOUSE_SRC") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class StubMouse:
    """Stands in for pynput.mouse.Controller and records everything."""

    def __init__(self):
        self._p = (960, 540)
        self.events = []

    @property
    def position(self):
        return self._p

    @position.setter
    def position(self, v):
        self._p = (int(v[0]), int(v[1]))

    def press(self, b): self.events.append(("press", b))
    def release(self, b): self.events.append(("release", b))
    def click(self, b): self.events.append(("click", b))
    def scroll(self, dx, dy): self.events.append(("scroll", dy))


_engine = None


def load_engine():
    """Import hand_mouse with pynput replaced by StubMouse (no display needed)."""
    global _engine
    if _engine is not None:
        return _engine
    m = types.ModuleType("pynput.mouse")
    m.Controller = StubMouse
    m.Button = types.SimpleNamespace(left="L", right="R")
    sys.modules["pynput"] = types.ModuleType("pynput")
    sys.modules["pynput.mouse"] = m
    if REPO not in sys.path:
        sys.path.insert(0, REPO)
    import hand_mouse as hm
    hm.RAW_MOUSE = True
    _engine = hm
    return hm


class Rig:
    """Drives a GestureMouse with a SimHand, recording events per frame.

    rig.events: list of (frame, kind, button/amount)
    rig.cursor: list of cursor positions after every frame (raw counts summed in game mode)
    """

    def __init__(self, hand, aspect=None, **gm_kw):
        hm = load_engine()
        self.hm = hm
        self.raw = [0, 0]
        hm.send_relative = self._raw
        self.gm = hm.GestureMouse(1920, 1080, **gm_kw)
        self.hand = hand
        self.aspect = aspect or hand.aspect
        self.events, self.cursor, self.states = [], [], []
        self.down = {"L": False, "R": False}
        self.n = 0

    def _raw(self, dx, dy):
        self.raw[0] += dx
        self.raw[1] += dy

    def pos(self):
        if self.gm.game:
            return (self.raw[0], self.raw[1])
        return self.gm.mouse.position

    def run(self, frames):
        for _ in range(frames):
            t, lm = self.hand.step()
            self.gm.aspect = self.aspect
            k = len(self.gm.mouse.events)
            if lm is None:
                self.gm.lost(t)
            else:
                self.gm.update(lm, t)
            for e in self.gm.mouse.events[k:]:
                self.events.append((self.n, e[0], e[1]))
                if e[0] == "press":
                    self.down[e[1]] = True
                elif e[0] == "release":
                    self.down[e[1]] = False
            self.cursor.append(self.pos())
            self.states.append(self.gm.state)
            self.n += 1
        return self

    def until_settled(self, extra=0):
        n = 0
        while not self.hand.settled() and n < 200:
            self.run(1)
            n += 1
        return self.run(extra)

    def mark(self):
        return self.n

    def evs(self, since=0, kind=None, button=None):
        return [e for e in self.events if e[0] >= since and (kind is None or e[1] == kind)
                and (button is None or e[2] == button)]

    def clicks(self, since=0, button="L"):
        """Button activations: presses + clicks."""
        return len(self.evs(since, "press", button)) + len(self.evs(since, "click", button))

    def scrolled(self, since=0):
        return sum(abs(e[2]) for e in self.evs(since, "scroll"))

    def jitter(self, since):
        """(max distance from the mean position, path length) of the cursor since frame `since`."""
        pts = self.cursor[since:]
        mx = sum(p[0] for p in pts) / len(pts)
        my = sum(p[1] for p in pts) / len(pts)
        spread = max(math.hypot(p[0] - mx, p[1] - my) for p in pts)
        path = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:]))
        return spread, path


# ------------------------------------------------------------------ tiny test helpers
class Checker:
    def __init__(self):
        self.results = []

    def __call__(self, name, ok):
        self.results.append(bool(ok))
        print(("PASS " if ok else "FAIL ") + name, flush=True)
        return ok

    def done(self):
        ok = all(self.results)
        print("ALL OK" if ok else f"SOME FAILED ({self.results.count(False)} of {len(self.results)})")
        sys.exit(0 if ok else 1)
