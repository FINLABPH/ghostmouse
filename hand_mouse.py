"""
Ghost Mouse - control your mouse cursor with your right hand via webcam.

Gestures (right hand, palm facing the camera):
  Open hand, move it ......... moves the cursor
  Thumb + index pinch ........ left click (pinch twice = double-click, hold the pinch to drag)
  Thumb + middle pinch ....... right click
  Index + middle up only ..... scroll mode (move hand up/down to scroll, left/right = sideways)
  Fist ....................... "clutch": cursor freezes so you can re-center your hand

Runs in the background with a tray icon (Windows/Linux): right-click it to pause,
show the camera, turn on "Start when computer starts", or quit.
Ctrl+Alt+H pauses/resumes from anywhere.
Use --window for the old camera-window mode (always used on macOS):
p = pause/resume, q or Esc = quit.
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
import numpy as np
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


def desktop_bounds(fallback_w, fallback_h):
    """(x, y, width, height) of the area covered by ALL monitors, in the coordinates pynput
    uses. A monitor left of / above the main one has negative coordinates."""
    try:
        if sys.platform == "win32":
            import ctypes
            u = ctypes.windll.user32
            # SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN
            x, y, w, h = (u.GetSystemMetrics(i) for i in (76, 77, 78, 79))
            if w > 0 and h > 0:
                return x, y, w, h
        elif sys.platform == "darwin":
            import Quartz
            err, ids, n = Quartz.CGGetActiveDisplayList(16, None, None)
            rects = [Quartz.CGDisplayBounds(i) for i in (ids or [])[:n]]
            if rects:
                x0 = min(r.origin.x for r in rects)
                y0 = min(r.origin.y for r in rects)
                x1 = max(r.origin.x + r.size.width for r in rects)
                y1 = max(r.origin.y + r.size.height for r in rects)
                return int(x0), int(y0), int(x1 - x0), int(y1 - y0)
        # X11: the screen already spans every monitor.
    except Exception:  # noqa: BLE001 - fall back to the main screen
        pass
    return 0, 0, fallback_w, fallback_h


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
            # Less lag: compressed frames allow 60 fps on most webcams over USB, and a
            # 1-frame buffer stops old frames piling up. Cameras ignore what they can't do.
            try:
                cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
            except Exception:  # noqa: BLE001
                pass
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
            cap.set(cv2.CAP_PROP_FPS, 60)
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            return cap
        cap.release()
        if i + 1 < tries:
            time.sleep(1.0)  # e.g. macOS camera-permission prompt still open on first launch
    return None


class FrameGrabber:
    """Reads the camera on its own thread and keeps only the newest frame, so hand tracking
    always works on what the camera sees now (not on frames queued while it was busy)."""

    def __init__(self, cap):
        import threading
        self.cap = cap
        self.cond = threading.Condition()
        self.frame, self.seq, self.stopped = None, 0, False
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        while not self.stopped:
            ok, frame = self.cap.read()
            if ok and frame is not None:
                with self.cond:
                    self.frame, self.seq = frame, self.seq + 1
                    self.cond.notify_all()
            else:
                time.sleep(0.01)

    def read(self, last_seq, timeout=0.5):
        """Wait for a frame newer than last_seq. Returns (ok, frame, seq)."""
        with self.cond:
            self.cond.wait_for(lambda: self.seq != last_seq or self.stopped, timeout)
            if self.seq == last_seq:
                return False, None, last_seq
            return True, self.frame, self.seq

    def release(self):
        self.stopped = True
        with self.cond:
            self.cond.notify_all()
        self.thread.join(timeout=1.0)
        self.cap.release()


# ---------------------------------------------------------------- raw mouse movement (games)
_xdisplay = None


def send_relative(dx, dy):
    """Move the mouse by (dx, dy) like a real mouse does. Games that read raw mouse input
    ignore cursor jumps (setting a position), but they see this."""
    global _xdisplay
    if not dx and not dy:
        return
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class MOUSEINPUT(ctypes.Structure):
            _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                        ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                        ("dwExtraInfo", ctypes.c_size_t)]

        class INPUT(ctypes.Structure):
            _fields_ = [("type", wintypes.DWORD), ("mi", MOUSEINPUT)]

        inp = INPUT(0, MOUSEINPUT(int(dx), int(dy), 0, 0x0001, 0, 0))  # INPUT_MOUSE, MOUSEEVENTF_MOVE
        ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
    elif sys.platform.startswith("linux"):
        from Xlib import X, display
        from Xlib.ext import xtest
        if _xdisplay is None:
            _xdisplay = display.Display()
        xtest.fake_input(_xdisplay, X.MotionNotify, detail=True, x=int(dx), y=int(dy))  # relative
        _xdisplay.sync()
    else:
        raise NotImplementedError


RAW_MOUSE = sys.platform == "win32" or sys.platform.startswith("linux")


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

    # Joystick scrolling: hold the peace sign above/below where you started it.
    SCROLL_DEADZONE = 0.035  # fraction of frame height you can drift without scrolling
    SCROLL_MAX = 30.0        # notches per second at full tilt (times scroll_speed)
    SCROLL_HDEADZONE = 0.06  # sideways drift allowed before it scrolls sideways (wider: hands drift)

    # Work helpers (pinch style)
    DOUBLE_TIME = 0.5     # a 2nd pinch this soon after the 1st (press to press) can be a double-click
    DOUBLE_SNAP = 0.015   # ...and if the cursor drifted less than this (main-screen widths) since,
                          # it goes back to the exact spot first, so the OS sees a double-click
    DRAG_PRECISION = 0.5  # while dragging, slow moves get this much of the normal gain (selecting text)

    # Relative movement
    BASE_GAIN = 1.6     # cursor pixels per "screen pixel" of hand motion when moving slowly
    MAX_GAIN = 6.0      # ...and when flicking fast
    REF_PALM = 0.18     # typical palm length (wrist to middle knuckle) as a fraction of the frame
    PRE_PINCH = 0.5     # finger mode: hold the cursor once the thumb comes this close (pinch units)
    GAME_GAIN = 2.5     # game mode: fixed gain (no acceleration), so aim is predictable
    TRIG_ON = 0.33      # trigger style: thumb this close to the index base = button down
    TRIG_OFF = 0.45     # ...and this far = button up
    EDGE = 0.10         # hand this close to the camera's edge keeps the cursor gliding that way
    GLIDE = 1.2         # glide speed at the very edge, in main-screen widths per second

    def __init__(self, screen_w, screen_h, margin=0.18, scroll_speed=1.0, speed=1.0, mode="relative",
                 bounds=None, pointer="hand", style="pinch", game=False):
        self.mouse = Controller()
        self.sw, self.sh = screen_w, screen_h   # main screen: sets the feel of the movement
        # area the cursor may go: all monitors (x, y, w, h); a left/upper monitor is negative
        self.bx, self.by, self.bw, self.bh = bounds or (0, 0, screen_w, screen_h)
        self.pointer = pointer  # "hand" = follow the knuckles, "finger" = follow the index tip
        self.palm = None        # smoothed palm length, so distance from the camera doesn't matter
        self.style = style      # "pinch" (thumb+finger pinches) or "trigger" (finger-gun, for games)
        self.game = False       # game mode: raw mouse movement, no acceleration, less smoothing
        self.right_down = False # trigger style holds the right button while the middle finger is up
        self.right_conf = 0
        self.rx = self.ry = 0.0 # sub-pixel remainder of raw movement
        self.margin = min(max(margin, 0.0), 0.45)
        self.scroll_speed = scroll_speed
        self.speed = speed    # cursor speed multiplier (relative mode)
        self.mode = mode      # "relative" = trackpad-like with acceleration, "absolute" = hand maps to screen
        self.cx = self.cy = None   # cursor position we are steering (floats, keeps sub-pixel motion)
        self.last_set = None       # last position we gave the OS, to notice the real mouse being used
        self.prev_h = None         # previous filtered hand position (relative mode)
        self.scroll_acc = 0.0
        self.last_t = None
        self.released_at = -1.0
        self.gliding = False
        self.set_game(game)

    def set_game(self, on):
        """Game mode: raw relative mouse movement (games that read raw input ignore cursor
        jumps), a fixed gain with no acceleration, and lighter smoothing for less lag."""
        self.game = bool(on) and RAW_MOUSE
        self.fx, self.fy = (OneEuro(2.5, 0.05), OneEuro(2.5, 0.05)) if self.game else (OneEuro(), OneEuro())
        self.prev_h = None
        self.rx = self.ry = 0.0
        self.aspect = 1.0  # camera width / height, so distances aren't squashed sideways
        self.fx, self.fy = OneEuro(), OneEuro()
        self.left_down = False
        self.left_since = 0.0
        self.right_pinched = False
        self.right_count = 0
        self.pose, self.pose_count = None, 0
        self.scroll_ref = None
        self.scroll_refx = None      # where the scroll sign started, sideways
        self.scroll_axis = None      # "v" or "h": the axis a scroll locked onto (no diagonal drift)
        self.hscroll_acc = 0.0
        self.press_pos = None        # cursor position at the last left press
        self.last_click = None       # (position, press time) of the last quick click, for double-click
        self.offx = self.offy = 0.0  # shift added by the fist "clutch"
        self.resume = False          # re-anchor the cursor on the next move
        self.last_seen = None
        self.state = "no hand"

    def release_all(self):
        if self.left_down:
            self.mouse.release(Button.left)
            self.left_down = False
        if self.right_down:
            self.mouse.release(Button.right)
            self.right_down = False
        self.right_pinched = False
        self.right_count = 0
        self.pose, self.pose_count = None, 0
        self.scroll_ref = None
        self.scroll_acc = 0.0
        self.prev_h = None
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
        return self.bx + nx * (self.bw - 1), self.by + ny * (self.bh - 1)

    def _release_left(self):
        if self.left_down:
            self.mouse.release(Button.left)
            self.left_down = False

    def update(self, lm, now):
        self.last_seen = now
        dt = min(max(now - self.last_t, 1e-3), 0.2) if self.last_t is not None else 1 / 30
        self.last_t = now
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
        if self.style == "trigger":
            self._update_trigger(lm, now, dt, size, idx, mid, ring, pinky, ax, ay)
            return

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
            self.prev_h = None
            self.resume = True
            self.state = "clutch (fist)"
            return

        # --- scroll: index + middle up, ring + pinky down, no pinch
        if pose == "scroll":
            self.right_pinched, self.right_count = False, 0
            self._scroll_joystick(ay, dt, ax)
            return
        self.scroll_ref = None

        # --- left click / drag (thumb + index). Not while a right pinch is held, and only if
        # the thumb is nearer the index than the middle finger.
        if (not self.left_down and not self.right_pinched
                and pinch_l < self.PINCH_ON and pinch_l < pinch_r):
            self._snap_double_click(now)
            self.mouse.press(Button.left)
            self.left_down = True
            self.left_since = now
        elif self.left_down and pinch_l > self.PINCH_OFF:
            self._release_left()
            self.released_at = now
            self._remember_click(now)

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
        frozen = self.left_down and now - self.left_since < self.CLICK_FREEZE
        # also hold briefly after letting go, so the fingers springing open don't nudge the
        # cursor (and a double-click lands on the same spot)
        just_released = now - self.released_at < self.CLICK_FREEZE
        hold = frozen or just_released or self.right_pinched or self.right_count > 0
        if self.pointer == "finger":
            px, py = lm[INDEX_TIP].x, lm[INDEX_TIP].y
            # the index tip moves as the thumb comes in to click: stop before that
            if not self.left_down and min(pinch_l, pinch_r) < self.PRE_PINCH:
                hold = True
        else:
            px, py = ax, ay
        # palm length (smoothed): movement is measured in palms, so sitting further from the
        # camera (smaller hand in the picture) doesn't mean moving more
        self.palm = size if self.palm is None else 0.9 * self.palm + 0.1 * size
        if self.mode == "relative" or self.game:
            self._move_relative(px, py, now, dt, hold)
        else:
            self._move_absolute(ax, ay, now, hold)

        if self.left_down:
            self.state = "click" if frozen else "drag"
        elif self.right_pinched:
            self.state = "right click"
        else:
            self.state = "move"

    def _cursor_pos(self):
        try:
            return tuple(self.mouse.position)
        except Exception:  # noqa: BLE001 - some backends can't report the position
            return None

    def _snap_double_click(self, now):
        """Called right before a left press. A second pinch soon after a click usually lands a
        few pixels off (the hand twitches as the fingers open and close), and the OS then sees
        two single clicks. If it is close enough to be meant as a double-click, put the cursor
        back on the exact spot of the first click. Works for triple-clicks too."""
        pos = self._cursor_pos()
        self.press_pos = pos
        if (self.last_click is None or pos is None or self.game or self.mode != "relative"
                or now - self.last_click[1] > self.DOUBLE_TIME):
            return
        (x0, y0), (x, y) = self.last_click[0], pos
        if (x, y) != (x0, y0) and math.hypot(x - x0, y - y0) <= self.DOUBLE_SNAP * self.sw:
            self.mouse.position = (x0, y0)
            self.cx, self.cy = float(x0), float(y0)
            self.last_set = (x0, y0)
            self.press_pos = (x0, y0)

    def _remember_click(self, now):
        """After a left release: remember a quick click (not a drag) for _snap_double_click."""
        pos, p0 = self._cursor_pos(), self.press_pos
        quick = now - self.left_since <= self.DOUBLE_TIME
        still = (pos is not None and p0 is not None
                 and math.hypot(pos[0] - p0[0], pos[1] - p0[1]) <= self.DOUBLE_SNAP * self.sw)
        self.last_click = (p0, self.left_since) if quick and still else None

    def _update_trigger(self, lm, now, dt, size, idx, mid, ring, pinky, ax, ay):
        """Finger-gun style, made for games but fine everywhere:
          point with the index finger ........ aim / move
          thumb down onto the index finger ... left button (held while down: shoot, drag)
          middle finger up too ............... right button (held: aim down sights)
          index + pinky up, tilt and hold .... scroll (switch weapons)
          fist ............................... freeze the cursor"""
        d = self._dist
        thumb = min(d(lm[THUMB_TIP], lm[INDEX_PIP]), d(lm[THUMB_TIP], lm[INDEX_MCP])) / size
        if not (idx or mid or ring or pinky):
            pose = "fist"
        elif idx and pinky and not mid and not ring:
            pose = "scroll"
        else:
            pose = "aim"
        if pose == self.pose:
            self.pose_count += 1
        else:
            self.pose, self.pose_count = pose, 1
        if pose != "aim" and self.pose_count < self.CONFIRM:
            return  # not confirmed yet (could be a one-frame misdetection)

        if pose == "fist":
            self.release_all()
            self.resume = True
            self.state = "clutch (fist)"
            return
        if pose == "scroll":
            self._release_left()
            if self.right_down:
                self.mouse.release(Button.right)
                self.right_down = False
            self._scroll_joystick(ay, dt)
            return
        self.scroll_ref = None

        # left button: thumb pressed against the side of the index finger
        if not self.left_down and thumb < self.TRIG_ON:
            self.mouse.press(Button.left)
            self.left_down, self.left_since = True, now
        elif self.left_down and thumb > self.TRIG_OFF:
            self._release_left()
            self.released_at = now
        # right button: middle finger raised next to the index (2 frames to confirm)
        want_right = idx and mid and not ring and not pinky
        self.right_conf = self.right_conf + 1 if want_right != self.right_down else 0
        if self.right_conf >= self.CONFIRM:
            (self.mouse.press if want_right else self.mouse.release)(Button.right)
            self.right_down, self.right_conf = want_right, 0

        # movement: games need the aim to keep moving while shooting, so no click hold there
        frozen = self.left_down and now - self.left_since < self.CLICK_FREEZE
        just_released = now - self.released_at < self.CLICK_FREEZE
        hold = not self.game and (frozen or just_released)
        px, py = (lm[INDEX_TIP].x, lm[INDEX_TIP].y) if self.pointer == "finger" else (ax, ay)
        self.palm = size if self.palm is None else 0.9 * self.palm + 0.1 * size
        if self.mode == "relative" or self.game:
            self._move_relative(px, py, now, dt, hold)
        else:
            self._move_absolute(ax, ay, now, hold)
        self.state = ("shoot" if self.left_down else "aim (right)" if self.right_down else "aim")

    def _scroll_joystick(self, ay, dt, ax=None):
        """Joystick: where you make the scroll sign is "neutral". Hold your hand a little
        above it to keep scrolling up, below to scroll down; further = faster. Given ax
        (pinch style), holding it to the left/right scrolls sideways. A scroll locks onto the
        axis it started on until the hand is back at neutral, so drifting sideways while
        scrolling down (or the reverse) does nothing."""
        if self.scroll_ref is None:
            self.scroll_ref, self.scroll_refx = ay, ax
            self.scroll_acc = self.hscroll_acc = 0.0
            self.scroll_axis = None
        off = self.scroll_ref - ay  # > 0: hand is higher than where it started
        mag = max(abs(off) - self.SCROLL_DEADZONE, 0.0)
        offx = (ax - self.scroll_refx) * self.aspect if ax is not None and self.scroll_refx is not None else 0.0
        magx = max(abs(offx) - self.SCROLL_HDEADZONE, 0.0)
        if self.scroll_axis is None:
            if mag > 0 or magx > 0:
                self.scroll_axis = "h" if magx > mag else "v"
        elif mag == 0 and magx == 0:
            self.scroll_axis = None  # back at neutral: free to pick an axis again
        if self.scroll_axis == "v":
            rate = self.SCROLL_MAX * self.scroll_speed * min(mag / 0.15, 1.0) ** 1.5
            self.scroll_acc += math.copysign(rate * dt, off)
        elif self.scroll_axis == "h":
            rate = self.SCROLL_MAX * self.scroll_speed * min(magx / 0.15, 1.0) ** 1.5
            self.hscroll_acc += math.copysign(rate * dt, offx)  # > 0: hand to the right
        # Windows accepts fractions of a notch (smooth); elsewhere send whole notches.
        unit = 0.1 if sys.platform == "win32" else 1.0
        steps = int(self.scroll_acc / unit) * unit
        if steps:
            self.mouse.scroll(0, steps)
            self.scroll_acc -= steps
        hsteps = int(self.hscroll_acc / unit) * unit
        if hsteps:
            self.mouse.scroll(hsteps, 0)
            self.hscroll_acc -= hsteps
        self.prev_h = None
        self.fx.reset()
        self.fy.reset()
        self.resume = True
        self.state = "scroll"

    def _sync_cursor(self):
        """Start from the real cursor position (first frame, after a pause, or if the user
        moved the physical mouse since our last move)."""
        try:
            px, py = self.mouse.position
        except Exception:
            px, py = self.sw / 2, self.sh / 2
        if (self.cx is None or self.last_set is None
                or abs(px - self.last_set[0]) > 2 or abs(py - self.last_set[1]) > 2):
            self.cx, self.cy = float(px), float(py)

    def _move_relative(self, ax, ay, now, dt, hold):
        """Trackpad-like: the cursor moves by how much the hand moves, with acceleration.
        Slow, small movements are precise; a quick flick crosses the screen. The hand can
        stay low and relaxed anywhere in view. Holding it at the edge of the camera's view
        keeps the cursor gliding that way (e.g. onto another monitor)."""
        # Filter in a pixel-like scale so the One Euro settings behave as in absolute mode.
        hx, hy = self.fx(ax * self.sw, now), self.fy(ay * self.sh, now)
        if self.prev_h is None or self.resume:
            self.prev_h = (hx, hy)
            self.resume = False
            self._sync_cursor()
            return
        dx, dy = hx - self.prev_h[0], hy - self.prev_h[1]
        self.prev_h = (hx, hy)
        if hold:
            return
        # Sitting further away makes the hand (and its movements) smaller in the picture:
        # scale up to match, within reason.
        scale = min(max(self.REF_PALM / (self.palm or self.REF_PALM), 0.6), 3.0)
        dx, dy = dx * scale, dy * scale
        # hand speed in screen-widths per second -> gain from BASE_GAIN (slow) to MAX_GAIN (fast)
        v = math.hypot(dx / self.sw, dy / self.sh) / dt
        t = min(max((v - 0.15) / 1.2, 0.0), 1.0)
        base = self.BASE_GAIN
        if self.left_down and self.style == "pinch":
            base *= self.DRAG_PRECISION  # dragging: slow moves are finer (select text); flicks aren't
        gain = self.speed * (base + (self.MAX_GAIN - base) * t * t * (3 - 2 * t))
        # Edge glide, left/right only (a relaxed, low hand often sits near the bottom edge,
        # which must not drag the cursor down).
        e, gx = self.EDGE, 0.0
        if ax < e:
            gx = -(e - ax) / e
        elif ax > 1 - e:
            gx = (ax - (1 - e)) / e
        self.gliding = gx != 0.0
        glide = self.GLIDE * self.speed * self.sw * dt
        if self.game:
            # raw counts, fixed gain; the game decides what they mean (no cursor, no clamping)
            g = self.speed * self.GAME_GAIN
            self.rx += dx * g + gx * glide
            self.ry += dy * g
            ix, iy = int(self.rx), int(self.ry)
            self.rx, self.ry = self.rx - ix, self.ry - iy
            if ix or iy:
                try:
                    send_relative(ix, iy)
                except Exception:  # noqa: BLE001 - e.g. no raw input on this system
                    self.game = False
            return
        self._sync_cursor()
        self.cx = min(max(self.cx + dx * gain + gx * glide, self.bx), self.bx + self.bw - 1)
        self.cy = min(max(self.cy + dy * gain, self.by), self.by + self.bh - 1)
        pos = (int(round(self.cx)), int(round(self.cy)))
        if pos != self.last_set:
            self.mouse.position = pos
            self.last_set = pos

    def _move_absolute(self, ax, ay, now, hold):
        sx, sy = self._to_screen(ax, ay)
        if self.resume:  # continue from where the cursor stopped instead of jumping
            try:
                cx, cy = self.mouse.position
                self.offx, self.offy = cx - sx, cy - sy
            except Exception:
                pass
            self.resume = False
        sx = min(max(sx + self.offx, self.bx), self.bx + self.bw - 1)
        sy = min(max(sy + self.offy, self.by), self.by + self.bh - 1)
        sx, sy = self.fx(sx, now), self.fy(sy, now)
        if not hold:
            self.mouse.position = (int(sx), int(sy))


# ---------------------------------------------------------------- drawing
CONNECTIONS = [(c.start, c.end) for c in vision.HandLandmarksConnections.HAND_CONNECTIONS]


def draw(frame, lm, state, paused, margin, fps, scroll_ref=None, deadzone=0.0, label=True,
         edge=0.0, gliding=False):
    h, w = frame.shape[:2]
    if edge:  # relative mode: side zones where the cursor keeps gliding (e.g. to another monitor)
        overlay = frame.copy()
        col = (255, 108, 124) if gliding else (120, 90, 90)
        cv2.rectangle(overlay, (0, 0), (int(edge * w), h), col, -1)
        cv2.rectangle(overlay, (int((1 - edge) * w), 0), (w, h), col, -1)
        cv2.addWeighted(overlay, 0.35 if gliding else 0.18, frame, 0.65 if gliding else 0.82, 0, frame)
    if margin is not None:  # absolute mode: the box that maps to the whole screen
        cv2.rectangle(frame, (int(margin * w), int(margin * h)),
                      (int((1 - margin) * w), int((1 - margin) * h)), (90, 90, 90), 1)
    if scroll_ref is not None:  # scroll joystick: neutral band; above it scrolls up, below down
        top, bot = int((scroll_ref - deadzone) * h), int((scroll_ref + deadzone) * h)
        overlay = frame.copy()
        cv2.rectangle(overlay, (0, top), (w, bot), (255, 200, 0), -1)
        cv2.addWeighted(overlay, 0.25, frame, 0.75, 0, frame)
        cv2.putText(frame, "scroll up", (10, max(top - 10, 20)), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 200, 0), 2)
        cv2.putText(frame, "scroll down", (10, min(bot + 25, h - 10)), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 200, 0), 2)
    if lm:
        pts = [(int(p.x * w), int(p.y * h)) for p in lm]
        for a, b in CONNECTIONS:
            cv2.line(frame, pts[a], pts[b], (0, 200, 0), 2)
        for p in pts:
            cv2.circle(frame, p, 3, (0, 0, 255), -1)
    if not label:  # the app window shows status and fps itself
        return
    text = "PAUSED (p)" if paused else state
    cv2.putText(frame, text, (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.8,
                (0, 165, 255) if paused else (255, 255, 255), 2)
    cv2.putText(frame, f"{fps:.0f} fps", (w - 90, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (200, 200, 200), 1)


# ---------------------------------------------------------------- single instance
_instance_lock = None  # kept alive for the life of the process


def acquire_single_instance():
    """True if no other copy of the app is running (e.g. one started at login)."""
    global _instance_lock
    if sys.platform == "win32":
        import ctypes
        _instance_lock = ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\GhostMouseSingleInstance")
        return ctypes.windll.kernel32.GetLastError() != 183  # ERROR_ALREADY_EXISTS
    import fcntl
    path = os.path.join(tempfile.gettempdir(), f"ghostmouse-{os.getuid()}.lock")
    _instance_lock = open(path, "w")
    try:
        fcntl.flock(_instance_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


# ---------------------------------------------------------------- start at login
_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_LINUX_DESKTOP = os.path.join(os.path.expanduser("~"), ".config", "autostart", "ghostmouse.desktop")
_MAC_PLIST = os.path.join(os.path.expanduser("~"), "Library", "LaunchAgents", "com.ghostmouse.app.plist")


def _launch_command():
    """Command line that starts this app the same way it was started now."""
    if getattr(sys, "frozen", False):
        return [sys.executable]
    exe = sys.executable
    if sys.platform == "win32":  # pythonw: no console window at login
        w = os.path.join(os.path.dirname(exe), "pythonw.exe")
        exe = w if os.path.exists(w) else exe
    return [exe, os.path.abspath(__file__)]


def autostart_enabled():
    try:
        if sys.platform == "win32":
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as k:
                winreg.QueryValueEx(k, "GhostMouse")
            return True
        return os.path.exists(_MAC_PLIST if sys.platform == "darwin" else _LINUX_DESKTOP)
    except OSError:
        return False


def set_autostart(on):
    cmd = _launch_command() + ["--minimized"]  # at login: start quietly in the tray
    if sys.platform == "win32":
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            if on:
                winreg.SetValueEx(k, "GhostMouse", 0, winreg.REG_SZ, subprocess.list2cmdline(cmd))
            else:
                try:
                    winreg.DeleteValue(k, "GhostMouse")
                except FileNotFoundError:
                    pass
        return
    path = _MAC_PLIST if sys.platform == "darwin" else _LINUX_DESKTOP
    if not on:
        if os.path.exists(path):
            os.remove(path)
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if sys.platform == "darwin":
        import plistlib
        with open(path, "wb") as f:
            plistlib.dump({"Label": "com.ghostmouse.app", "ProgramArguments": cmd, "RunAtLoad": True}, f)
    else:
        import shlex
        with open(path, "w") as f:
            f.write("[Desktop Entry]\nType=Application\nName=Ghost Mouse\n"
                    f"Exec={shlex.join(cmd)}\nX-GNOME-Autostart-enabled=true\n")


# ---------------------------------------------------------------- settings
SETTINGS_PATH = os.path.join(os.path.expanduser("~"), ".ghostmouse.json")
SPEEDS = {"Slow": 0.6, "Normal": 1.0, "Fast": 1.6}
SCROLL_SPEEDS = {"Slow": 0.5, "Normal": 1.0, "Fast": 2.0}


def load_settings():
    import json
    try:
        with open(SETTINGS_PATH) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def setting_number(value, table, default=1.0):
    """Settings may hold a preset name ("Fast") or a number from the slider."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return table.get(value, default)


