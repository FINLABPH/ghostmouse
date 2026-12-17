"""Cursor quality with realistic, noisy simulated hands: jitter and drift with a still hand,
one-frame tracking glitches, and the lag the smoothing adds to real movements.
Run: python3 tests/test_sim_motion.py   (no camera or display needed)"""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sim import Checker, Rig, SimHand, load_engine  # noqa: E402

check = Checker()
hm = load_engine()
MODES = [("pinch", False, "desktop (pinch)"), ("trigger", False, "desktop (trigger)"), ("trigger", True, "game")]


def rig(seed, style, game, **kw):
    return Rig(SimHand(seed=seed, pose="relaxed" if style == "pinch" else "gun_up", **kw), style=style, game=game)


def still(style, game, seconds=10, seeds=6, **kw):
    """Hand held still: (worst spread from the mean, mean movement per frame, worst end drift,
    biggest single-frame jump), in pixels (raw counts in game mode)."""
    spread = path = drift = jump = 0.0
    for s in range(seeds):
        r = rig(s, style, game, **kw)
        r.run(30)
        m = r.mark()
        r.run(int(30 * seconds))
        a, b = r.jitter(m)
        pts = r.cursor[m:]
        spread = max(spread, a)
        path += b / len(pts) / seeds
        drift = max(drift, math.hypot(pts[-1][0] - pts[0][0], pts[-1][1] - pts[0][1]))
        jump = max(jump, max(math.hypot(q[0] - p[0], q[1] - p[1]) for p, q in zip(pts, pts[1:])))
    return spread, path, drift, jump


# ---- still hand: the cursor stays put
for style, game, tag in MODES:
    for noise, lim_spread, lim_path in ((0.002, 15, 0.3), (0.004, 30 if not game else 50, 1.2 if not game else 2.5)):
        sp, pa, dr, ju = still(style, game, noise=noise)
        check(f"{tag}, still hand, tracking noise {noise}: spread {sp:.0f}px (<= {lim_spread}), "
              f"{pa:.2f}px/frame (<= {lim_path}), drift {dr:.0f}px over 10 s", sp <= lim_spread and pa <= lim_path)

for style, game, tag in MODES:
    sp, pa, dr, ju = still(style, game, seconds=20, glitch=0.03)
    lim = 60 if not game else 70
    check(f"{tag}, still hand with one-frame tracking glitches (3% of frames): biggest jump {ju:.0f}px "
          f"(<= {lim}), drift {dr:.0f}px over 20 s (<= 50)", ju <= lim and dr <= 50)


# ---- lag: compare against the same engine with smoothing, dead band and spike check off
class Raw:
    def __init__(self, *a, **k):
        pass

    def __call__(self, x, t):
        return x

    def reset(self):
        pass


def curve(style, game, dist, frames, reference):
    gm = hm.GestureMouse
    saved = hm.OneEuro, getattr(gm, "DEADBAND", 0.0), getattr(gm, "SPIKE", 1e9)
    if reference:
        hm.OneEuro, hm.GestureMouse.DEADBAND, hm.GestureMouse.SPIKE = Raw, 0.0, 1e9
    try:
        h = SimHand(seed=0, pose="relaxed" if style == "pinch" else "gun_up", noise=0.0, frame_jitter=0.0, x=0.4)
        r = Rig(h, style=style, game=game)
        r.run(20)
        x0 = r.pos()[0]
        m = r.mark()
        h.move(frames=frames, x=0.4 + dist)
        r.run(frames + 30)
        return [p[0] - x0 for p in r.cursor[m:]]
    finally:
        hm.OneEuro, hm.GestureMouse.DEADBAND, hm.GestureMouse.SPIKE = saved


def lag(style, game, dist, frames):
    """(average delay in frames, share of the reference travel) for one hand movement."""
    a, ref = curve(style, game, dist, frames, False), curve(style, game, dist, frames, True)
    return sum(y / ref[-1] - x / a[-1] for x, y in zip(a, ref)), a[-1] / ref[-1]


# (distance, frames, description, max lag desktop, max lag game)
MOVES = [(0.15, 5, "flick 15% in 0.17 s", 1.0, 0.7), (0.08, 12, "move 8% in 0.4 s", 1.0, 0.7),
         (0.02, 20, "slow 2% in 0.7 s", 3.0, 2.0)]
for style, game, tag in MODES[::2]:
    for dist, frames, what, lim_desktop, lim_game in MOVES:
        d, share = lag(style, game, dist, frames)
        lim = lim_game if game else lim_desktop
        check(f"{tag}: {what}: smoothing adds {d:.1f} frames of lag (<= {lim}), "
              f"{share:.0%} of the unsmoothed travel", d <= lim and share >= 0.75)
d, share = lag("pinch", False, 0.008, 15)
check(f"desktop: a tiny 0.8% adjustment still moves the cursor ({share:.0%} of the unsmoothed travel, "
      f"{d:.1f} frames lag)", share >= 0.6)

check.done()
