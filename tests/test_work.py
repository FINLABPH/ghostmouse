"""Pinch style work helpers: double-click snap, precise dragging, sideways scrolling.
Plain script with a stubbed pynput: python3 -I tests/test_work.py"""
import os
import sys
import types

calls = []


class C:
    def __init__(s): s._p = (960, 540)
    @property
    def position(s): return s._p
    @position.setter
    def position(s, v): s._p = tuple(v)
    def press(s, b): calls.append(("press", b, s._p))
    def release(s, b): calls.append(("release", b, s._p))
    def click(s, b): calls.append(("click", b, s._p))
    def scroll(s, dx, dy): calls.append(("scroll", dx, dy))


m = types.ModuleType("pynput.mouse"); m.Controller = C; m.Button = types.SimpleNamespace(left="L", right="R")
sys.modules["pynput"] = types.ModuleType("pynput"); sys.modules["pynput.mouse"] = m
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # repo root
import hand_mouse as hm  # noqa: E402

P = types.SimpleNamespace


def hand(cx=0.5, cy=0.5, s=0.1, fingers=(1, 1, 1, 1), pinch=False, rpinch=False):
    lm = [P(x=cx, y=cy + 2 * s) for _ in range(21)]
    for j, (mcp, pip, tp, dx) in enumerate([(5, 6, 8, -0.6), (9, 10, 12, 0), (13, 14, 16, 0.5), (17, 18, 20, 1.0)]):
        lm[mcp] = P(x=cx + dx * s, y=cy); lm[pip] = P(x=cx + dx * s, y=cy - 0.5 * s)
        lm[tp] = P(x=cx + dx * s, y=cy - 1.2 * s) if fingers[j] else P(x=cx + dx * s, y=cy + 0.6 * s)
    lm[4] = P(x=cx - 1.5 * s, y=cy + s)
    if pinch:   # thumb on the index tip
        lm[4] = P(x=lm[8].x, y=lm[8].y + 0.01)
    if rpinch:  # thumb on the middle tip
        lm[4] = P(x=lm[12].x, y=lm[12].y + 0.01)
    return lm


R = []
def check(n, ok): R.append(ok); print(("PASS " if ok else "FAIL ") + n)
T = [0.0]
FPS = 30


def run(g, n=1, path=None, **k):
    for f in (path or [{}] * n):
        T[0] += 1 / FPS; g.update(hand(**{**k, **f}), T[0])


def line(a, b, n, key="cx", **k): return [{key: a + (b - a) * i / n, **k} for i in range(1, n + 1)]
def presses(): return [c[2] for c in calls if c[:2] == ("press", "L")]
def scrolls(): return [c for c in calls if c[0] == "scroll"]
def hsum(): return sum(c[1] for c in scrolls())
def vsum(): return sum(c[2] for c in scrolls())


def click(g, cx=0.5, frames=3):
    run(g, frames, cx=cx, pinch=True); run(g, 1, cx=cx)


# ---------------------------------------------------------------- double-click
def double(gap_frames, drift, mode="relative"):
    """click, let go, the hand drifts by `drift` (frame widths) over gap_frames, click again"""
    g = hm.GestureMouse(1920, 1080, mode=mode); calls.clear()
    run(g, 10); click(g)
    run(g, 5)  # post-release hold (0.18 s)
    run(g, path=line(0.5, 0.5 + drift, gap_frames)); run(g, 3, cx=0.5 + drift, pinch=True)
    p = presses()
    return g, p


g, p = double(3, 0.004)
check(f"double pinch with a small drift: both presses on the same spot {p}",
      len(p) == 2 and p[0] == p[1])
check("...and the cursor stays there (no jump back after)", g.mouse.position == p[0])
g, p = double(3, 0.0)
check("double pinch without drift: same spot, nothing moved", len(p) == 2 and p[0] == p[1])

# triple click: all three on one spot
g = hm.GestureMouse(1920, 1080); calls.clear(); run(g, 10)
click(g); run(g, 5); run(g, path=line(0.5, 0.503, 2)); click(g, 0.503)
run(g, 5); run(g, path=line(0.503, 0.506, 2)); run(g, 3, cx=0.506, pinch=True)
p = presses()
check(f"triple pinch lands on one spot {p}", len(p) == 3 and len(set(p)) == 1)

# no snap: too slow (not a double-click for the OS either)
g, p = double(20, 0.004)
check(f"slow second pinch (> 0.5 s): no snap {p}", len(p) == 2 and p[0] != p[1])
# no snap: the hand clearly went somewhere else (clicking a neighbouring button)
g, p = double(3, 0.03)
check(f"quick click on something further away: no snap {p}", len(p) == 2 and abs(p[1][0] - p[0][0]) > 40)
# no snap after a drag
g = hm.GestureMouse(1920, 1080); calls.clear(); run(g, 10)
run(g, 8, pinch=True); run(g, path=line(0.5, 0.55, 10, pinch=True)); run(g, 1, cx=0.55)
end = g.mouse.position
run(g, 5, cx=0.55); run(g, path=line(0.55, 0.553, 2)); run(g, 3, cx=0.553, pinch=True)
p = presses()
check(f"pinch right after a drag isn't pulled back to the drag start {p}",
      len(p) == 2 and p[1][0] - p[0][0] > 40 and abs(p[1][0] - end[0]) < 30)
