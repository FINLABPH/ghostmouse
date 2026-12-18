"""Robustness: threads touching the mouse state at once, the tracker surviving errors and a
lost camera, settings that can't crash or be lost, the hotkey after Ctrl+Alt+Del.
Plain script with a stubbed pynput: python3 -I tests/test_robust.py"""
import json
import math
import os
import sys
import tempfile
import threading
import time
import types

HOME = tempfile.mkdtemp(prefix="ghostmouse-robust-")
os.environ["HOME"] = HOME
calls = []


class C:
    def __init__(s): s._p = (960, 540)
    @property
    def position(s): return s._p
    @position.setter
    def position(s, v): s._p = tuple(v)
    def press(s, b): calls.append(("press", b))
    def release(s, b): calls.append(("release", b))
    def click(s, b): calls.append(("click", b))
    def scroll(s, dx, dy): calls.append(("scroll", dx, dy))


m = types.ModuleType("pynput.mouse"); m.Controller = C; m.Button = types.SimpleNamespace(left="L", right="R")
sys.modules["pynput"] = types.ModuleType("pynput"); sys.modules["pynput.mouse"] = m
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # repo root
import numpy as np  # noqa: E402
import hand_mouse as hm  # noqa: E402

P = types.SimpleNamespace
R = []


def check(n, ok):
    R.append(ok)
    print(("PASS " if ok else "FAIL ") + n, flush=True)


def hand(cx=0.5, cy=0.5, s=0.1, pinch=False):
    lm = [P(x=cx, y=cy + 2 * s) for _ in range(21)]
    for (mcp, pip, tp, dx) in [(5, 6, 8, -0.6), (9, 10, 12, 0), (13, 14, 16, 0.5), (17, 18, 20, 1.0)]:
        lm[mcp] = P(x=cx + dx * s, y=cy); lm[pip] = P(x=cx + dx * s, y=cy - 0.5 * s)
        lm[tp] = P(x=cx + dx * s, y=cy - 1.2 * s)
    lm[4] = P(x=lm[8].x, y=lm[8].y + 0.01) if pinch else P(x=cx - 1.5 * s, y=cy + s)
    return lm


def wait_for(cond, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.01)
    return cond()


# ---- the window changing settings while the tracker is inside gm.update
for name, act in (("release_all", lambda g: g.release_all()), ("set_game", lambda g: g.set_game(False))):
    g = hm.GestureMouse(1920, 1080)
    t = [0.0]
    for i in range(5):
        t[0] += 1 / 30
        g.update(hand(0.5 + i * 0.01), t[0])
    hit = []
    real_math = hm.math

    def hypot(*a, g=g, act=act):
        # The window thread acts right in the middle of the tracker's cursor step (here: after
        # it checked prev_h, before it uses it), as a thread switch can at any moment.
        if sys._getframe(1).f_code.co_name == "_move_relative":
            hit.append(1)
            if len(hit) == 2:
                th = threading.Thread(target=act, args=(g,))
                th.start()
                th.join(0.2)
        return math.hypot(*a)
    hm.math = types.SimpleNamespace(**{k: getattr(math, k) for k in dir(math) if not k.startswith("_")})
    hm.math.hypot = hypot
    try:
        t[0] += 1 / 30
        g.update(hand(0.6), t[0])
        ok = len(hit) >= 2
    except Exception as e:  # noqa: BLE001
        print("   ", type(e).__name__, e)
        ok = False
    hm.math = real_math
    check(f"window calling {name} mid-update can't crash the tracker", ok)


# ---- run_tracker with a fake camera and model
class Cam:
    def __init__(self, dead_after=None):
        self.n, self.dead_after, self.released = 0, dead_after, False
        self.img = np.zeros((48, 64, 3), np.uint8)
    def isOpened(self): return True
    def grab(self): time.sleep(0.01); return True

    def read(self):
        time.sleep(0.01)
        self.n += 1
        if self.dead_after is not None and self.n > self.dead_after:
            return False, None
        return True, self.img

    def release(self): self.released = True


