"""Camera-to-cursor pipeline benchmark (not run in CI; prints numbers).

    python3 -I tests/bench_pipeline.py [--image hand.jpg] [--seconds 6] [--app DIR]

Runs the real hand model on a photo of a hand pasted into camera-sized frames (moving a
little each frame, so the model tracks it like a live hand) and reports:
  1. per-stage time of one frame (flip, colour conversion, model, gestures, preview picture)
     at 640x480 and 1280x720, with the model set to find 1 or 2 hands;
  2. CPU use of the real tracking loop (run_tracker) fed by a fake 30 fps camera:
     hand in view, hand in view + app-window preview, and no hand for a while (idle);
  3. how many frames the One Euro smoothing lags behind a sudden hand move.
Without --image it downloads one hand photo (Apache-2.0 MediaPipe test data) from GitHub.
"""
import argparse
import os
import sys
import tempfile
import threading
import time
import types
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# --app DIR: benchmark the hand_mouse.py in DIR instead (e.g. an older version, to compare)
APP = sys.argv[sys.argv.index("--app") + 1] if "--app" in sys.argv[:-1] else ROOT
sys.path.insert(0, APP)


class _Mouse:  # no real mouse movement while benchmarking
    position = (0, 0)
    def press(self, b): pass
    def release(self, b): pass
    def click(self, b, n=1): pass
    def scroll(self, dx, dy): pass


_m = types.ModuleType("pynput.mouse")
_m.Controller = _Mouse
_m.Button = types.SimpleNamespace(left="L", right="R", middle="M")
sys.modules["pynput"] = types.ModuleType("pynput")
sys.modules["pynput.mouse"] = _m

import cv2  # noqa: E402
import numpy as np  # noqa: E402
import mediapipe as mp  # noqa: E402
import hand_mouse as hm  # noqa: E402
from mediapipe.tasks.python import BaseOptions, vision  # noqa: E402

IMAGE_URL = ("https://raw.githubusercontent.com/google-ai-edge/mediapipe/master/mediapipe/model_maker/"
             "python/vision/gesture_recognizer/testdata/raw_data/four/0c960166-75b0-4c1b-a3cc-2ddbd5a21703.jpg")
MODEL = hm.MODEL_PATH if os.path.exists(hm.MODEL_PATH) else os.path.join(ROOT, "docs", "models",
                                                                         "hand_landmarker.task")


def hand_photo(path):
    if not path:
        path = os.path.join(tempfile.gettempdir(), "ghost_mouse_bench_hand.jpg")
        if not os.path.exists(path):
            urllib.request.urlretrieve(IMAGE_URL, path)
    img = cv2.imread(path)
    if img is None:
        sys.exit(f"cannot read {path}")
    return img


def frames(photo, w, h, n=60):
    """n camera frames (BGR, unmirrored like a webcam) with the hand drifting in a small circle."""
    s = 0.8 * min(w / photo.shape[1], h / photo.shape[0])
    hand = cv2.resize(photo, (int(photo.shape[1] * s), int(photo.shape[0] * s)), interpolation=cv2.INTER_AREA)
    out = []
    for i in range(n):
        f = np.full((h, w, 3), 70, np.uint8)
        a = 2 * np.pi * i / n
        x = int((w - hand.shape[1]) / 2 + 0.04 * w * np.cos(a))
        y = int((h - hand.shape[0]) / 2 + 0.04 * h * np.sin(a))
        f[y:y + hand.shape[0], x:x + hand.shape[1]] = hand
        out.append(f)
    return out


def landmarker(num_hands):
    return vision.HandLandmarker.create_from_options(vision.HandLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=MODEL), running_mode=vision.RunningMode.VIDEO,
        num_hands=num_hands, min_hand_detection_confidence=0.6, min_tracking_confidence=0.5))


def tracker():
    """What the app uses: HandTracker (2-hand + 1-hand model) if this version has it."""
    return hm.HandTracker(landmarker) if hasattr(hm, "HandTracker") else landmarker(2)


def detect(lmk, img, ts, hand):
    if hasattr(lmk, "find"):
        return lmk.find(img, ts, hand)
    res = lmk.detect_for_video(img, ts)
    return next((res.hand_landmarks[k] for k, hd in enumerate(res.handedness)
                 if hand is None or hd[0].category_name == hand), None)


