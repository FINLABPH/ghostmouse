"""Trigger (finger-gun) gesture style and game mode against realistic, noisy simulated hands.
Run: python3 tests/test_sim_trigger.py   (no camera or display needed)"""
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sim import Checker, Rig, SimHand  # noqa: E402

check = Checker()
SEEDS = range(10)
VIEWS = [dict(), dict(pitch=-0.4), dict(pitch=0.5), dict(yaw=0.5), dict(yaw=-0.4), dict(roll=0.6),
         dict(roll=-0.5), dict(scale=0.1), dict(scale=0.25)]


def rig(seed, pose="gun_up", game=False, **kw):
    return Rig(SimHand(seed=seed, pose=pose, **kw), style="trigger", game=game)


def wander(r, frames, rng):
    while frames > 0:
        n = rng.randint(8, 40)
        r.hand.move(frames=n, x=rng.uniform(0.3, 0.7), y=rng.uniform(0.4, 0.7))
        r.run(n + rng.randint(0, 12))
        frames -= n


def sequence(seq, seed, game=False, frames=(3, 8), **kw):
    rng = random.Random(seed)
    r = rig(seed, seq[0], game, **kw)
    r.run(15)
    m = r.mark()
    for p in seq[1:]:
        r.hand.pose(p, frames=rng.randint(*frames))
        r.until_settled(rng.randint(6, 15))
    return r, m


for game in (False, True):
    tag = "game" if game else "desktop"

    # ---- aiming around: no shots, no right button, no scrolling
    bad = {"L": 0, "R": 0, "scroll": 0}
    for v in [dict(glitch=0.02, drop=0.02)] + VIEWS:
        for s in SEEDS[:3]:
            r = rig(s, game=game, **v)
            r.run(20)
            m = r.mark()
            wander(r, 300, random.Random(s))
            bad["L"] += r.clicks(m, "L")
            bad["R"] += r.clicks(m, "R")
            bad["scroll"] += r.scrolled(m)
    check(f"{tag}: aiming around (noise, glitches, drops, 10 views, 300 s): no false events {bad}",
          not any(bad.values()))

    # ---- every shot registers once, in every view
    miss = []
    for i, v in enumerate(VIEWS):
        for s in SEEDS[:3]:
            r, m = sequence(("gun_up", "gun_down", "gun_up"), s * 10 + i, game, **v)
            if (r.clicks(m, "L"), len(r.evs(m, "release", "L")), r.clicks(m, "R")) != (1, 1, 0):
                miss.append(v)
    check(f"{tag}: thumb down = exactly one shot in all views ({miss})", not miss)

    miss = []
    for i, v in enumerate(VIEWS):
        for s in SEEDS[:3]:
            r, m = sequence(("gun_up", "gun2_up", "gun_up"), s * 10 + i, game, **v)
            if (r.clicks(m, "R"), len(r.evs(m, "release", "R")), r.clicks(m, "L")) != (1, 1, 0):
                miss.append(v)
    check(f"{tag}: middle finger up = right button once, no shot, in all views ({miss})", not miss)

    # ---- clutching (fist) and other pose changes never shoot
    shots = n = 0
    for seq in [("gun_up", "fist", "gun_up"), ("gun_up", "rock_up", "gun_up"), ("gun_up", "open", "gun_up"),
                ("gun_up", "fist", "gun2_up", "gun_up"), ("gun2_up", "fist", "gun_up")]:
        for i, v in enumerate([dict(), dict(pitch=-0.4), dict(yaw=0.5), dict(scale=0.12)]):
            for s in SEEDS:
                r, m = sequence(seq, 500 + s * 7 + i, game, **v)
                shots += r.clicks(m, "L")
                n += len(seq) - 1
    check(f"{tag}: {n} pose changes (fist clutch, scroll sign, open hand): {shots} false shots", shots <= n // 200)

    # ---- holding fire while aiming: never interrupted
    drops = []
    for v in [dict(), dict(scale=0.1), dict(glitch=0.03, drop=0.03), dict(pitch=-0.4, yaw=0.4)]:
        for s in SEEDS[:5]:
            r = rig(s, game=game, **v)
            r.run(15)
            r.hand.pose("gun_down", frames=3)
            r.until_settled(3)
            m = r.mark()
            a = r.pos()
            rng = random.Random(s)
            for _ in range(6):
                r.hand.move(frames=15, x=rng.uniform(0.35, 0.65), y=rng.uniform(0.45, 0.65))
                r.run(15)
            moved = abs(r.pos()[0] - a[0]) + abs(r.pos()[1] - a[1])
            if r.evs(m, "release", "L") or not r.gm.left_down or moved < 50:
                drops.append((v, s, moved))
    check(f"{tag}: 3 s of held fire while aiming: never interrupted, aim keeps moving ({drops})", not drops)

    # ---- scrolling with index + pinky (thumb up)
    r = rig(3, game=game)
    r.run(15)
    r.hand.pose("rock_up", frames=5)
    r.until_settled(10)
    m = r.mark()
    r.hand.move(frames=8, y=0.45)
    r.run(30)
    up = sum(e[2] for e in r.evs(m, "scroll"))
    check(f"{tag}: index + pinky, tilt up = scroll up ({up}), no shot", up > 0 and r.clicks(m, "L") == 0)

    # ---- nothing stays pressed
    for hold in ("gun_down", "gun2_up"):
        r = rig(4, game=game)
        r.run(15)
        r.hand.pose(hold, frames=3)
        r.until_settled(5)
        was = dict(r.down)
        r.hand.visible = False
        r.run(15)
        check(f"{tag}: hand leaves while {hold} holds a button {was}: released within 0.5 s",
              any(was.values()) and not any(r.down.values()) and not r.gm.left_down and not r.gm.right_down)
    stuck = 0
    for s in SEEDS:
        rng = random.Random(s)
        r = rig(s, game=game, glitch=0.03, drop=0.03)
        r.run(10)
        for _ in range(40):
            r.hand.pose(rng.choice(["gun_up", "gun_down", "gun2_up", "gun2_down", "fist", "rock_up", "open"]),
                        frames=rng.randint(1, 6))
            r.hand.move(frames=rng.randint(3, 15), x=rng.uniform(0.3, 0.7), y=rng.uniform(0.4, 0.7))
            if rng.random() < 0.1:
                r.hand.visible = False
                r.run(rng.randint(1, 20))
                r.hand.visible = True
            r.run(rng.randint(2, 20))
        r.hand.pose("gun_up", frames=3)
        r.until_settled(15)
        for b in "LR":
            stuck += r.down[b] or len(r.evs(0, "press", b)) != len(r.evs(0, "release", b))
        r.hand.visible = False
        r.run(15)
        stuck += r.down["L"] or r.down["R"]
    check(f"{tag}: random rapid pose fuzz: no stuck buttons ({stuck})", stuck == 0)

# ---- how fast a shot fires: frames from the thumb starting down to the button press
lat = []
for s in SEEDS:
    r = rig(s, game=True, noise=0.003)
    r.run(15)
    m = r.mark()
    r.hand.pose("gun_down", frames=3)
    r.run(12)
    p = r.evs(m, "press", "L")
    lat.append(p[0][0] - m + 1 if p else 99)
print(f"INFO shot latency: thumb moves over 3 frames, button down after {min(lat)}-{max(lat)} frames")
check(f"game: a quick thumb press fires within 5 frames ({max(lat)})", max(lat) <= 5)

check.done()