def save_settings(**changes):
    import json
    data = load_settings()
    data.update(changes)
    try:
        with open(SETTINGS_PATH, "w") as f:
            json.dump(data, f, indent=2)
    except OSError as e:
        print(f"Could not save settings: {e}", file=sys.stderr)


# ---------------------------------------------------------------- shared state
class AppState:
    """Shared between the tracking thread, the tray menu and the global hotkey."""

    def __init__(self, show_preview, hand="Right"):
        self.paused = False
        self.show_preview = show_preview  # OpenCV camera window (--window mode only)
        self.publish = False   # the app window wants camera pictures
        self.frame = None      # latest annotated camera picture (RGB) for the app window
        self.fps = 0.0
        self.hand = hand       # "Right" or "Left"
        self.quit = False
        self.on_change = lambda: None  # set by the UI/tray to refresh their display

    def toggle_pause(self):
        self.paused = not self.paused
        self.on_change()


def start_hotkey(state):
    """Ctrl+Alt+H pauses/resumes from anywhere, even if hand control misbehaves.
    Matches the physical H key: with Ctrl held, many systems report it as a control
    character rather than "h", which pynput's GlobalHotKeys doesn't always recognise."""
    try:
        from pynput import keyboard
    except Exception as e:  # noqa: BLE001 - the app still works without it
        print(f"Global hotkey unavailable: {e}", file=sys.stderr)
        return None
    K = keyboard.Key
    ctrl = {K.ctrl, K.ctrl_l, K.ctrl_r}
    alt = {K.alt, K.alt_l, K.alt_r, getattr(K, "alt_gr", K.alt)}
    h_vk = {"win32": 0x48, "darwin": 4}.get(sys.platform, 104)
    held = set()

    def is_h(key):
        c = getattr(key, "char", None)
        if c and c.lower() in ("h", "\x08"):  # \x08 = Ctrl+H as a control character
            return True
        return getattr(key, "vk", None) == h_vk

    def on_press(key):
        if is_h(key):
            if "h" not in held and held & ctrl and held & alt:
                state.toggle_pause()
            held.add("h")
        else:
            held.add(key)

    def on_release(key):
        held.discard("h" if is_h(key) else key)

    try:
        listener = keyboard.Listener(on_press=on_press, on_release=on_release)
        listener.daemon = True
        listener.start()
        return listener
    except Exception as e:  # noqa: BLE001
        print(f"Global hotkey unavailable: {e}", file=sys.stderr)
        return None


