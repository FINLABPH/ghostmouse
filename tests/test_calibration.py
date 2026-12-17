"""Calibration: threshold derivation, the step logic and applying the result to GestureMouse,
with synthetic hands (no camera, no display). Run: python tests/test_calibration.py"""
import os
import random
import sys
import types

calls = []


class FakeMouse:
    def __init__(self):
        self._p = (960, 540)

    @property
    def position(self):
        return self._p

    @position.setter
    def position(self, v):
        self._p = v

    def press(self, b): calls.append(("press", b))
    def release(self, b): calls.append(("release", b))
    def click(self, b): calls.append(("click", b))
    def scroll(self, dx, dy): calls.append(("scroll", dy))


m = types.ModuleType("pynput.mouse")
m.Controller = FakeMouse
m.Button = types.SimpleNamespace(left="L", right="R")
sys.modules["pynput"] = types.ModuleType("pynput")
sys.modules["pynput.mouse"] = m
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import hand_mouse as hm  # noqa: E402

P = types.SimpleNamespace
R = []
random.seed(1)


def check(name, ok):
    R.append(ok)
    print(("PASS " if ok else "FAIL ") + name)


def hand(cx=0.5, cy=0.5, s=0.1, fingers=(1, 1, 1, 1), pose="open", g=0.0, jitter=0.0):
    """Synthetic hand, palm length 2*s. pose: open (thumb out to the side), pinch_l / pinch_r
    (thumb g palm lengths below the index / middle tip), gun_up, gun_down (thumb g palm lengths
    from the index's middle joint)."""
    j = lambda: random.uniform(-jitter, jitter) * s  # noqa: E731
    lm = [P(x=cx, y=cy + 2 * s) for _ in range(21)]
    for k, (mcp, pip, tip, dx) in enumerate([(5, 6, 8, -0.6), (9, 10, 12, 0), (13, 14, 16, 0.5), (17, 18, 20, 1.0)]):
        lm[mcp] = P(x=cx + dx * s, y=cy)
        lm[pip] = P(x=cx + dx * s, y=cy - 0.5 * s)
        lm[tip] = P(x=cx + dx * s + j(), y=cy - 1.2 * s + j()) if fingers[k] else P(x=cx + dx * s, y=cy + 0.6 * s)
    if pose == "open":
        lm[4] = P(x=cx - 1.5 * s + j(), y=cy + s + j())
    elif pose in ("pinch_l", "pinch_r"):
        t = lm[8 if pose == "pinch_l" else 12]
        lm[4] = P(x=t.x, y=t.y + 2 * g * s)
    elif pose == "gun_up":
        lm[4] = P(x=cx - 1.6 * s + j(), y=cy - 0.8 * s + j())
    else:  # gun_down
        lm[4] = P(x=cx - 0.6 * s - 2 * g * s, y=cy - 0.5 * s)
    return lm


GUN = (1, 0, 0, 0)


def calibrate(style="pinch", g_l=0.05, g_r=0.05, g_trig=0.1, open_jitter=0.05):
    """Run a whole CalibrationSession with a simulated user. Returns the session."""
    gm = hm.GestureMouse(1920, 1080, style=style)
    cal = hm.CalibrationSession(style)
    t = [0.0]

    def feed(lm, n=1):
        for _ in range(n):
            t[0] += 1 / 30
            cal.feed(dict(gm.measure(lm), t=t[0]) if lm is not None else None)

    feed(None, 5)
    feed(hand(jitter=open_jitter), 75)  # 2.5 s relaxed open hand
    if style == "pinch":
        for pose, g in (("pinch_l", g_l), ("pinch_r", g_r)):
            for _ in range(3):
                feed(hand(pose=pose, g=g), 6)
                feed(hand(jitter=open_jitter), 8)
    else:
        feed(hand(fingers=GUN, pose="gun_up", jitter=0.03), 75)
        for _ in range(3):
            feed(hand(fingers=GUN, pose="gun_down", g=g_trig), 6)
            feed(hand(fingers=GUN, pose="gun_up"), 8)
    return cal