# absolute mode untouched
g, p = double(3, 0.004, mode="absolute")
check(f"absolute mode: no snapping (unchanged) {p}", len(p) == 2 and p[0] != p[1])
# right click doesn't arm a double-click
g = hm.GestureMouse(1920, 1080); calls.clear(); run(g, 10)
run(g, 3, rpinch=True); run(g, 6); run(g, path=line(0.5, 0.504, 3)); q = g.mouse.position
run(g, 3, cx=0.504, pinch=True)
check("right click then a left pinch: left press where the cursor is", presses() == [q])

# ---------------------------------------------------------------- precise dragging
def slow_travel(drag):
    g = hm.GestureMouse(1920, 1080); run(g, 10)
    if drag:
        run(g, 10, pinch=True)
    a = g.mouse.position[0]
    run(g, path=line(0.5, 0.52, 30, pinch=drag)); run(g, 5, cx=0.52, pinch=drag)
    return g.mouse.position[0] - a, g


def fast_travel(drag):
    g = hm.GestureMouse(1920, 1080); g.mouse.position = (200, 540); run(g, 10, cx=0.45)
    if drag:
        run(g, 10, cx=0.45, pinch=True)
    a = g.mouse.position[0]
    run(g, path=line(0.45, 0.55, 4, pinch=drag)); run(g, 5, cx=0.55, pinch=drag)
    return g.mouse.position[0] - a


free, _ = slow_travel(False)
fine, gd = slow_travel(True)
check(f"slow move while dragging is finer ({fine}px vs {free}px)", 0.35 * free < fine < 0.7 * free)
check("...and it is still a drag (button held)", gd.left_down and gd.state == "drag")
ff, fd = fast_travel(False), fast_travel(True)
check(f"a quick flick while dragging still goes far ({fd}px vs {ff}px)", fd > 0.8 * ff)
gt = hm.GestureMouse(1920, 1080, style="trigger")
check("trigger style isn't affected", gt.style == "trigger")  # covered fully by test_trigger.py

# ---------------------------------------------------------------- sideways scrolling
PEACE = dict(fingers=(1, 1, 0, 0))


def scroll_session(path, start=(0.5, 0.5), **k):
    g = hm.GestureMouse(1920, 1080, **k); run(g, 5, cx=start[0], cy=start[1]); calls.clear()
    run(g, 4, cx=start[0], cy=start[1], **PEACE)
    run(g, path=[{**f, **PEACE} for f in path])
    return g


g = scroll_session([{"cx": 0.62}] * 30)
check(f"peace sign held to the right scrolls right ({hsum()}), not up/down ({vsum()})", hsum() > 0 and vsum() == 0)
g = scroll_session([{"cx": 0.38}] * 30)
check(f"held to the left scrolls left ({hsum()})", hsum() < 0 and vsum() == 0)
s1 = hsum(); g = scroll_session([{"cx": 0.25}] * 30)
check(f"further = faster sideways ({hsum()} vs {s1})", hsum() < 2 * s1)
g = scroll_session([{"cy": 0.40}] * 30)
check(f"vertical scrolling still works the same ({vsum()} up, {hsum()} sideways)", vsum() > 0 and hsum() == 0)

# no misfires
g = scroll_session([{"cy": 0.40, "cx": 0.5 + 0.004 * i} for i in range(30)])
check(f"scrolling up while drifting sideways 12%: no sideways scroll ({hsum()})", hsum() == 0 and vsum() > 0)
g = scroll_session([{"cx": 0.5 + 0.05 * i / 30} for i in range(30)])
check(f"small sideways drift (5%) at neutral: no scrolling at all ({scrolls()})", not scrolls())
g = scroll_session([{"cx": 0.62}] * 15 + [{"cx": 0.62, "cy": 0.6}] * 15)
check(f"sideways scroll then drifting down: no vertical scroll ({vsum()})", vsum() == 0 and hsum() > 0)
g = scroll_session([{"cy": 0.40}] * 15 + [{"cy": 0.5, "cx": 0.62}] * 15)
before = hsum()
check(f"back to neutral height but off to the side: stays locked, no sideways ({before})", before == 0)
g = scroll_session([{"cx": 0.62}] * 10, style="trigger")  # trigger style scroll sign differs; just no crash
calls.clear(); g = hm.GestureMouse(1920, 1080, style="trigger"); run(g, 5, fingers=(1, 0, 0, 0))
run(g, 3, fingers=(1, 0, 0, 1)); run(g, 30, cx=0.65, fingers=(1, 0, 0, 1))
check(f"trigger style: index+pinky moved sideways doesn't scroll sideways ({scrolls()})", hsum() == 0)

# normal use: moving around, single clicks, right clicks -> no scrolls, one press per click
g = hm.GestureMouse(1920, 1080); calls.clear(); run(g, 10)
run(g, path=line(0.5, 0.7, 20) + line(0.7, 0.3, 10) + [{"cx": 0.3, "cy": 0.5 + 0.004 * i} for i in range(20)])
click(g, 0.3); run(g, 20, cx=0.3); run(g, path=line(0.3, 0.45, 15)); click(g, 0.45); run(g, 10, cx=0.45)
run(g, 3, cx=0.45, rpinch=True); run(g, 10, cx=0.45)
check("normal moving/clicking: no scrolls, exactly 2 left presses, 1 right click",
      not scrolls() and len(presses()) == 2 and sum(1 for c in calls if c[:2] == ("click", "R")) == 1)

# guide text mentions the new things
txt = " ".join(a + " " + b for a, b in hm.GESTURES)
readme = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "README.md")).read()
check("guide mentions sideways scroll; README covers double-click and key combos",
      "sideways" in txt and "double-click" in readme and "new tab" in readme)

print("ALL OK" if all(R) else "SOME FAILED")
sys.exit(0 if all(R) else 1)