# ---------------------------------------------------------------- tracking loop
WINDOW = "Ghost Mouse"


def run_tracker(args, state, gm, cap, landmarker, tray_mode):
    """Read the camera and drive the mouse until state.quit is set.
    In tray mode, closing the camera window only hides it; otherwise it quits."""
    last_ts, fps, t_prev = 0, 0.0, time.monotonic()
    fail_since = None
    window_open = close_check = False
    grab = FrameGrabber(cap) if cap is not None else None
    seq = 0
    try:
        while not state.quit:
            # Paused: let go of the camera so its light turns off.
            if state.paused:
                gm.release_all()
                if grab is not None:
                    grab.release()
                    grab = cap = None
                state.frame = None
                if not tray_mode and state.show_preview:
                    # Window mode: keep a window up so "p" can resume and "q" can quit.
                    blank = np.zeros((480, 640, 3), np.uint8)
                    cv2.putText(blank, "PAUSED - press p to resume", (60, 240),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 165, 255), 2)
                    cv2.imshow(WINDOW, blank)
                    window_open = True
                    key = cv2.waitKey(100) & 0xFF
                    if key in (ord("q"), 27):
                        break
                    if key == ord("p"):
                        state.toggle_pause()
                    continue
                if window_open:
                    cv2.destroyWindow(WINDOW)
                    window_open = close_check = False
                    cv2.waitKey(1)
                time.sleep(0.1)
                continue
            if cap is None:
                cap = open_camera(args.camera, tries=3)
                if cap is None:
                    state.paused = True
                    state.on_change()
                    notify("Could not turn the camera back on. Is another app using it?")
                    continue
                grab, seq = FrameGrabber(cap), 0
                gm.resume = True  # don't jump if the real mouse was used meanwhile
                fail_since = None

            ok, frame, seq = grab.read(seq)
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
                if handed[0].category_name == state.hand:
                    lm = result.hand_landmarks[i]
                    break

            if lm:
                gm.update(lm, now)
            else:
                gm.lost(now)

            fps = 0.9 * fps + 0.1 / max(now - t_prev, 1e-3)
            t_prev = now
            state.fps = fps

            if state.publish:  # picture for the app window
                view = frame.copy()
                draw(view, lm, gm.state, False, None, fps,
                     gm.scroll_ref if gm.state == "scroll" else None, gm.SCROLL_DEADZONE, label=False,
                     edge=gm.EDGE if gm.mode == "relative" else 0.0, gliding=gm.gliding)
                view = cv2.resize(view, (400, int(400 * h / w)), interpolation=cv2.INTER_AREA)
                state.frame = cv2.cvtColor(view, cv2.COLOR_BGR2RGB)

            if state.show_preview:
                draw(frame, lm, gm.state, False, gm.margin if gm.mode == "absolute" else None, fps,
                     gm.scroll_ref if gm.state == "scroll" else None, gm.SCROLL_DEADZONE)
                cv2.imshow(WINDOW, frame)
                window_open = True
                key = cv2.waitKey(1) & 0xFF
                if key in (ord("q"), 27):
                    if tray_mode:
                        state.show_preview = False
                        state.on_change()
                    else:
                        break
                elif key == ord("p"):
                    state.toggle_pause()
                # Closing the window with its X button: imshow would just reopen it. Only
                # trusted once the backend has reported the window as visible at least once.
                try:
                    visible = cv2.getWindowProperty(WINDOW, cv2.WND_PROP_VISIBLE)
                except cv2.error:
                    visible = 0 if close_check else -1
                if visible >= 1:
                    close_check = True
                elif close_check:
                    window_open = close_check = False
                    if tray_mode:
                        state.show_preview = False
                        state.on_change()
                    else:
                        break
            elif window_open:
                cv2.destroyWindow(WINDOW)
                cv2.waitKey(1)
                window_open = close_check = False
    finally:
        state.quit = True
        gm.release_all()
        if grab is not None:
            grab.release()
        cv2.destroyAllWindows()
        state.on_change()


