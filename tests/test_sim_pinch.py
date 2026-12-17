"""Pinch gesture style against realistic, noisy simulated hands (see sim.py).
Run: python3 tests/test_sim_pinch.py   (no camera or display needed)"""
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sim import Checker, Rig, SimHand  # noqa: E402

check = Checker()
SEEDS = range(12)
VIEWS = [dict(), dict(pitch=-0.4), dict(pitch=0.5), dict(yaw=0.7), dict(yaw=-0.7), dict(roll=0.6),
         dict(roll=-0.5), dict(scale=0.09), dict(scale=0.25)]


def rig(seed, pose="relaxed", **kw):
    return Rig(SimHand(seed=seed, pose=pose, **kw), style="pinch")


def wander(r, frames, rng, x=(0.3, 0.7), y=(0.4, 0.7)):
    """Move the hand around the frame like someone pointing at things."""
    while frames > 0:
        n = rng.randint(8, 40)
        r.hand.move(frames=n, x=rng.uniform(*x), y=rng.uniform(*y))
        r.run(n + rng.randint(0, 12))
        frames -= n


def sequence(seq, seed, frames=(3, 8), **kw):
    """Go through a list of poses (each change over a few frames, fingers out of step)."""
    rng = random.Random(seed)
    r = rig(seed, seq[0], **kw)
    r.run(15)
    m = r.mark()
    for p in seq[1:]:
        r.hand.pose(p, frames=rng.randint(*frames))
        r.until_settled(rng.randint(6, 15))
    return r, m


# ---- 1. pointing around must never click, right-click or scroll
bad = {"L": 0, "R": 0, "scroll": 0}
odd_states = set()
for v in [dict(glitch=0.02, drop=0.02)] + VIEWS:
    for s in SEEDS[:4]:
        r = rig(s, **v)
        r.run(20)
        m = r.mark()
        wander(r, 300, random.Random(s))
        bad["L"] += r.clicks(m, "L")
        bad["R"] += r.clicks(m, "R")
        bad["scroll"] += r.scrolled(m)
        odd_states |= set(r.states[m:]) - {"move", "no hand"}
check(f"pointing/moving (noise, glitches, dropped frames, 10 views, 400 s): no false events {bad}",
      not any(bad.values()))
check(f"relaxed hand in any of those views never reads as scroll or fist (saw {sorted(odd_states)})",
      not odd_states)

# ---- 2. clicks register at every distance and angle: exactly one press + release
miss = []
moved = slip = 0
for i, v in enumerate(VIEWS + [dict(scale=0.12, roll=0.4, pitch=-0.3), dict(scale=0.2, yaw=0.5, pitch=0.3)]):
    for s in SEEDS[:3]:
        r, m = sequence(("relaxed", "pinch", "relaxed"), s * 10 + i, **v)
        if (r.clicks(m, "L"), len(r.evs(m, "release", "L")), r.clicks(m, "R")) != (1, 1, 0):
            miss.append(v)
        # a quick click (pinch held ~0.15 s): where it lands vs. where the cursor was
        r = rig(s * 10 + i, **v)
        r.run(20)
        p0 = r.pos()
        r.hand.pose("pinch", frames=4)
        r.run(8)
        r.hand.pose("relaxed", frames=4)
        r.run(10)
        press = r.evs(0, "press", "L")
        release = r.evs(0, "release", "L")
        if press and release:
            a, b = r.cursor[press[0][0]], r.cursor[release[0][0]]
            moved = max(moved, abs(a[0] - p0[0]) + abs(a[1] - p0[1]))
            slip = max(slip, abs(b[0] - a[0]) + abs(b[1] - a[1]))
        else:
            miss.append(("quick", v))
check(f"left click works in all {len(VIEWS) + 2} views x 3, slow and quick (misses/extra: {miss})", not miss)
check(f"clicks land where the cursor was (within {moved}px, about the still-hand jitter)", moved <= 30)
check(f"the cursor doesn't slip between press and release of a quick click ({slip}px)", slip <= 3)

miss = []
for i, v in enumerate(VIEWS):
    for s in SEEDS[:3]:
        r, m = sequence(("relaxed", "pinch_middle", "relaxed"), s * 10 + i, **v)
        if (r.clicks(m, "R"), r.clicks(m, "L")) != (1, 0):
            miss.append((v, r.clicks(m, "R"), r.clicks(m, "L")))
check(f"right click works in all views, exactly once, no left click ({miss})", not miss)

# ---- 3. closing a left pinch past the middle finger doesn't right-click
extra = 0
for s in SEEDS:
    r = rig(s)
    r.run(15)
    m = r.mark()
    r.hand.pose("pinch_middle", frames=8)  # thumb heads for the middle finger first...
    r.run(3)
    r.hand.pose("pinch", frames=4)         # ...then goes to the index
    r.until_settled(8)
    extra += r.clicks(m, "R")
    ok_left = r.clicks(m, "L") == 1
check(f"thumb sweeping past the middle finger into a left pinch: no right click ({extra})", extra == 0 and ok_left)

