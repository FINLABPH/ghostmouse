"""Bugs at the seams between features (gesture styles, calibration, threads, status display).
Run: python3 tests/test_seams.py   (no camera or display needed)"""
import os
import sys
import threading
import time
import types

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sim import Checker, load_engine  # noqa: E402

hm = load_engine()
check = Checker()
P = types.SimpleNamespace


def hand(cx=0.5, cy=0.5, s=0.1, fingers=(1, 0, 0, 0), thumb="up", loose=False):
    """Hand-made landmarks. fingers: 1 = straight, 0 = curled; loose=True puts curled
    fingertips half-way (not straight, not clearly bent: a relaxed fist)."""
    lm = [P(x=cx, y=cy + 2 * s) for _ in range(21)]
    for j, (mcp, pip, tp, dx) in enumerate([(5, 6, 8, -0.6), (9, 10, 12, 0), (13, 14, 16, 0.5), (17, 18, 20, 1.0)]):
        lm[mcp] = P(x=cx + dx * s, y=cy)
        lm[pip] = P(x=cx + dx * s, y=cy - 0.5 * s)
        if fingers[j]:
            lm[tp] = P(x=cx + dx * s, y=cy - 1.2 * s)
        else:
            lm[tp] = P(x=cx + dx * s, y=cy - 0.5 * s if loose else cy + 0.6 * s)
    lm[4] = P(x=cx - 1.6 * s, y=cy - 0.8 * s) if thumb == "up" else P(x=cx - 0.75 * s, y=cy - 0.35 * s)
    return lm


T = [0.0]


def feed(g, n, **k):
    for _ in range(n):
        T[0] += 1 / 30
        g.update(hand(**k), T[0])


# --- a relaxed fist stays a fist (the clutch) once it has been made, in both styles
for style in ("pinch", "trigger"):
    g = hm.GestureMouse(1920, 1080, style=style)
    feed(g, 5)
    feed(g, 4, fingers=(0, 0, 0, 0))
    ok_in = g.state == "clutch (fist)"
    pos = g.mouse.position
    states = set()
    for i in range(15):  # fingers relax half-way open while the hand moves back
        feed(g, 1, fingers=(0, 0, 0, 0), loose=True, cx=0.5 - 0.01 * i)
        states.add(g.state)
    check(f"{style}: a relaxed fist keeps the clutch (states {sorted(states)}, cursor still)",
          ok_in and states == {"clutch (fist)"} and g.mouse.position == pos)

# --- status line: no camera at startup says so (not "Starting camera..." forever)
ui = P(state=hm.AppState(False), gm=hm.GestureMouse(1920, 1080),
       WARN="warn", MUTED="muted", OK="ok", BLUE="blue", ACCENT="accent")
ui.gm.state = "no camera"
text, color, row = hm.ControlPanel.status_info(ui)
check(f"no camera at startup: status says so ({text!r})", "amera" in text and "Starting" not in text
      and color == "warn")
ui.state.fps = 30.0  # camera was working, then went away
text, color, row = hm.ControlPanel.status_info(ui)
check(f"camera lost while running: warning colour ({text!r}, {color})", "amera" in text and color == "warn")

# --- every engine state has a status text
for s in ("move", "click", "drag", "right click", "scroll", "clutch (fist)", "aim", "shoot",
          "aim (right)", "gliding"):
    ui.gm.state = s
    text, _, _ = hm.ControlPanel.status_info(ui)
    check(f"status text for {s!r}: {text!r}", text != s)

# --- calibration applied from the window waits for the tracker's update (thread-safe)
g = hm.GestureMouse(1920, 1080)
started, waited = threading.Event(), []


def tracker():
    with g.lock:  # the tracker thread in the middle of update()
        started.set()
        time.sleep(0.3)
        waited.append(g.PINCH_ON)  # thresholds must not change under it


th = threading.Thread(target=tracker)
th.start()
started.wait()
hm.apply_calibration(g, {"PINCH_ON": 0.4, "PINCH_OFF": 0.55})
th.join()
check(f"apply_calibration waits for the gesture lock (tracker saw {waited[0]})",
      waited[0] == hm.GestureMouse.PINCH_ON and g.PINCH_ON == 0.4)

check.done()