# ---------------------------------------------------------------- tray icon
def tray_image(paused):
    from PIL import Image, ImageDraw
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    color = (130, 130, 140, 255) if paused else (124, 108, 255, 255)
    # cursor arrow, same shape as the website logo (32x32 path scaled x2)
    d.polygon([(14, 6), (48, 28), (32, 31), (41, 49), (34, 52.6), (25, 34.6), (14, 46)], fill=color)
    if paused:
        d.rectangle([44, 40, 49, 60], fill=(245, 165, 36, 255))
        d.rectangle([54, 40, 59, 60], fill=(245, 165, 36, 255))
    return img


def tray_supported():
    if sys.platform == "darwin":
        return False  # the menu bar icon would need the main thread, which the window uses
    try:
        import pystray  # noqa: F401
        return True
    except Exception:  # noqa: BLE001
        return False


def make_tray(state, gm, post):
    """Tray icon with a menu. Runs on its own thread; anything that touches the window is
    sent to it with post(...)."""
    import pystray
    from pystray import Menu, MenuItem as Item

    def set_hand(name):
        def pick(icon, item):
            post("hand", name)
        return Item(f"{name} hand", pick, checked=lambda it: state.hand == name, radio=True)

    def speed_item(label, table, attr):
        def pick(icon, item):
            post(attr, table[label])
        return Item(label, pick, checked=lambda it: abs(getattr(gm, attr) - table[label]) < 1e-6, radio=True)

    def toggle_autostart(icon, item):
        post("autostart", not autostart_enabled())

    return pystray.Icon(
        "GhostMouse", tray_image(state.paused), APP_NAME,
        menu=Menu(
            Item("Open Ghost Mouse", lambda i, it: post("show"), default=True),
            Menu.SEPARATOR,
            Item("Pause  (Ctrl+Alt+H)", lambda i, it: post("pause"),
                 checked=lambda it: state.paused),
            Item("Hand", Menu(set_hand("Right"), set_hand("Left"))),
            Item("Move with", Menu(
                Item("Whole hand", lambda i, it: post("pointer", "hand"),
                     checked=lambda it: gm.pointer == "hand", radio=True),
                Item("Index finger", lambda i, it: post("pointer", "finger"),
                     checked=lambda it: gm.pointer == "finger", radio=True))),
            Item("Gesture style", Menu(
                Item("Pinch", lambda i, it: post("style", "pinch"),
                     checked=lambda it: gm.style == "pinch", radio=True),
                Item("Trigger (games)", lambda i, it: post("style", "trigger"),
                     checked=lambda it: gm.style == "trigger", radio=True))),
            Item("Game mode", lambda i, it: post("game", not gm.game), checked=lambda it: gm.game,
                 enabled=RAW_MOUSE),
            Item("Cursor speed", Menu(*[speed_item(n, SPEEDS, "speed") for n in SPEEDS])),
            Item("Scroll speed", Menu(*[speed_item(n, SCROLL_SPEEDS, "scroll_speed") for n in SCROLL_SPEEDS])),
            Item("Start when computer starts", toggle_autostart, checked=lambda it: autostart_enabled()),
            Menu.SEPARATOR,
            Item("Quit", lambda i, it: post("quit")),
        ))


