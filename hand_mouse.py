"""
Hand Mouse - control your mouse cursor with your right hand via webcam.

Gestures (right hand, palm facing the camera):
  Open hand, move it ......... moves the cursor
  Thumb + index pinch ........ left click (hold the pinch to drag)
  Thumb + middle pinch ....... right click
  Index + middle up only ..... scroll mode (move hand up/down to scroll)
  Fist ....................... "clutch": cursor freezes so you can re-center your hand

Keys (in the preview window):  p = pause/resume,  q or Esc = quit
"""

import argparse
import math
import os
import sys
import time
import urllib.request

import cv2
import mediapipe as mp
from mediapipe.tasks.python import BaseOptions, vision
from pynput.mouse import Button, Controller

MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/hand_landmarker/"
    "hand_landmarker/float16/latest/hand_landmarker.task"
)
_BUNDLED = os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__))),
                        "hand_landmarker.task")
# Use the model shipped inside the app if present, else download it next to the user's home.
MODEL_PATH = _BUNDLED if os.path.exists(_BUNDLED) else os.path.join(
    os.path.expanduser("~"), ".hand_mouse_model.task")

# Landmark indices (MediaPipe hand model)
WRIST, THUMB_TIP = 0, 4
INDEX_MCP, INDEX_PIP, INDEX_TIP = 5, 6, 8
MIDDLE_MCP, MIDDLE_PIP, MIDDLE_TIP = 9, 10, 12
RING_PIP, RING_TIP = 14, 16
PINKY_PIP, PINKY_TIP = 18, 20


# ---------------------------------------------------------------- helpers
def ensure_model():
    if not os.path.exists(MODEL_PATH):
        print("Downloading hand model (~8 MB)...")
        urllib.request.urlretrieve(MODEL_URL, MODEL_PATH)


def screen_size():
    if sys.platform == "win32":  # avoid wrong sizes with display scaling
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            pass
    import tkinter
    root = tkinter.Tk()
    root.withdraw()
    w, h = root.winfo_screenwidth(), root.winfo_screenheight()
    root.destroy()
    return w, h


def dist(a, b):
    return math.hypot(a.x - b.x, a.y - b.y)


class OneEuro:
    """One Euro filter: smooth when the hand is still, responsive when it moves fast."""

    def __init__(self, min_cutoff=1.2, beta=0.02, d_cutoff=1.0):
        self.min_cutoff, self.beta, self.d_cutoff = min_cutoff, beta, d_cutoff
        self.x = self.dx = self.t = None

    @staticmethod
    def _alpha(cutoff, dt):
        tau = 1.0 / (2 * math.pi * cutoff)
        return 1.0 / (1.0 + tau / dt)

    def __call__(self, x, t):
        if self.t is None:
            self.x, self.dx, self.t = x, 0.0, t
            return x
        dt = max(t - self.t, 1e-3)
        dx = (x - self.x) / dt
        a_d = self._alpha(self.d_cutoff, dt)
        self.dx = a_d * dx + (1 - a_d) * self.dx
        cutoff = self.min_cutoff + self.beta * abs(self.dx)
        a = self._alpha(cutoff, dt)
        self.x = a * x + (1 - a) * self.x
        self.t = t
        return self.x

    def reset(self):
        self.x = self.dx = self.t = None