# ---- 4. pose changes never click
TRANS = [("relaxed", "peace", "relaxed"), ("open", "peace", "open"), ("relaxed", "fist", "relaxed"),
         ("open", "fist", "open"), ("peace", "fist", "peace"), ("relaxed", "point", "relaxed"),
         ("fist", "peace", "relaxed"), ("relaxed", "fist", "peace", "fist", "relaxed")]
total = n = 0
worst = []
for seq in TRANS:
    for i, v in enumerate([dict(), dict(pitch=-0.4), dict(yaw=0.6), dict(roll=0.5), dict(scale=0.12)]):
        for s in SEEDS[:8]:
            r, m = sequence(seq, 1000 + s * 17 + i, **v)
            c = r.clicks(m, "L") + r.clicks(m, "R")
            total += c
            n += len(seq) - 1
            if c:
                worst.append((seq, v))
check(f"{n} pose changes (peace, fist, point, quick and slow, 5 views): {total} false clicks", total <= n // 200)
quick = 0
for s in SEEDS:
    r, m = sequence(("relaxed", "fist", "relaxed", "peace", "relaxed", "fist", "open"), s, frames=(1, 3))
    quick += r.clicks(m, "L") + r.clicks(m, "R")
check(f"very quick pose changes (1-3 frames): no clicks ({quick})", quick == 0)

# ---- 5. drags hold: no drop while moving, also far away / with glitches and dropped frames
drops = []
for v in [dict(), dict(scale=0.1), dict(scale=0.25), dict(glitch=0.03, drop=0.03), dict(pitch=-0.4, yaw=0.5)]:
    for s in SEEDS[:6]:
        r = rig(s, **v)
        r.run(15)
        r.hand.pose("pinch", frames=5)
        r.until_settled(5)
        m = r.mark()
        a = r.pos()
        rng = random.Random(s)
        for _ in range(6):
            r.hand.move(frames=15, x=rng.uniform(0.35, 0.65), y=rng.uniform(0.45, 0.65))
            r.run(15)
        travelled = abs(r.pos()[0] - a[0]) + abs(r.pos()[1] - a[1])
        if r.evs(m, "release", "L") or not r.gm.left_down or travelled < 50:
            drops.append((v, s, travelled))
        r.hand.pose("relaxed", frames=5)
        r.until_settled(10)
        if r.gm.left_down:
            drops.append((v, s, "stuck"))
check(f"3 s drags in 5 conditions x 6: never dropped, always released after ({drops})", not drops)

# a short tracking dropout mid-drag keeps the drag
r = rig(3)
r.run(15)
r.hand.pose("pinch", frames=4)
r.until_settled(10)
r.hand.visible = False
r.run(6)  # 0.2 s
r.hand.visible = True
r.run(10)
check("drag survives a 0.2 s tracking dropout", r.gm.left_down and len(r.evs(0, "release", "L")) == 0)

# ---- 6. no stuck buttons
r = rig(4)
r.run(15)
r.hand.pose("pinch", frames=4)
r.until_settled(5)
r.hand.visible = False
r.run(15)
check("hand leaves the frame mid-drag: button released within 0.5 s", not r.gm.left_down and not r.down["L"])

stuck = 0
for s in SEEDS:
    rng = random.Random(s)
    r = rig(s, glitch=0.03, drop=0.03)
    r.run(10)
    for _ in range(40):
        r.hand.pose(rng.choice(["relaxed", "open", "pinch", "pinch_middle", "peace", "fist", "point"]),
                    frames=rng.randint(1, 6))
        r.hand.move(frames=rng.randint(3, 15), x=rng.uniform(0.3, 0.7), y=rng.uniform(0.4, 0.7))
        if rng.random() < 0.1:
            r.hand.visible = False
            r.run(rng.randint(1, 20))
            r.hand.visible = True
        r.run(rng.randint(2, 20))
    r.hand.pose("relaxed", frames=3)
    r.until_settled(15)
    presses, releases = len(r.evs(0, "press", "L")), len(r.evs(0, "release", "L"))
    stuck += r.down["L"] or r.down["R"] or presses != releases
    r.hand.visible = False
    r.run(15)
    stuck += r.down["L"] or r.down["R"]
check(f"random rapid pose fuzz (12 x 40 changes, glitches, dropouts): no stuck buttons ({stuck})", stuck == 0)

# ---- 7. scrolling
for v in [dict(), dict(pitch=-0.4), dict(yaw=0.6), dict(scale=0.1)]:
    r = rig(5, **v)
    r.run(15)
    r.hand.pose("peace", frames=5)
    r.until_settled(10)
    m = r.mark()
    r.hand.move(frames=8, y=0.45)
    r.run(30)
    up = sum(e[2] for e in r.evs(m, "scroll"))
    m2 = r.mark()
    r.hand.move(frames=12, y=0.65)
    r.run(30)
    down = sum(e[2] for e in r.evs(m2, "scroll"))
    check(f"peace sign {v or 'front'}: tilt up scrolls up ({up}), down scrolls down ({down}), no clicks",
          up > 0 and down < 0 and r.clicks(m, "L") + r.clicks(m, "R") == 0)
r = rig(6)
r.run(15)
r.hand.pose("peace", frames=5)
r.until_settled(0)
m = r.mark()
r.run(60)
check(f"peace sign held still: no scrolling ({r.scrolled(m)})", r.scrolled(m) == 0)

check.done()