# ---------------------------------------------------------------- app window
GESTURES_TRIGGER = [
    ("Point with your index", "Aim / move. Other fingers curled, thumb up like a finger gun."),
    ("Thumb down on index", "Left button. Hold it down to shoot or drag."),
    ("Middle finger up too", "Right button, held while up (aim down sights)."),
    ("Index + pinky up, tilt", "Scroll. Tilt up or down and hold (switch weapons)."),
    ("Fist", "Freeze the cursor so you can move your hand back."),
    ("Hand at the side edge", "Keeps turning / gliding that way."),
]

GESTURES = [
    ("Open hand, move it", "Move the cursor. Small slow moves are precise, flick to go far."),
    ("Thumb + index pinch", "Left click; twice = double-click. Hold to drag (slow = extra "
                            "fine, for selecting text)."),
    ("Thumb + middle pinch", "Right click."),
    ("Peace sign, tilt + hold", "Scroll. Tilt up or down and hold; further = faster. "
                                "Left or right scrolls sideways."),
    ("Fist", "Freeze the cursor so you can move your hand back."),
    ("Hand at the side edge", "Cursor keeps gliding that way, e.g. to your other monitor."),
    ("Other hand on keys", "Cmd + pinch: link in a new tab. Shift + pinch: extend a selection."
     if sys.platform == "darwin" else
     "Ctrl + pinch: link in a new tab. Ctrl + scroll: zoom. Shift + pinch: extend a selection."),
]

