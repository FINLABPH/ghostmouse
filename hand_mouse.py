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
import subprocess
import sys
import tempfile
import time
import urllib.request

import cv2
import mediapipe as mp
from mediapipe.tasks.python import BaseOptions, vision

try:  # pynput connects to the display at import time (fails on Linux without X / on Wayland)
    from pynput.mouse import Button, Controller
    _PYNPUT_ERROR = None
except Exception as e:  # noqa: BLE001 - reported nicely in main()
    Button = Controller = None
    _PYNPUT_ERROR = e

APP_NAME = "Ghost Mouse"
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


# ---------------------------------------------------------------- platform helpers
def _has_console():
    try:
        return sys.stderr is not None and sys.stderr.isatty()
    except Exception:
        return False


def notify(msg, title=APP_NAME):
    """Print msg, and also show it in a dialog when there is probably no terminal to read it
    (packaged macOS .app, double-clicked Windows/Linux executable)."""
    try:
        print(msg, file=sys.stderr)
    except Exception:
        pass
    # A double-clicked Windows console exe closes its window as soon as we exit, so the
    # packaged apps always show a dialog.
    if _has_console() and not (getattr(sys, "frozen", False) and sys.platform in ("win32", "darwin")):
        return
    try:
        if sys.platform == "darwin":
            subprocess.run(
                ["osascript", "-e", "on run argv",
                 "-e", "display dialog (item 1 of argv) with title (item 2 of argv) "
                       "buttons {\"OK\"} default button 1 with icon caution",
                 "-e", "end run", msg, title],
                check=False, timeout=600)
        elif sys.platform == "win32":
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, msg, title, 0x30)  # MB_ICONWARNING
        else:
            import tkinter
            from tkinter import messagebox
            root = tkinter.Tk()
            root.withdraw()
            messagebox.showwarning(title, msg)
            root.destroy()
    except Exception:
        pass


def fatal(msg):
    notify(msg)
    sys.exit(1)


def ensure_model():
    if os.path.exists(MODEL_PATH):
        return
    print("Downloading hand model (~8 MB)...")
    # Download to a temp file first so an interrupted download can't leave a corrupt model behind.
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(MODEL_PATH), suffix=".part")
    os.close(fd)
    try:
        urllib.request.urlretrieve(MODEL_URL, tmp)
        os.replace(tmp, MODEL_PATH)
    except Exception as e:
        try:
            os.remove(tmp)
        except OSError:
            pass
        fatal(f"Could not download the hand model:\n{e}\n\nCheck your internet connection and try again.")


def set_dpi_aware():
    """Windows: make screen size and cursor coordinates use real pixels under display scaling.
    Must run before any window (tkinter, OpenCV) is created."""
    if sys.platform != "win32":
        return
    import ctypes
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # per-monitor aware (Win 8.1+)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()  # Vista / 7 fallback
        except Exception:
            pass


def screen_size():
    """Size of the coordinate space pynput moves the cursor in (primary display)."""
    try:
        if sys.platform == "win32":
            import ctypes
            u = ctypes.windll.user32
            w, h = u.GetSystemMetrics(0), u.GetSystemMetrics(1)
        elif sys.platform == "darwin":
            # Quartz ships with pynput on macOS; avoids starting Tk next to OpenCV's Cocoa window.
            import Quartz
            b = Quartz.CGDisplayBounds(Quartz.CGMainDisplayID())
            w, h = int(b.size.width), int(b.size.height)
        else:
            from Xlib import display  # python-xlib ships with pynput on Linux
            d = display.Display()
            scr = d.screen()
            w, h = scr.width_in_pixels, scr.height_in_pixels
            d.close()
        if w > 0 and h > 0:
            return w, h
    except Exception:
        pass
    try:
        import tkinter
        root = tkinter.Tk()
        root.withdraw()
        w, h = root.winfo_screenwidth(), root.winfo_screenheight()
        root.destroy()
        return w, h
    except Exception as e:
        fatal(f"Could not read the screen size: {e}")