def clicks_with(gm, pose, g, frames=6, t0=0.0, fingers=(1, 1, 1, 1)):
    calls.clear()
    t = t0
    for _ in range(frames):
        t += 1 / 30
        gm.update(hand(pose="open", fingers=fingers), t)
    for _ in range(frames):
        t += 1 / 30
        gm.update(hand(pose=pose, g=g, fingers=fingers), t)
    pressed = list(calls)
    for _ in range(frames):
        t += 1 / 30
        gm.update(hand(pose="gun_up" if fingers == GUN else "open", fingers=fingers), t)
    return pressed, list(calls), t


# ---- the session steps
c = hm.CalibrationSession("pinch")
c.feed(None)
check("no hand: asks to show the hand", "Show your hand" in c.hint and c.step == "open")
gm0 = hm.GestureMouse(1920, 1080)
for i in range(30):
    c.feed(dict(gm0.measure(hand(fingers=(0, 0, 0, 0))), t=i / 30))
check("open step waits for an open hand (fist ignored)", c.progress() == 0 and c.step == "open")
for i in range(30):
    c.feed(dict(gm0.measure(hand()), t=1 + i / 30))
check("open step fills while the hand is open", 0.3 < c.progress() < 0.7)
c.feed(dict(gm0.measure(hand()), t=1 + 29 / 30))
check("same camera frame twice counts once", 0.3 < c.progress() < 0.7 and len(c.data["open"]) == 30)
for i in range(40):
    c.feed(dict(gm0.measure(hand()), t=2 + i / 30))
check("after 2 s: on to the index pinch", c.step == "pinch_l")
tt = 4.0
for _ in range(2):  # pinches with the middle finger during the index step don't count
    for pose in ["pinch_r"] * 5 + ["open"] * 5:
        tt += 1 / 30
        c.feed(dict(gm0.measure(hand(pose=pose, g=0.05)), t=tt))
check("wrong finger is not counted, and says so", len(c.data["pinch_l"]) == 0 and "middle" in c.hint)

s = calibrate()
check("full pinch calibration completes", s.done and s.result is not None)
cal, problems = s.result
print("   typical hand:", cal)
check("typical hand: click point near the standard one",
      not problems and 0.22 <= cal["PINCH_ON"] <= 0.32 and cal["PINCH_OFF"] > cal["PINCH_ON"] + 0.05)
check("palm size measured", abs(cal["palm"] - 0.2) < 0.01)

# ---- a loose pincher: fingertips stop 0.36 palm lengths apart (default click point is 0.28)
gm = hm.GestureMouse(1920, 1080)
pressed, _, t = clicks_with(gm, "pinch_l", 0.36)
check("loose pinch does NOT click with the defaults", ("press", "L") not in pressed)
s = calibrate(g_l=0.36, g_r=0.36)
cal, problems = s.result
print("   loose pincher:", cal)
check("loose pincher: click point above their pinch", not problems and cal["PINCH_ON"] >= 0.36 + 0.08)
check("loose pincher: but never trivially easy", cal["PINCH_ON"] <= 0.45)
hm.apply_calibration(gm, cal)
pressed, all_calls, t = clicks_with(gm, "pinch_l", 0.36, t0=t)
check("after calibrating, their loose pinch clicks and opening releases",
      ("press", "L") in pressed and ("release", "L") in all_calls)
pressed, _, t = clicks_with(gm, "pinch_r", 0.36, t0=t)
check("...and their loose middle pinch right-clicks", ("click", "R") in pressed)
pressed, _, t = clicks_with(gm, "open", 0, t0=t)
check("...and a relaxed open hand never clicks", not any(k in ("press", "click") for k, _ in pressed))
check("class defaults untouched (override is per instance)",
      hm.GestureMouse.PINCH_ON == 0.28 and gm.PINCH_ON != 0.28)
open_min = min(gm.measure(hand())["pinch_l"], gm.measure(hand())["pinch_r"])
check(f"finger-mode pre-pinch hold ({cal['PRE_PINCH']}) stays below the open hand ({open_min:.2f})",
      cal["PINCH_OFF"] <= cal["PRE_PINCH"] < open_min - 0.1)
hm.apply_calibration(gm, None)
check("reset: back to the class defaults", gm.PINCH_ON == 0.28 and not hm.is_calibrated(gm))