class Model:
    def __init__(self): self.frames = 0
    def find(self, img, ts, want): self.frames += 1; return hand(pinch=scene["pinch"])


scene = {"pinch": False}


def start(cam, gm, state=None):
    state = state or hm.AppState(show_preview=False)
    model = Model()
    th = threading.Thread(target=hm.run_tracker, args=(P(camera=0), state, gm, cam, model, True), daemon=True)
    th.start()
    return state, model, th


# an exception inside gm.update: buttons let go, tracking goes on, the app doesn't quit
gm = hm.GestureMouse(1920, 1080)
real_update = gm.update
boom = {"n": 0}


def bad_update(lm, now):
    real_update(lm, now)
    if gm.left_down and not boom["n"]:
        boom["n"] += 1
        raise RuntimeError("simulated glitch")
gm.update = bad_update
calls.clear()
scene["pinch"] = True
state, model, th = start(Cam(), gm)
wait_for(lambda: boom["n"] > 0)
time.sleep(0.2)
check("an error mid-update doesn't stop the tracker", th.is_alive() and not state.quit)
check("...and the held button was let go", ("release", "L") in calls)
scene["pinch"] = False
state.quit = True
th.join(3)

# an error on every frame: stops with a message for the user instead of silently
gm = hm.GestureMouse(1920, 1080)
gm.update = lambda lm, now: 1 / 0
state, model, th = start(Cam(), gm)
th.join(5)
check("errors on every frame: the tracker stops", not th.is_alive() and state.quit)
check("...and leaves a message for the window to show", bool(getattr(state, "error", None)))

# camera stops sending (unplugged, laptop asleep): reconnect instead of quitting the app
opened = []


def reopen(idx, tries):
    if len(opened) < 2:  # still unplugged for the first two attempts
        opened.append(None)
        return None
    c = Cam()
    opened.append(c)
    return c
hm.open_camera = reopen
hm.CAMERA_RETRY = 0.2
gm = hm.GestureMouse(1920, 1080)
first = Cam(dead_after=20)
state, model, th = start(first, gm)
lost = wait_for(lambda: gm.state == "no camera", 6)
check("camera stops sending: status says so", lost)
check("...the app keeps running", th.is_alive() and not state.quit)
check("...the dead camera is let go", first.released)
back = wait_for(lambda: any(opened) and model.frames > 30 and gm.state != "no camera", 6)
check("...and it reconnects when the camera is back", back)
state.quit = True
th.join(3)

# no camera at start (e.g. at login, before the webcam is ready): keeps trying
opened.clear()
gm = hm.GestureMouse(1920, 1080)
state, model, th = start(None, gm)
check("no camera at start: reconnects once it appears", wait_for(lambda: model.frames > 5, 6))
state.quit = True
th.join(3)

# monitors plugged in while running: the cursor can reach them
bounds = [(0, 0, 1920, 1080)]
hm.desktop_bounds = lambda w, h: bounds[0]
hm.BOUNDS_EVERY = 0.1
gm = hm.GestureMouse(1920, 1080, bounds=(0, 0, 1920, 1080))
state, model, th = start(Cam(), gm)
time.sleep(0.2)
bounds[0] = (-1280, 0, 3200, 1080)
check("a monitor added while running becomes reachable",
      wait_for(lambda: (gm.bx, gm.by, gm.bw, gm.bh) == (-1280, 0, 3200, 1080)))
state.quit = True
th.join(3)


# ---- FrameGrabber
class StuckCam:
    def __init__(self):
        self.reading = False
        self.released_while_reading = None
        self.n = 0

    def read(self):
        self.n += 1
        if self.n == 3:
            self.reading = True
            time.sleep(1.8)  # a driver that hangs when the camera is pulled out
            self.reading = False
        time.sleep(0.01)
        return True, np.zeros((4, 4, 3), np.uint8)

    def release(self):
        self.released_while_reading = self.reading


sc = StuckCam()
fg = hm.FrameGrabber(sc)
wait_for(lambda: sc.reading)
t0 = time.monotonic()
fg.release()
check("releasing a hung camera doesn't wait forever", time.monotonic() - t0 < 1.5)
wait_for(lambda: sc.released_while_reading is not None, 3)
check("...and the camera is never closed while a read is still running", sc.released_while_reading is False)