STATUS_TEXT = {
    "move": "Tracking your hand", "click": "Click", "drag": "Dragging", "right click": "Right click",
    "scroll": "Scrolling", "clutch (fist)": "Cursor frozen (fist)", "no hand": "Show your hand to the camera",
    "aim": "Aiming", "shoot": "Left button down", "aim (right)": "Right button down",
}


class ControlPanel:
    """The Ghost Mouse window. Runs on the main thread (Tk requires it). The tracking loop
    and the tray talk to it only through the post() queue and shared state."""

    BG, PANEL, LINE, TEXT, MUTED = "#0d0e14", "#161823", "#2a2e42", "#e9eaf2", "#9a9fb8"
    ACCENT, OK, WARN = "#7c6cff", "#36d6b5", "#f5a524"

    def __init__(self, state, gm, has_tray, start_hidden):
        import queue
        import tkinter as tk
        from tkinter import ttk
        self.tk, self.ttk = tk, ttk
        self.state, self.gm, self.has_tray = state, gm, has_tray
        self.queue = queue.Queue()
        self.tray = None
        self.photo = None

        self.root = root = tk.Tk()
        root.title(APP_NAME)
        root.configure(bg=self.BG)
        root.resizable(False, False)
        try:
            from PIL import ImageTk
            self._icon = ImageTk.PhotoImage(tray_image(False))
            root.iconphoto(True, self._icon)
        except Exception:  # noqa: BLE001 - cosmetic
            pass
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self._style()
        self._build()
        if start_hidden and has_tray:
            root.withdraw()
        self.refresh()
        root.after(40, self.poll)

    # ---------------------------------------------------------- look
    def _style(self):
        st = self.ttk.Style(self.root)
        try:
            st.theme_use("clam")
        except Exception:  # noqa: BLE001
            pass
        B, P, L, T, M, A = self.BG, self.PANEL, self.LINE, self.TEXT, self.MUTED, self.ACCENT
        st.configure(".", background=B, foreground=T, fieldbackground=P, bordercolor=L,
                     font=("Segoe UI", 10) if sys.platform == "win32" else ("Helvetica", 11))
        st.configure("Panel.TFrame", background=P)
        st.configure("Panel.TLabel", background=P, foreground=T)
        st.configure("Muted.TLabel", background=P, foreground=M)
        st.configure("Head.TLabel", background=B, foreground=T, font=("Segoe UI", 16, "bold")
                     if sys.platform == "win32" else ("Helvetica", 18, "bold"))
        st.configure("Section.TLabel", background=P, foreground=T, font=("Segoe UI", 10, "bold")
                     if sys.platform == "win32" else ("Helvetica", 11, "bold"))
        st.configure("Status.TLabel", background=B, foreground=self.OK)
        st.configure("TButton", background=P, foreground=T, bordercolor=L, padding=(12, 6))
        st.map("TButton", background=[("active", "#262a3d")])
        st.configure("Accent.TButton", background=A, foreground="white", bordercolor=A, padding=(14, 8))
        st.map("Accent.TButton", background=[("active", "#6b5bf0")])
        st.configure("TRadiobutton", background=P, foreground=T, indicatorcolor=B)
        st.map("TRadiobutton", indicatorcolor=[("selected", A)], background=[("active", P)])
        st.configure("TCheckbutton", background=P, foreground=T, indicatorbackground=B,
                     indicatorforeground="white", indicatorcolor=B)
        st.map("TCheckbutton", indicatorcolor=[("selected", A)], indicatorbackground=[("selected", A)],
               background=[("active", P)])
        st.configure("Horizontal.TScale", background=P, troughcolor=B)

    def _build(self):
        tk, ttk, root = self.tk, self.ttk, self.root
        top = ttk.Frame(root, padding=(16, 14, 16, 8))
        top.grid(row=0, column=0, columnspan=2, sticky="ew")
        ttk.Label(top, text=APP_NAME, style="Head.TLabel").pack(side="left")
        self.pause_btn = ttk.Button(top, text="Pause", style="Accent.TButton", command=self.toggle_pause)
        self.pause_btn.pack(side="right")
        self.status = ttk.Label(top, text="", style="Status.TLabel")
        self.status.pack(side="right", padx=12)

        # left: camera
        cam = ttk.Frame(root, style="Panel.TFrame", padding=12)
        cam.grid(row=1, column=0, sticky="n", padx=(16, 8), pady=(0, 16))
        self.preview = tk.Label(cam, bg="#000000", fg=self.MUTED, width=400, height=300,
                                text="Camera preview off", compound="center")
        self.preview.pack()
        row = ttk.Frame(cam, style="Panel.TFrame")
        row.pack(fill="x", pady=(8, 0))
        self.show_cam = tk.BooleanVar(value=True)
        ttk.Checkbutton(row, text="Show camera", variable=self.show_cam,
                        command=self.refresh).pack(side="left")
        self.fps_label = ttk.Label(row, text="", style="Muted.TLabel")
        self.fps_label.pack(side="right")

        # right: settings + guide
        side = ttk.Frame(root, style="Panel.TFrame", padding=14)
        side.grid(row=1, column=1, sticky="n", padx=(8, 16), pady=(0, 16))

        ttk.Label(side, text="Which hand?", style="Section.TLabel").pack(anchor="w")
        hand_row = ttk.Frame(side, style="Panel.TFrame")
        hand_row.pack(anchor="w", pady=(6, 14))
        self.hand_var = tk.StringVar(value=self.state.hand)
        self.hand_btns = {}
        for name in ("Right", "Left"):  # two buttons; the chosen one is highlighted
            b = ttk.Button(hand_row, text=f"{name} hand", command=lambda n=name: self.set_hand(n))
            b.pack(side="left", padx=(0, 8))
            self.hand_btns[name] = b
        self._show_hand()

        ttk.Label(side, text="Move with", style="Section.TLabel").pack(anchor="w")
        ptr_row = ttk.Frame(side, style="Panel.TFrame")
        ptr_row.pack(anchor="w", pady=(6, 2))
        self.ptr_btns = {}
        for key, label in (("hand", "Whole hand"), ("finger", "Index finger")):
            b = ttk.Button(ptr_row, text=label, command=lambda k=key: self.set_pointer(k))
            b.pack(side="left", padx=(0, 8))
            self.ptr_btns[key] = b
        self.ptr_hint = ttk.Label(side, text="", style="Muted.TLabel", wraplength=300, justify="left")
        self.ptr_hint.pack(anchor="w", pady=(0, 12))
        self._show_pointer()

        ttk.Label(side, text="Gesture style", style="Section.TLabel").pack(anchor="w")
        sty_row = ttk.Frame(side, style="Panel.TFrame")
        sty_row.pack(anchor="w", pady=(6, 6))
        self.style_btns = {}
        for key, label in (("pinch", "Pinch"), ("trigger", "Trigger (games)")):
            b = ttk.Button(sty_row, text=label, command=lambda k=key: self.set_style(k))
            b.pack(side="left", padx=(0, 8))
            self.style_btns[key] = b
        self.game_var = tk.BooleanVar(value=self.gm.game)
        gcb = ttk.Checkbutton(side, text="Game mode (raw mouse for games, no acceleration)",
                              variable=self.game_var, command=lambda: self.set_game(self.game_var.get()))
        gcb.pack(anchor="w", pady=(0, 12))
        if not RAW_MOUSE:
            gcb.state(["disabled"])

        self.speed_var = tk.DoubleVar(value=self.gm.speed)
        self.scroll_var = tk.DoubleVar(value=self.gm.scroll_speed)
        self._slider(side, "Cursor speed", self.speed_var, 0.4, 2.5, "speed")
        self._slider(side, "Scroll speed", self.scroll_var, 0.3, 3.0, "scroll_speed")

        self.auto_var = tk.BooleanVar(value=autostart_enabled())
        ttk.Checkbutton(side, text="Start when computer starts", variable=self.auto_var,
                        command=lambda: self.set_autostart(self.auto_var.get())).pack(anchor="w", pady=(4, 12))

        ttk.Label(cam, text="Gestures", style="Section.TLabel").pack(anchor="w", pady=(14, 2))
        self.guide = ttk.Frame(cam, style="Panel.TFrame")
        self.guide.pack(fill="x")
        self._show_style()

        bottom = ttk.Frame(root, padding=(16, 0, 16, 14))
        bottom.grid(row=2, column=0, columnspan=2, sticky="ew")
        hint = ("Ctrl+Alt+H pauses from anywhere. Closing this window keeps Ghost Mouse running "
                "in the tray." if self.has_tray else "Ctrl+Alt+H pauses from anywhere.")
        ttk.Label(bottom, text=hint, foreground=self.MUTED).pack(side="left")
        ttk.Button(bottom, text="Quit", command=self.quit).pack(side="right")

    def _slider(self, parent, title, var, lo, hi, attr):
        ttk = self.ttk
        head = ttk.Frame(parent, style="Panel.TFrame")
        head.pack(fill="x")
        ttk.Label(head, text=title, style="Section.TLabel").pack(side="left")
        val = ttk.Label(head, text="", style="Muted.TLabel")
        val.pack(side="right")

        def changed(_=None):
            v = round(var.get(), 2)
            val.configure(text="slow" if v < 0.8 else "fast" if v > 1.3 else "normal")
            setattr(self.gm, attr, v)

        def saved(_=None):
            save_settings(**{attr: round(var.get(), 2)})
            self.update_tray()
        s = ttk.Scale(parent, from_=lo, to=hi, variable=var, command=changed, length=300)
        s.pack(fill="x", pady=(2, 12))
        s.bind("<ButtonRelease-1>", saved)
        changed()
        setattr(self, f"_{attr}_label", changed)

    # ---------------------------------------------------------- actions
    def post(self, *msg):
        """Thread-safe: ask the window (main thread) to do something."""
        self.queue.put(msg)

    def toggle_pause(self):
        self.state.toggle_pause()

    def set_hand(self, name):
        if name not in ("Right", "Left"):
            return
        self.state.hand = name
        self.gm.release_all()
        self.hand_var.set(name)
        self._show_hand()
        save_settings(hand=name)
        self.update_tray()

    def set_style(self, key):
        if key not in ("pinch", "trigger"):
            return
        self.gm.release_all()
        self.gm.style = key
        save_settings(style=key)
        self._show_style()
        self.update_tray()

    def set_game(self, on):
        self.gm.release_all()
        self.gm.set_game(on)
        self.game_var.set(self.gm.game)
        save_settings(game=self.gm.game)
        self.update_tray()

    def _show_style(self):
        for key, b in self.style_btns.items():
            b.configure(style="Accent.TButton" if self.gm.style == key else "TButton")
        for w in self.guide.winfo_children():
            w.destroy()
        for g, what in (GESTURES_TRIGGER if self.gm.style == "trigger" else GESTURES):
            f = self.ttk.Frame(self.guide, style="Panel.TFrame")
            f.pack(fill="x", pady=2)
            self.ttk.Label(f, text=g, style="Panel.TLabel", width=21).pack(side="left", anchor="n")
            self.ttk.Label(f, text=what, style="Muted.TLabel", wraplength=210, justify="left").pack(side="left")

    def set_pointer(self, key):
        if key not in ("hand", "finger"):
            return
        self.gm.pointer = key
        self.gm.release_all()
        save_settings(pointer=key)
        self._show_pointer()
        self.update_tray()

    def _show_pointer(self):
        for key, b in self.ptr_btns.items():
            b.configure(style="Accent.TButton" if self.gm.pointer == key else "TButton")
        self.ptr_hint.configure(text=(
            "Rest your wrist and steer with your fingertip. Least arm movement."
            if self.gm.pointer == "finger" else
            "Move your whole hand, like a trackpad."))

    def _show_hand(self):
        for name, b in self.hand_btns.items():
            b.configure(style="Accent.TButton" if self.hand_var.get() == name else "TButton")

    def set_autostart(self, on):
        try:
            set_autostart(on)
        except Exception as e:  # noqa: BLE001
            notify(f"Could not change the start-at-login setting:\n{e}")
        self.auto_var.set(autostart_enabled())
        self.update_tray()

    def show(self):
        self.root.deiconify()
        self.root.lift()
        try:
            self.root.focus_force()
        except Exception:  # noqa: BLE001
            pass

    def on_close(self):
        if self.has_tray:
            self.root.withdraw()  # keep running in the tray
        else:
            self.quit()

    def quit(self):
        self.state.quit = True
        if self.tray is not None:
            try:
                self.tray.stop()
            except Exception:  # noqa: BLE001
                pass
        self.root.destroy()

    def update_tray(self):
        if self.tray is None:
            return
        try:
            self.tray.icon = tray_image(self.state.paused)
            self.tray.title = f"{APP_NAME} (paused)" if self.state.paused else APP_NAME
            self.tray.update_menu()
        except Exception:  # noqa: BLE001
            pass

    # ---------------------------------------------------------- updates
    def refresh(self):
        """Update everything that depends on shared state."""
        paused = self.state.paused
        self.pause_btn.configure(text="Resume" if paused else "Pause")
        if paused:
            self.status.configure(text="Paused (camera off)", foreground=self.WARN)
        elif self.state.quit:
            self.status.configure(text="Stopped", foreground=self.WARN)
        else:
            st = self.gm.state
            self.status.configure(text=STATUS_TEXT.get(st, st),
                                  foreground=self.MUTED if st == "no hand" else self.OK)
        if self.hand_var.get() != self.state.hand:
            self.hand_var.set(self.state.hand)
            self._show_hand()
        self.update_tray()

    def poll(self):
        import queue
        try:
            while True:
                msg = self.queue.get_nowait()
                kind, arg = msg[0], (msg[1] if len(msg) > 1 else None)
                if kind == "show":
                    self.show()
                elif kind == "pause":
                    self.toggle_pause()
                elif kind == "hand":
                    self.set_hand(arg)
                elif kind == "pointer":
                    self.set_pointer(arg)
                elif kind == "style":
                    self.set_style(arg)
                elif kind == "game":
                    self.set_game(arg)
                elif kind in ("speed", "scroll_speed"):
                    setattr(self.gm, kind, arg)
                    (self.speed_var if kind == "speed" else self.scroll_var).set(arg)
                    getattr(self, f"_{kind}_label")()
                    save_settings(**{kind: arg})
                    self.update_tray()
                elif kind == "autostart":
                    self.set_autostart(arg)
                elif kind == "refresh":
                    self.refresh()
                elif kind == "quit":
                    self.quit()
                    return
        except queue.Empty:
            pass
        if self.state.quit:  # tracking stopped (e.g. camera unplugged)
            self.quit()
            return

        visible = self.root.state() != "withdrawn"
        self.state.publish = visible and self.show_cam.get() and not self.state.paused
        if visible:
            self.refresh_status_light()
            frame = self.state.frame
            if self.state.publish and frame is not None:
                from PIL import Image, ImageTk
                self.photo = ImageTk.PhotoImage(Image.fromarray(frame))
                self.preview.configure(image=self.photo, text="", width=frame.shape[1], height=frame.shape[0])
            else:
                self.photo = None
                text = ("Paused" if self.state.paused else
                        "Starting camera..." if self.show_cam.get() else "Camera preview off")
                self.preview.configure(image="", text=text, width=55, height=17)
            self.fps_label.configure(text=f"{self.state.fps:.0f} fps" if self.state.publish else "")
        self.root.after(40, self.poll)

    def refresh_status_light(self):
        if not self.state.paused and not self.state.quit:
            st = self.gm.state
            self.status.configure(text=STATUS_TEXT.get(st, st),
                                  foreground=self.MUTED if st == "no hand" else self.OK)

    def run(self):
        self.root.mainloop()