def which_hand(fr):
    """Right or Left: how the model sees the hand in these frames once mirrored like the app does."""
    lmk = vision.HandLandmarker.create_from_options(vision.HandLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=MODEL), num_hands=1))
    rgb = cv2.cvtColor(cv2.flip(fr[0], 1), cv2.COLOR_BGR2RGB)
    res = lmk.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb))
    lmk.close()
    return res.handedness[0][0].category_name if res.handedness else "Right"


def stages(fr, num_hands, reps=150, hand=None):
    """Per-stage milliseconds of the tracking loop body (median over reps frames).
    num_hands 0 = the app's own tracker."""
    lmk = tracker() if num_hands == 0 else landmarker(num_hands)
    gm = hm.GestureMouse(1920, 1080)
    t = {k: [] for k in ("flip", "cvtColor", "mp.Image", "model", "gestures",
                         "preview (app window)", "total (no preview)")}
    found = 0
    ts = 0
    for i in range(reps):
        f = fr[i % len(fr)]
        t0 = time.perf_counter()
        m = cv2.flip(f, 1)
        t1 = time.perf_counter()
        rgb = cv2.cvtColor(m, cv2.COLOR_BGR2RGB)
        t2 = time.perf_counter()
        img = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
        t3 = time.perf_counter()
        ts += 33
        lm = detect(lmk, img, ts, hand)
        t4 = time.perf_counter()
        if lm:
            found += 1
            gm.update(lm, ts / 1000)
        else:
            gm.lost(ts / 1000)
        t5 = t6 = time.perf_counter()
        if hasattr(hm, "preview_picture"):
            hm.preview_picture(m, lm, gm, 30.0)
        else:
            h, w = m.shape[:2]
            view = m.copy()
            hm.draw(view, lm, gm.state, False, None, 30.0, None, gm.SCROLL_DEADZONE, label=False,
                    edge=gm.EDGE, gliding=gm.gliding)
            view = cv2.resize(view, (400, int(400 * h / w)), interpolation=cv2.INTER_AREA)
            cv2.cvtColor(view, cv2.COLOR_BGR2RGB)
        t7 = time.perf_counter()
        if i < 10:
            continue  # warm-up
        for k, v in (("flip", t1 - t0), ("cvtColor", t2 - t1), ("mp.Image", t3 - t2), ("model", t4 - t3),
                     ("gestures", t5 - t4), ("preview (app window)", t7 - t6),
                     ("total (no preview)", t5 - t0)):
            t[k].append(v * 1000)
    lmk.close()
    return {k: float(np.median(v)) for k, v in t.items()}, found / reps


class FakeCamera:
    """cv2.VideoCapture stand-in that delivers frames at a fixed rate."""

    def __init__(self, fr, fps):
        self.fr, self.dt, self.i, self.next = fr, 1.0 / fps, 0, time.monotonic()

    def isOpened(self):
        return True

    def grab(self):
        self.next += self.dt
        time.sleep(max(0.0, self.next - time.monotonic()))
        self.i += 1
        return True

    def read(self):
        self.grab()
        return True, self.fr[self.i % len(self.fr)]

    def release(self):
        pass


def loop_cpu(fr, seconds, publish=False, fps=30, settle=0.0, hand="Right"):
    """CPU use (% of one core) of the real run_tracker loop fed at `fps`."""
    lmk = tracker()
    if not hasattr(lmk, "find"):  # older app versions picked the hand inside run_tracker
        lmk = types.SimpleNamespace(detect_for_video=lmk.detect_for_video, close=lmk.close)
    gm = hm.GestureMouse(1920, 1080)
    state = hm.AppState(show_preview=False, hand=hand)
    state.publish = publish
    args = types.SimpleNamespace(camera=0)
    th = threading.Thread(target=hm.run_tracker, args=(args, state, gm, FakeCamera(fr, fps), lmk, True), daemon=True)
    th.start()
    time.sleep(1.0 + settle)  # model warm-up (+ time to fall idle)
    c0, w0 = time.process_time(), time.monotonic()
    ms = []
    while time.monotonic() - w0 < seconds:
        time.sleep(0.1)
        if getattr(state, "lag_ms", None):
            ms.append(state.lag_ms)
    cpu = (time.process_time() - c0) / (time.monotonic() - w0) * 100
    state.quit = True
    th.join(timeout=3)
    lmk.close()
    return cpu, state.fps, (float(np.median(ms)) if ms else None)