# ---- clamps and failures, straight on derive_thresholds
o = lambda pl, pr=None: [{"palm": 0.2, "pinch_l": pl, "pinch_r": pr or pl + 0.1, "fingers": 4}] * 20  # noqa: E731
cal, p = hm.derive_thresholds({"open": o(1.6), "pinch_l": [0.0, 0.01, 0.0], "pinch_r": [0.02] * 3})
print("   perfect pincher:", cal)
check(f"perfect pincher, very open hand: click point stays tight ({cal.get('PINCH_ON')}), not trivially easy",
      not p and 0.2 <= cal["PINCH_ON"] <= 0.25 and cal["PINCH_OFF"] <= 0.4)
cal, p = hm.derive_thresholds({"open": o(0.5), "pinch_l": [0.0] * 3, "pinch_r": [0.0] * 3})
check(f"small open hand: click point floored at 0.2 ({cal.get('PINCH_ON')}), release below open",
      not p and cal["PINCH_ON"] == 0.2 and cal["PINCH_OFF"] <= 0.4)
cal, p = hm.derive_thresholds({"open": o(1.0), "pinch_l": [0.85, 0.9, 0.8], "pinch_r": [0.9] * 3})
check("closed ~ open: refused, defaults kept", p == ["pinch"] and "PINCH_ON" not in cal)
cal, p = hm.derive_thresholds({"open": o(1.2), "pinch_l": [0.6] * 3, "pinch_r": [0.6] * 3})
check("fingertips never come close: refused rather than an impossible click point",
      p == ["pinch"] and "PINCH_ON" not in cal)
cal, p = hm.derive_thresholds({"open": o(1.2), "pinch_l": [0.05, 0.4, 0.06], "pinch_r": [0.05] * 3})
check(f"one sloppy pinch out of six doesn't loosen the click point ({cal.get('PINCH_ON')})",
      not p and cal["PINCH_ON"] <= 0.3)
cal, p = hm.derive_thresholds({"open": o(1.2), "pinch_l": [0.05, 0.3, 0.06], "pinch_r": [0.3, 0.05, 0.05]})
check(f"...but two loose ones do: every regular pinch must click ({cal.get('PINCH_ON')})",
      not p and cal["PINCH_ON"] >= 0.3 + 0.12)

# ---- trigger style
gm = hm.GestureMouse(1920, 1080, style="trigger")
pressed, _, t = clicks_with(gm, "gun_down", 0.34, fingers=GUN)
check("loose trigger press does NOT shoot with the defaults", ("press", "L") not in pressed)
s = calibrate("trigger", g_trig=0.34)
cal, problems = s.result
print("   loose trigger:", cal)
check("trigger calibration completes", s.done and not problems and "TRIG_ON" in cal and "PINCH_ON" not in cal)
hm.apply_calibration(gm, cal)
pressed, all_calls, t = clicks_with(gm, "gun_down", 0.34, t0=t, fingers=GUN)
check("after calibrating, the loose trigger press shoots and releases",
      ("press", "L") in pressed and ("release", "L") in all_calls)
s = calibrate("trigger", g_trig=0.05)
cal, problems = s.result
print("   firm trigger:", cal)
check("firm trigger: sensible thresholds below the thumb-up pose",
      0.18 <= cal["TRIG_ON"] < cal["TRIG_OFF"] < 0.52 - 0.04)

# ---- saved values are validated
gm = hm.GestureMouse(1920, 1080)
hm.apply_calibration(gm, {"PINCH_ON": 0.01, "PINCH_OFF": 0.4, "TRIG_ON": "x", "PRE_PINCH": True})
check("out-of-range / junk saved values are ignored", not hm.is_calibrated(gm))
hm.apply_calibration(gm, {"PINCH_ON": 0.4, "PINCH_OFF": 0.3})
check("release point below click point is ignored", not hm.is_calibrated(gm))
hm.apply_calibration(gm, {"PINCH_ON": 0.35, "PINCH_OFF": 0.47, "PRE_PINCH": 0.6, "palm": 0.2})
check("valid saved values are applied", gm.PINCH_ON == 0.35 and gm.PINCH_OFF == 0.47 and gm.PRE_PINCH == 0.6)

print("ALL OK" if all(R) else "SOME FAILED")
sys.exit(0 if all(R) else 1)