# ---------------------------------------------------------------- gestures
class GestureMouse:
    PINCH_ON = 0.28    # pinch distance / hand size to start a pinch
    PINCH_OFF = 0.40   # ...and to end it (hysteresis prevents flicker)
    CLICK_FREEZE = 0.18  # seconds the cursor is held still after a pinch starts

    def __init__(self, screen_w, screen_h, margin=0.18, scroll_speed=25):
        self.mouse = Controller()
        self.sw, self.sh = screen_w, screen_h
        self.margin = margin
        self.scroll_speed = scroll_speed
        self.fx, self.fy = OneEuro(), OneEuro()
        self.left_down = False
        self.left_since = 0.0
        self.right_pinched = False
        self.scroll_ref = None
        self.offx = self.offy = 0.0  # shift added by the fist "clutch"
        self.resume = False          # re-anchor the cursor on the next move
        self.state = "no hand"

    def release_all(self):
        if self.left_down:
            self.mouse.release(Button.left)
            self.left_down = False
        self.right_pinched = False
        self.scroll_ref = None
        self.fx.reset()
        self.fy.reset()

    def _to_screen(self, x, y):
        m = self.margin
        # A smaller box in the middle of the camera view maps to the whole screen,
        # so you can reach the edges without your hand leaving the frame.
        nx = min(max((x - m) / (1 - 2 * m), 0.0), 1.0)
        ny = min(max((y - m) / (1 - 2 * m), 0.0), 1.0)
        return nx * (self.sw - 1), ny * (self.sh - 1)

    def update(self, lm, now):
        size = dist(lm[WRIST], lm[MIDDLE_MCP]) or 1e-6
        pinch_l = dist(lm[THUMB_TIP], lm[INDEX_TIP]) / size
        pinch_r = dist(lm[THUMB_TIP], lm[MIDDLE_TIP]) / size

        def extended(tip, pip):  # finger is straight if its tip is farther from the wrist
            return dist(lm[tip], lm[WRIST]) > dist(lm[pip], lm[WRIST]) * 1.1

        idx = extended(INDEX_TIP, INDEX_PIP)
        mid = extended(MIDDLE_TIP, MIDDLE_PIP)
        ring = extended(RING_TIP, RING_PIP)
        pinky = extended(PINKY_TIP, PINKY_PIP)

        # Track the knuckles rather than a fingertip: they barely move when you pinch.
        ax = (lm[INDEX_MCP].x + lm[MIDDLE_MCP].x) / 2
        ay = (lm[INDEX_MCP].y + lm[MIDDLE_MCP].y) / 2

        # --- fist: clutch (cursor frozen)
        if not (idx or mid or ring or pinky) and pinch_l > self.PINCH_OFF:
            if self.left_down:
                self.mouse.release(Button.left)
                self.left_down = False
            self.fx.reset()
            self.fy.reset()
            self.scroll_ref = None
            self.resume = True
            self.state = "clutch (fist)"
            return

        # --- scroll: index + middle up, ring + pinky down, no pinch
        if idx and mid and not ring and not pinky and not self.left_down and pinch_l > self.PINCH_OFF:
            if self.scroll_ref is None:
                self.scroll_ref = ay
            # one scroll step per (1 / scroll_speed) of frame height moved
            steps = int((self.scroll_ref - ay) * self.scroll_speed)
            if steps:
                self.mouse.scroll(0, steps)
                self.scroll_ref -= steps / self.scroll_speed
            self.fx.reset()
            self.fy.reset()
            self.resume = True
            self.state = "scroll"
            return
        self.scroll_ref = None

        # --- left click / drag (thumb + index)
        if not self.left_down and pinch_l < self.PINCH_ON:
            self.mouse.press(Button.left)
            self.left_down = True
            self.left_since = now
        elif self.left_down and pinch_l > self.PINCH_OFF:
            self.mouse.release(Button.left)
            self.left_down = False

        # --- right click (thumb + middle), only when not already left-pinching
        if not self.left_down:
            if not self.right_pinched and pinch_r < self.PINCH_ON:
                self.mouse.click(Button.right)
                self.right_pinched = True
            elif self.right_pinched and pinch_r > self.PINCH_OFF:
                self.right_pinched = False

        # --- cursor movement
        sx, sy = self._to_screen(ax, ay)
        if self.resume:  # continue from where the cursor stopped instead of jumping
            cx, cy = self.mouse.position
            self.offx, self.offy = cx - sx, cy - sy
            self.resume = False
        sx = min(max(sx + self.offx, 0), self.sw - 1)
        sy = min(max(sy + self.offy, 0), self.sh - 1)
        sx, sy = self.fx(sx, now), self.fy(sy, now)
        frozen = self.left_down and now - self.left_since < self.CLICK_FREEZE
        if not frozen and not self.right_pinched:
            self.mouse.position = (int(sx), int(sy))

        if self.left_down:
            self.state = "click" if frozen else "drag"
        elif self.right_pinched:
            self.state = "right click"
        else:
            self.state = "move"