def step_lag(min_cutoff, beta, size, fps=60):
    """Frames until the filtered position covers 50% / 90% of a sudden hand move of `size`
    pixels (the filters work in screen pixels: hand position x 1920)."""
    f = hm.OneEuro(min_cutoff, beta)
    res, t = {}, 0.0
    for i in range(20):
        f(0.0, t)
        t += 1 / fps
    for i in range(1, 400):
        y = f(size, t)
        t += 1 / fps
        for q in (0.5, 0.9):
            if q not in res and y >= size * q:
                res[q] = i
    return res


def ramp_lag(min_cutoff, beta, speed, fps=60):
    """How far (in frames) the filtered position trails a hand moving at `speed` px/s."""
    f = hm.OneEuro(min_cutoff, beta)
    t, y = 0.0, 0.0
    for i in range(240):
        y = f(speed * t, t)
        t += 1 / fps
    return (speed * (t - 1 / fps) - y) / (speed / fps)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", help="photo of a right hand, palm towards the camera")
    ap.add_argument("--seconds", type=float, default=6)
    ap.add_argument("--app", help="folder with the hand_mouse.py to benchmark (default: this repo)")
    a = ap.parse_args()
    photo = hand_photo(a.image)
    print(f"cv2 {cv2.__version__}, mediapipe {mp.__version__}, {os.cpu_count()} CPUs, cv2 threads "
          f"{cv2.getNumThreads()}")

    print("\n1. per-stage ms per frame (median)")
    for w, h in ((640, 480), (1280, 720)):
        fr = frames(photo, w, h)
        hand = which_hand(fr)
        for n in (2, 1, 0):
            r, hit = stages(fr, n, hand=hand)
            name = f"num_hands={n}" if n else "the app's tracker"
            print(f"  {w}x{h} {name} ({hand} hand found in {hit:.0%} of frames)")
            for k, v in r.items():
                print(f"    {k:22s} {v:6.2f}")
        r, _ = stages([np.full((h, w, 3), 70, np.uint8)], 2)
        print(f"  {w}x{h} no hand in view: model {r['model']:.2f} ms, total {r['total (no preview)']:.2f} ms")

    print("\n2. tracking loop CPU at a 30 fps camera (% of one core; fps; frame-arrival-to-mouse ms)")
    fr = frames(photo, 640, 480)
    hand = which_hand(fr)
    empty = [np.full((480, 640, 3), 70, np.uint8)]
    for name, kw in (("hand in view", dict(fr=fr, hand=hand)),
                     ("hand + app preview", dict(fr=fr, publish=True, hand=hand)),
                     ("no hand, first seconds", dict(fr=empty, seconds=min(a.seconds, 1.5))),
                     ("no hand for a while (idle)", dict(fr=empty, settle=getattr(hm, "IDLE_AFTER", 0) + 0.5))):
        cpu, fps, ms = loop_cpu(**dict(dict(seconds=a.seconds), **kw))
        print(f"  {name:28s} CPU {cpu:5.1f}%   {fps:4.1f} fps   " + (f"{ms:.1f} ms" if ms else ""))

    print("\n3. One Euro smoothing lag at 60 fps, in frames (screen-pixel units, 1920 wide)")
    print("   step: frames to 50%/90% of a sudden move; ramp: frames behind a steady move")
    for name, p in (("normal (1.2, 0.02)", (1.2, 0.02)), ("game (2.5, 0.05)", (2.5, 0.05))):
        st = "  ".join(f"{px}px {r.get(0.5)}/{r.get(0.9)}" for px in (5, 40, 200) for r in [step_lag(*p, px)])
        rp = "  ".join(f"{v}px/s {ramp_lag(*p, v):.1f}" for v in (100, 500, 2000))
        print(f"  {name:20s} step {st}   ramp {rp}")

if __name__ == "__main__":
    main()
