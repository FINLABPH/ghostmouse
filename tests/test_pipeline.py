"""Camera/tracking pipeline: the 1-hand/2-hand model switch, idle slow-down, preview rate,
game-mode smoothing. Plain script with a stubbed pynput: python3 -I tests/test_pipeline.py"""
import os
import sys
import threading
import time
import types

m = types.ModuleType("pynput.mouse")
m.Controller = type("C", (), {"position": (0, 0), "press": lambda s, b: None, "release": lambda s, b: None,
                              "click": lambda s, b, n=1: None, "scroll": lambda s, x, y: None})
m.Button = types.SimpleNamespace(left="L", right="R")
sys.modules["pynput"] = types.ModuleType("pynput")
sys.modules["pynput.mouse"] = m
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # repo root
import numpy as np  # noqa: E402
import hand_mouse as hm  # noqa: E402

P = types.SimpleNamespace
fails = 0


def check(name, ok):
    global fails
    print(("ok   " if ok else "FAIL ") + name)
    fails += not ok


def hand(x=0.5, y=0.5, s=0.1):
    lm = [P(x=x, y=y + 2 * s) for _ in range(21)]
    for mcp, pip, tip, dx in ((5, 6, 8, -0.6), (9, 10, 12, 0), (13, 14, 16, 0.5), (17, 18, 20, 1.0)):
        lm[mcp], lm[pip], lm[tip] = P(x=x + dx * s, y=y), P(x=x + dx * s, y=y - .5 * s), P(x=x + dx * s, y=y - 1.2 * s)
    lm[4] = P(x=x - 1.5 * s, y=y + s)
    return lm


# ---- HandTracker: which model runs on each frame
scene = {"hands": ["Right"]}  # hands in view
calls = []


class FakeModel:
    def __init__(self, n):
        self.n, self.last_ts, self.following = n, -1, None

    def detect_for_video(self, img, ts):
        assert ts > self.last_ts, "timestamps must increase"
        self.last_ts = ts
        calls.append(self.n)
        hands = list(scene["hands"])
        if self.n == 1:  # a 1-hand model keeps following what it found
            if self.following not in hands:
                self.following = hands[0] if hands else None
            hands = [self.following] if self.following else []
        return P(handedness=[[P(category_name=h)] for h in hands],
                 hand_landmarks=[hand(0.3 if h == "Left" else 0.6) for h in hands])

    def close(self):
        calls.append(("close", self.n))


tr = hm.HandTracker(FakeModel)
ts = 0


def run(frames, want="Right"):
    global ts
    calls.clear()
    got = []
    for _ in range(frames):
        ts += 33
        lm = tr.find(None, ts, want)
        got.append(lm[0].x if lm else None)  # wrist x tells the hands apart (0.6 right, 0.3 left)
    return list(calls), got


c, got = run(4)
check("starts with the 2-hand model", c == [2, 2, 2, 2] and got == [0.6] * 4)
c, got = run(6)
check("switches to the 1-hand model once only the wanted hand is in view", c[-4:] == [1, 1, 1, 1])
check("...and still finds the wanted hand", got == [0.6] * 6)
scene["hands"] = ["Right", "Left"]
c, got = run(3)
check("other hand comes in: the 1-hand model keeps following the wanted one", c == [1, 1, 1] and got == [0.6] * 3)
tr.solo.following = "Left"  # e.g. the hands crossed and it jumped to the other hand
c, got = run(3)
check("1-hand model on the wrong hand: the 2-hand model takes over on that frame",
      c == [1, 2, 2, 2] and got == [0.6] * 3)
c, got = run(10)
check("both hands in view: stays on the 2-hand model", set(c) == {2} and got == [0.6] * 10)
scene["hands"] = ["Left"]
c, got = run(10)
check("only the other hand in view: never reported, 2-hand model", set(c) == {2} and got == [None] * 10)
scene["hands"] = []
c, got = run(3, "Left")
check("no hand: nothing found", got == [None] * 3)
tr.close()
check("close() closes both models", ("close", 1) in calls and ("close", 2) in calls)


def broken(n):
    if n == 1:
        raise RuntimeError("no")
    return FakeModel(n)


scene["hands"] = ["Right"]
tr2 = hm.HandTracker(broken)
calls.clear()
for i in range(10):
    tr2.find(None, 10000 + i, "Right")
check("without a 1-hand model the 2-hand one does everything", calls == [2] * 10)


# ---- game mode keeps its lighter smoothing (it used to be overwritten by the default)
gm = hm.GestureMouse(1920, 1080, game=True)
if gm.game:
    check("game mode uses the low-lag filter", (gm.fx.min_cutoff, gm.fx.beta) == (2.5, 0.05))
gm.set_game(False)
check("normal mode uses the default filter", (gm.fx.min_cutoff, gm.fx.beta) == (1.2, 0.02))


# ---- run_tracker: idle slow-down and preview rate, with a fake 100 fps camera
class Cam:
    def __init__(self):
        self.reads = self.grabs = 0
        self.img = np.zeros((48, 64, 3), np.uint8)

    def isOpened(self):
        return True

    def grab(self):
        time.sleep(0.01)
        self.grabs += 1
        return True

    def read(self):
        time.sleep(0.01)
        self.reads += 1
        return True, self.img

    def release(self):
        pass


class Model:
    def __init__(self):
        self.frames = 0

    def find(self, img, ts, want):
        self.frames += 1
        return hand() if scene["hands"] else None


hm.IDLE_AFTER = 0.3
scene["hands"] = []
cam, model = Cam(), Model()
state = hm.AppState(show_preview=False)
gm = hm.GestureMouse(1920, 1080)
th = threading.Thread(target=hm.run_tracker, args=(P(camera=0), state, gm, cam, model, True), daemon=True)
th.start()
time.sleep(0.25)
busy = model.frames
time.sleep(0.25)
n0 = model.frames
time.sleep(1.0)
idle = model.frames - n0
check(f"no hand: full speed at first ({busy} frames in 0.25 s)", busy >= 12)
check(f"no hand for a while: about {1 / hm.IDLE_INTERVAL:.0f} frames a second ({idle} in 1 s)", 5 <= idle <= 14)
check("idle: frames are taken off the camera but not decoded", cam.grabs > cam.reads / 2)
scene["hands"] = ["Right"]
time.sleep(0.15)
n0 = model.frames
time.sleep(0.5)
check(f"hand back: full speed again ({model.frames - n0} frames in 0.5 s)", model.frames - n0 >= 30)
check("lag readout is set", 0 < state.lag_ms < 100)
state.publish = True
pics, last = 0, None
t_end = time.monotonic() + 1.0
while time.monotonic() < t_end:
    if state.frame is not None and state.frame is not last:
        pics, last = pics + 1, state.frame
    time.sleep(0.005)
check(f"preview pictures at most ~{1 / hm.PREVIEW_INTERVAL:.0f} a second ({pics})", 8 <= pics <= 17)
check(f"preview picture is {hm.PREVIEW_W} wide RGB",
      last is not None and last.shape[1] == hm.PREVIEW_W and last.shape[2] == 3)
scene["hands"] = []
time.sleep(0.8)
n0 = model.frames
time.sleep(0.5)
check(f"no idling while the app window shows the camera ({model.frames - n0} frames in 0.5 s)",
      model.frames - n0 >= 30)
state.quit = True
th.join(timeout=3)
check("tracker stops", not th.is_alive())

print("all ok" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