# ---------------------------------------------------------------- drawing
CONNECTIONS = [(c.start, c.end) for c in vision.HandLandmarksConnections.HAND_CONNECTIONS]


def draw(frame, lm, state, paused, margin, fps):
    h, w = frame.shape[:2]
    cv2.rectangle(frame, (int(margin * w), int(margin * h)),
                  (int((1 - margin) * w), int((1 - margin) * h)), (90, 90, 90), 1)
    if lm:
        pts = [(int(p.x * w), int(p.y * h)) for p in lm]
        for a, b in CONNECTIONS:
            cv2.line(frame, pts[a], pts[b], (0, 200, 0), 2)
        for p in pts:
            cv2.circle(frame, p, 3, (0, 0, 255), -1)
    label = "PAUSED (p)" if paused else state
    cv2.putText(frame, label, (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.8,
                (0, 165, 255) if paused else (255, 255, 255), 2)
    cv2.putText(frame, f"{fps:.0f} fps", (w - 90, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (200, 200, 200), 1)


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description="Control the mouse with your hand.")
    ap.add_argument("--camera", type=int, default=0, help="webcam index (default 0)")
    ap.add_argument("--hand", choices=["Right", "Left"], default="Right", help="hand to track")
    ap.add_argument("--margin", type=float, default=0.18,
                    help="unused border of the camera view, 0-0.4 (bigger = less hand movement)")
    ap.add_argument("--scroll-speed", type=int, default=25)
    ap.add_argument("--no-preview", action="store_true", help="hide the camera window (Ctrl+C to quit)")
    args = ap.parse_args()

    ensure_model()
    sw, sh = screen_size()
    gm = GestureMouse(sw, sh, args.margin, args.scroll_speed)

    landmarker = vision.HandLandmarker.create_from_options(vision.HandLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=MODEL_PATH),
        running_mode=vision.RunningMode.VIDEO,
        num_hands=2,  # detect both, so the left hand can't be mistaken for the right
        min_hand_detection_confidence=0.6,
        min_tracking_confidence=0.5,
    ))

    cap = cv2.VideoCapture(args.camera)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
    if not cap.isOpened():
        sys.exit(f"Could not open camera {args.camera}. Try --camera 1.")

    print(f"Screen {sw}x{sh}. Tracking your {args.hand.lower()} hand. p = pause, q = quit.")
    paused, last_ts, fps, t_prev = False, 0, 0.0, time.time()
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            frame = cv2.flip(frame, 1)  # mirror view; MediaPipe expects this for handedness
            now = time.time()
            ts = max(int(now * 1000), last_ts + 1)
            last_ts = ts

            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            result = landmarker.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), ts)

            lm = None
            for i, handed in enumerate(result.handedness):
                if handed[0].category_name == args.hand:
                    lm = result.hand_landmarks[i]
                    break

            if paused:
                gm.release_all()
            elif lm:
                gm.update(lm, now)
            else:
                gm.release_all()
                gm.state = "no hand"

            fps = 0.9 * fps + 0.1 / max(now - t_prev, 1e-3)
            t_prev = now

            if not args.no_preview:
                draw(frame, lm, gm.state, paused, args.margin, fps)
                cv2.imshow("Hand Mouse", frame)
                key = cv2.waitKey(1) & 0xFF
                if key in (ord("q"), 27):
                    break
                if key == ord("p"):
                    paused = not paused
    except KeyboardInterrupt:
        pass
    finally:
        gm.release_all()
        cap.release()
        cv2.destroyAllWindows()
        landmarker.close()


if __name__ == "__main__":
    main()