def ui_supported():
    try:
        import tkinter  # noqa: F401
        from PIL import ImageTk  # noqa: F401
        return True
    except Exception:  # noqa: BLE001
        return False


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description="Control the mouse with your hand.")
    ap.add_argument("--camera", type=int, default=0, help="webcam index (default 0)")
    ap.add_argument("--hand", choices=["Right", "Left"], help="hand to track (default: app setting, Right)")
    ap.add_argument("--margin", type=float, default=0.18,
                    help="--absolute mode: unused border of the camera view, 0-0.4")
    ap.add_argument("--speed", type=float, help="cursor speed multiplier (default: app setting, 1.0)")
    ap.add_argument("--scroll-speed", type=float, help="scroll speed multiplier (default: app setting, 1.0)")
    ap.add_argument("--pointer", choices=["hand", "finger"],
                    help="move with the whole hand or just the index finger (default: app setting, hand)")
    ap.add_argument("--style", choices=["pinch", "trigger"],
                    help="gesture style: pinch, or trigger (finger-gun, for games)")
    ap.add_argument("--game", action="store_true",
                    help="game mode: raw mouse movement, no acceleration, less smoothing")
    ap.add_argument("--absolute", action="store_true",
                    help="hand position maps straight to the screen (needs bigger arm movements)")
    ap.add_argument("--minimized", action="store_true", help="start hidden in the tray (used at login)")
    ap.add_argument("--window", action="store_true",
                    help="simple mode: an OpenCV camera window only (p = pause, q = quit)")
    ap.add_argument("--no-preview", action="store_true", help="--window mode without the camera window")
    ap.add_argument("--autostart", choices=["on", "off"], help="start at login on/off, then exit")
    # parse_known_args: macOS may pass extra args (e.g. -psn_0_12345) to a double-clicked .app
    args, _ = ap.parse_known_args()

    if args.autostart:
        set_autostart(args.autostart == "on")
        print(f"Start at login is now {args.autostart}.")
        return

    set_dpi_aware()
    if not acquire_single_instance():
        notify("Ghost Mouse is already running. Look for its icon near the clock.")
        return
    if _PYNPUT_ERROR is not None:
        hint = ("\n\nOn Linux this needs an X11 session (Wayland is not supported)."
                if sys.platform.startswith("linux") else "")
        fatal(f"Cannot control the mouse on this system:\n{_PYNPUT_ERROR}{hint}")

    use_ui = not args.window and ui_supported()
    has_tray = use_ui and tray_supported()
    ensure_model()
    sw, sh = screen_size()
    cfg = load_settings()
    speed = args.speed if args.speed is not None else setting_number(cfg.get("speed"), SPEEDS)
    scroll = (args.scroll_speed if args.scroll_speed is not None
              else setting_number(cfg.get("scroll_speed"), SCROLL_SPEEDS))
    hand = args.hand or (cfg.get("hand") if cfg.get("hand") in ("Right", "Left") else "Right")
    pointer = args.pointer or (cfg.get("pointer") if cfg.get("pointer") in ("hand", "finger") else "hand")
    style = args.style or (cfg.get("style") if cfg.get("style") in ("pinch", "trigger") else "pinch")
    game = args.game or bool(cfg.get("game", False))
    gm = GestureMouse(sw, sh, args.margin, scroll, speed, "absolute" if args.absolute else "relative",
                      bounds=desktop_bounds(sw, sh), pointer=pointer, style=style, game=game)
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
        num_hands=2,  # detect both, so the other hand can't be mistaken for this one
        min_hand_detection_confidence=0.6,
        min_tracking_confidence=0.5,
    ))

    state = AppState(show_preview=not use_ui and not args.no_preview, hand=hand)
    start_hotkey(state)
    print(f"Screen {sw}x{sh}. Tracking your {hand.lower()} hand. Ctrl+Alt+H = pause.")
    try:
        if use_ui:
            import threading
            ui = ControlPanel(state, gm, has_tray, start_hidden=args.minimized)
            state.on_change = lambda: ui.post("refresh")  # called from other threads
            if has_tray:
                try:
                    ui.tray = make_tray(state, gm, ui.post)
                    if sys.platform == "win32":
                        ui.tray.run_detached()
                    else:
                        # pystray's X11 run_detached() starts its setup step twice; one copy
                        # never finishes and delays quitting by 5 s. Run it in a thread instead.
                        threading.Thread(target=ui.tray.run, daemon=True).start()
                except Exception as e:  # noqa: BLE001 - the window still works without a tray
                    print(f"Tray icon unavailable: {e}", file=sys.stderr)
                    ui.tray, ui.has_tray = None, False
                    ui.show()
            t = threading.Thread(target=run_tracker, args=(args, state, gm, cap, landmarker, True), daemon=True)
            t.start()
            ui.run()
            state.quit = True
            t.join(timeout=3)
        else:
            print("p = pause, q = quit (in the camera window).")
            run_tracker(args, state, gm, cap, landmarker, False)
    except KeyboardInterrupt:
        state.quit = True
    finally:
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