class RaisingCam:
    def __init__(self): self.n = 0

    def read(self):
        self.n += 1
        time.sleep(0.01)
        if self.n == 2:
            raise RuntimeError("cv2.error: camera hiccup")
        return True, np.zeros((4, 4, 3), np.uint8)
    def release(self): pass


fg = hm.FrameGrabber(RaisingCam())
time.sleep(0.2)
ok, frame, seq = fg.read(0)
s1 = seq
time.sleep(0.1)
ok2, _, s2 = fg.read(s1)
check("a camera read error doesn't kill the camera thread", ok2 and s2 > s1)
fg.release()


# ---- settings
check("speed NaN in the settings file: default", hm.setting_number(float("nan"), hm.SPEEDS, lo=0.4, hi=2.5) == 1.0)
check("speed 0 / negative: clamped", hm.setting_number(-3, hm.SPEEDS, lo=0.4, hi=2.5) == 0.4)
check("huge speed: clamped", hm.setting_number(1e9, hm.SPEEDS, lo=0.4, hi=2.5) == 2.5)
check("preset names still work", hm.setting_number("Fast", hm.SPEEDS, lo=0.4, hi=2.5) == 1.6)

hm.save_settings(calibration={"PINCH_ON": 0.3, "PINCH_OFF": 0.42}, setup_done=True)
real_dump = json.dump


def dying_dump(obj, f, **k):  # power cut / crash halfway through writing
    f.write('{"calibration": {"PINCH')
    raise OSError("disk full")
json.dump = dying_dump
hm.save_settings(speed=1.2)
json.dump = real_dump
cfg = hm.load_settings()
check("a failed save keeps the old settings (calibration not lost)",
      cfg.get("setup_done") is True and cfg.get("calibration", {}).get("PINCH_ON") == 0.3)
hm.save_settings(speed=1.3)
check("saving still works afterwards", hm.load_settings().get("speed") == 1.3
      and not [f for f in os.listdir(HOME) if f.endswith(".tmp")])


# ---- global hotkey: Ctrl and Alt whose key-up never arrived (Ctrl+Alt+Del, lock screen)
class Key:
    ctrl, ctrl_l, ctrl_r, alt, alt_l, alt_r, alt_gr = "ctrl", "ctrl_l", "ctrl_r", "alt", "alt_l", "alt_r", "alt_gr"


class Listener:
    last = None
    def __init__(self, on_press, on_release): self.p, self.r = on_press, on_release; Listener.last = self
    def start(self): pass


kb = types.ModuleType("pynput.keyboard"); kb.Key = Key; kb.Listener = Listener
sys.modules["pynput.keyboard"] = kb
sys.modules["pynput"].keyboard = kb
for real, want in ((False, 0), (True, 1)):
    st = hm.AppState(show_preview=False)
    toggles = []
    st.toggle_pause = lambda: toggles.append(1)
    hm.start_hotkey(st, mods_down=lambda: real)
    L = Listener.last
    L.p(Key.ctrl_l); L.p(Key.alt_l)          # Ctrl+Alt+Del: their releases are never seen
    L.p(P(char="h")); L.r(P(char="h"))       # later: just typing an "h"
    check("stale Ctrl+Alt: typing h doesn't pause" if not real else "real Ctrl+Alt+H still pauses",
          len(toggles) == want)


# ---- the window's poll loop survives an error in one message
class FakeRoot:
    def __init__(self): self.after_calls = []
    def after(self, ms, fn): self.after_calls.append(fn)


fake = P(root=FakeRoot(), state=P(quit=False))
fake._poll = lambda: 1 / 0
fake.poll = lambda: None
try:
    hm.ControlPanel.poll(fake)
except Exception:  # noqa: BLE001
    pass
check("an error while handling one message doesn't freeze the window", len(fake.root.after_calls) == 1)

print("all ok" if all(R) else f"{R.count(False)} FAILED")
sys.exit(0 if all(R) else 1)