def check_macos_accessibility():
    """Without Accessibility permission macOS silently ignores synthetic mouse events."""
    if sys.platform != "darwin":
        return
    try:
        import ctypes
        lib = ctypes.cdll.LoadLibrary(
            "/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
        lib.AXIsProcessTrusted.restype = ctypes.c_bool
        trusted = lib.AXIsProcessTrusted()
    except Exception:
        return
    if not trusted:
        notify("Ghost Mouse needs Accessibility permission to move the mouse.\n\n"
               "Open System Settings > Privacy & Security > Accessibility, enable this app "
               "(or your Terminal when running from source), then restart it.")


def open_camera(index, tries):
    for i in range(tries):
        cap = cv2.VideoCapture(index)
        if cap.isOpened():
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
            return cap
        cap.release()
        if i + 1 < tries:
            time.sleep(1.0)  # e.g. macOS camera-permission prompt still open on first launch
    return None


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
    CONFIRM = 2        # frames a fist / scroll / right-pinch pose must persist before it acts
    LOST_GRACE = 0.3   # seconds a lost hand keeps its state (a dropped frame shouldn't end a drag)

    def __init__(self, screen_w, screen_h, margin=0.18, scroll_speed=25):
        self.mouse = Controller()
        self.sw, self.sh = screen_w, screen_h
        self.margin = min(max(margin, 0.0), 0.45)
        self.scroll_speed = scroll_speed
        self.aspect = 1.0  # camera width / height, so distances aren't squashed sideways
        self.fx, self.fy = OneEuro(), OneEuro()
        self.left_down = False
        self.left_since = 0.0
        self.right_pinched = False
        self.right_count = 0
        self.pose, self.pose_count = None, 0
        self.scroll_ref = None
        self.offx = self.offy = 0.0  # shift added by the fist "clutch"
        self.resume = False          # re-anchor the cursor on the next move
        self.last_seen = None
        self.state = "no hand"

    def release_all(self):
        if self.left_down:
            self.mouse.release(Button.left)
            self.left_down = False
        self.right_pinched = False
        self.right_count = 0
        self.pose, self.pose_count = None, 0
        self.scroll_ref = None
        self.fx.reset()
        self.fy.reset()

    def lost(self, now):
        """Call on frames where the hand isn't detected."""
        if self.last_seen is not None and now - self.last_seen <= self.LOST_GRACE:
            return  # brief tracking dropout: keep buttons and state as they are
        self.release_all()
        self.state = "no hand"

    def _dist(self, a, b):
        return math.hypot((a.x - b.x) * self.aspect, a.y - b.y)

    def _to_screen(self, x, y):
        m = self.margin
        # A smaller box in the middle of the camera view maps to the whole screen,
        # so you can reach the edges without your hand leaving the frame.
        nx = min(max((x - m) / (1 - 2 * m), 0.0), 1.0)
        ny = min(max((y - m) / (1 - 2 * m), 0.0), 1.0)
        return nx * (self.sw - 1), ny * (self.sh - 1)

    def _release_left(self):
        if self.left_down:
            self.mouse.release(Button.left)
            self.left_down = False

    def update(self, lm, now):
        self.last_seen = now
        d = self._dist
        size = d(lm[WRIST], lm[MIDDLE_MCP]) or 1e-6
        pinch_l = d(lm[THUMB_TIP], lm[INDEX_TIP]) / size
        pinch_r = d(lm[THUMB_TIP], lm[MIDDLE_TIP]) / size

        def extended(tip, pip):  # finger is straight if its tip is farther from the wrist
            return d(lm[tip], lm[WRIST]) > d(lm[pip], lm[WRIST]) * 1.1

        idx = extended(INDEX_TIP, INDEX_PIP)
        mid = extended(MIDDLE_TIP, MIDDLE_PIP)
        ring = extended(RING_TIP, RING_PIP)
        pinky = extended(PINKY_TIP, PINKY_PIP)

        # Track the knuckles rather than a fingertip: they barely move when you pinch.
        ax = (lm[INDEX_MCP].x + lm[MIDDLE_MCP].x) / 2
        ay = (lm[INDEX_MCP].y + lm[MIDDLE_MCP].y) / 2

        # --- classify the hand pose
        curled = not (idx or mid or ring or pinky)
        if self.left_down:
            # mid-drag: only a clearly opened pinch may turn into a fist
            is_fist = curled and pinch_l > self.PINCH_OFF
        else:
            # In a fist the thumb often rests near the curled index tip; it only counts as a
            # pinch if the index tip reaches out past its knuckle towards the thumb.
            reaching = d(lm[INDEX_TIP], lm[WRIST]) > d(lm[INDEX_MCP], lm[WRIST])
            is_fist = curled and not (pinch_l <= self.PINCH_OFF and reaching)
        if is_fist:
            pose = "fist"
        elif idx and mid and not ring and not pinky and not self.left_down and pinch_l > self.PINCH_OFF:
            pose = "scroll"
        else:
            pose = "hand"
        if pose == self.pose:
            self.pose_count += 1
        else:
            self.pose, self.pose_count = pose, 1
        if pose != "hand" and self.pose_count < self.CONFIRM:
            return  # not confirmed yet (could be a one-frame misdetection): change nothing

        # --- fist: clutch (cursor frozen)
        if pose == "fist":
            self._release_left()
            self.right_pinched, self.right_count = False, 0
            self.fx.reset()
            self.fy.reset()
            self.scroll_ref = None
            self.resume = True
            self.state = "clutch (fist)"
            return

        # --- scroll: index + middle up, ring + pinky down, no pinch
        if pose == "scroll":
            if self.scroll_ref is None:
                self.scroll_ref = ay
            # one scroll step per (1 / scroll_speed) of frame height moved
            steps = int((self.scroll_ref - ay) * self.scroll_speed)
            if steps:
                self.mouse.scroll(0, steps)
                self.scroll_ref -= steps / self.scroll_speed
            self.right_pinched, self.right_count = False, 0
            self.fx.reset()
            self.fy.reset()
            self.resume = True
            self.state = "scroll"
            return
        self.scroll_ref = None

        # --- left click / drag (thumb + index). Not while a right pinch is held, and only if
        # the thumb is nearer the index than the middle finger.
        if (not self.left_down and not self.right_pinched
                and pinch_l < self.PINCH_ON and pinch_l < pinch_r):
            self.mouse.press(Button.left)
            self.left_down = True
            self.left_since = now
        elif self.left_down and pinch_l > self.PINCH_OFF:
            self._release_left()

        # --- right click (thumb + middle), only when not left-pinching. The thumb must be
        # clearly nearer the middle tip than the index tip for a couple of frames, so closing
        # a left pinch (which passes the middle finger) doesn't right-click by accident.
        if not self.left_down:
            if not self.right_pinched:
                if pinch_r < self.PINCH_ON and pinch_r < 0.8 * pinch_l:
                    self.right_count += 1
                    if self.right_count >= self.CONFIRM:
                        self.mouse.click(Button.right)
                        self.right_pinched = True
                else:
                    self.right_count = 0
            elif pinch_r > self.PINCH_OFF:
                self.right_pinched, self.right_count = False, 0

        # --- cursor movement
        sx, sy = self._to_screen(ax, ay)
        if self.resume:  # continue from where the cursor stopped instead of jumping
            try:
                cx, cy = self.mouse.position
                self.offx, self.offy = cx - sx, cy - sy
            except Exception:
                pass
            self.resume = False
        sx = min(max(sx + self.offx, 0), self.sw - 1)
        sy = min(max(sy + self.offy, 0), self.sh - 1)
        sx, sy = self.fx(sx, now), self.fy(sy, now)
        frozen = self.left_down and now - self.left_since < self.CLICK_FREEZE
        if not frozen and not self.right_pinched and self.right_count == 0:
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
WINDOW = "Hand Mouse"


def main():
    ap = argparse.ArgumentParser(description="Control the mouse with your hand.")
    ap.add_argument("--camera", type=int, default=0, help="webcam index (default 0)")
    ap.add_argument("--hand", choices=["Right", "Left"], default="Right", help="hand to track")
    ap.add_argument("--margin", type=float, default=0.18,
                    help="unused border of the camera view, 0-0.4 (bigger = less hand movement)")
    ap.add_argument("--scroll-speed", type=int, default=25)
    ap.add_argument("--no-preview", action="store_true", help="hide the camera window (Ctrl+C to quit)")
    # parse_known_args: macOS may pass extra args (e.g. -psn_0_12345) to a double-clicked .app
    args, _ = ap.parse_known_args()

    set_dpi_aware()
    if _PYNPUT_ERROR is not None:
        hint = ("\n\nOn Linux this needs an X11 session (Wayland is not supported)."
                if sys.platform.startswith("linux") else "")
        fatal(f"Cannot control the mouse on this system:\n{_PYNPUT_ERROR}{hint}")

    ensure_model()
    sw, sh = screen_size()
    gm = GestureMouse(sw, sh, args.margin, args.scroll_speed)
    check_macos_accessibility()

    # macOS shows the camera-permission prompt on first use; keep retrying while it's open.
    cap = open_camera(args.camera, tries=15 if sys.platform == "darwin" else 2)
    if cap is None:
        extra = ("\n\nAllow camera access in System Settings > Privacy & Security > Camera, "
                 "then start the app again." if sys.platform == "darwin" else "")
        fatal(f"Could not open camera {args.camera}. Is another app using it? "
              f"Try --camera {args.camera + 1}.{extra}")

    landmarker = vision.HandLandmarker.create_from_options(vision.HandLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=MODEL_PATH),
        running_mode=vision.RunningMode.VIDEO,
        num_hands=2,  # detect both, so the left hand can't be mistaken for the right
        min_hand_detection_confidence=0.6,
        min_tracking_confidence=0.5,
    ))

    print(f"Screen {sw}x{sh}. Tracking your {args.hand.lower()} hand. p = pause, q = quit.")
    paused, last_ts, fps, t_prev = False, 0, 0.0, time.monotonic()
    fail_since = None
    window_shown = close_check = False
    try:
        while True:
            ok, frame = cap.read()
            now = time.monotonic()
            if not ok or frame is None:
                # Cameras sometimes drop a frame (or need a moment to start); only give up
                # if they stay silent.
                gm.lost(now)
                if fail_since is None:
                    fail_since = now
                elif now - fail_since > 3.0:
                    notify("The camera stopped sending pictures.")
                    break
                if not args.no_preview and window_shown:
                    cv2.waitKey(30)
                else:
                    time.sleep(0.03)
                continue
            fail_since = None

            frame = cv2.flip(frame, 1)  # mirror view; MediaPipe expects this for handedness
            h, w = frame.shape[:2]
            gm.aspect = w / h
            ts = max(int(now * 1000), last_ts + 1)  # must strictly increase for VIDEO mode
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
                gm.lost(now)

            fps = 0.9 * fps + 0.1 / max(now - t_prev, 1e-3)
            t_prev = now

            if not args.no_preview:
                draw(frame, lm, gm.state, paused, gm.margin, fps)
                cv2.imshow(WINDOW, frame)
                window_shown = True
                key = cv2.waitKey(1) & 0xFF
                if key in (ord("q"), 27):
                    break
                if key == ord("p"):
                    paused = not paused
                    if not paused:
                        gm.resume = True  # don't jump if the real mouse was used meanwhile
                # Closing the preview window quits (else imshow would just reopen it). Only
                # trusted once the backend has reported the window as visible at least once.
                try:
                    visible = cv2.getWindowProperty(WINDOW, cv2.WND_PROP_VISIBLE)
                except cv2.error:
                    visible = 0 if close_check else -1
                if visible >= 1:
                    close_check = True
                elif close_check:
                    break
    except KeyboardInterrupt:
        pass
    finally:
        gm.release_all()
        cap.release()
        cv2.destroyAllWindows()
        landmarker.close()


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except KeyboardInterrupt:
        pass
    except Exception as e:  # show crashes in the packaged apps, which have no console
        import traceback
        traceback.print_exc()
        notify(f"Ghost Mouse stopped because of an error:\n{type(e).__name__}: {e}")
        sys.exit(1)
