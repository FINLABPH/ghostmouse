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
import threading
import time
import urllib.request

if sys.platform == "win32":
    # Windows' default camera backend (Media Foundation) takes 10-30 s to open some webcams
    # with its hardware transforms on; without them it opens in about a second.
    os.environ.setdefault("OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS", "0")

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
VERSION = "dev"  # the release build replaces this with e.g. "1.0.42"
RELEASES_URL = "https://github.com/FINLABPH/ghostmouse/releases/latest"
UPDATE_API = "https://api.github.com/repos/FINLABPH/ghostmouse/releases/latest"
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
FINGERS = ((INDEX_TIP, INDEX_PIP), (MIDDLE_TIP, MIDDLE_PIP), (RING_TIP, RING_PIP), (PINKY_TIP, PINKY_PIP))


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
            # MB_ICONWARNING | MB_SETFOREGROUND: not hidden behind other windows
            ctypes.windll.user32.MessageBoxW(None, msg, title, 0x30 | 0x10000)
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
        # per-monitor aware v2 (Windows 10 1703+): also sharp, right-sized message boxes
        if ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return
    except Exception:  # noqa: BLE001 - older Windows
        pass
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
    always works on what the camera sees now (not on frames queued while it was busy).
    Set `idle` to a number of seconds to hand out (and decode) only one frame that often;
    the camera keeps running, so going back to 0 is instant."""

    def __init__(self, cap):
        self.cap = cap
        self.cond = threading.Condition()
        self.frame, self.seq, self.stopped = None, 0, False
        self._done = self._orphan = False  # thread finished / must close the camera itself
        self.t = self.frame_t = 0.0  # when the newest / the last handed-out frame arrived
        self.idle = 0.0
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        try:
            self._loop()
        finally:
            with self.cond:
                self._done = True
                orphan = self._orphan
            if orphan:  # release() gave up waiting for us: close the camera now it's safe
                self.cap.release()

    def _loop(self):
        grab = getattr(self.cap, "grab", None)
        while not self.stopped:
            try:
                if self.idle and grab is not None and time.monotonic() - self.t < self.idle:
                    if not grab():  # take the frame off the camera without decoding it
                        time.sleep(0.01)
                    continue
                ok, frame = self.cap.read()
            except Exception:  # noqa: BLE001 - a driver hiccup (cv2.error): just try again
                ok, frame = False, None
            if ok and frame is not None:
                with self.cond:
                    self.frame, self.seq, self.t = frame, self.seq + 1, time.monotonic()
                    self.cond.notify_all()
            else:
                time.sleep(0.01)

    def read(self, last_seq, timeout=0.5):
        """Wait for a frame newer than last_seq. Returns (ok, frame, seq)."""
        with self.cond:
            self.cond.wait_for(lambda: self.seq != last_seq or self.stopped, timeout)
            if self.seq == last_seq:
                return False, None, last_seq
            self.frame_t = self.t  # arrival time of the frame handed out
            return True, self.frame, self.seq

    def release(self):
        self.stopped = True
        with self.cond:
            self.cond.notify_all()
        self.thread.join(timeout=1.0)
        with self.cond:
            if not self._done:
                # Still stuck inside a camera read (some drivers hang when the camera is
                # unplugged). Closing it under the read can crash; the thread closes it after.
                self._orphan = True
                return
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
    REACH_TIGHT = 0.75  # a tight pinch: index tip down to this x its knuckle's distance from the wrist
    RING_OPEN = 0.85    # right pinch: ring tip at least this x its middle joint's distance from the wrist
    MID_REACH = 0.8     # ...and the middle tip at least this x its knuckle's distance from the wrist
    PRE_PINCH = 0.5     # finger mode: hold the cursor once the thumb comes this close (pinch units)
    GAME_GAIN = 2.5     # game mode: fixed gain (no acceleration), so aim is predictable
    TRIG_ON = 0.33      # trigger style: thumb this close to the index base = button down
    TRIG_OFF = 0.45     # ...and this far = button up
    EDGE = 0.10         # hand this close to the camera's edge keeps the cursor gliding that way
    GLIDE = 1.2         # glide speed at the very edge, in main-screen widths per second
    DEADBAND = 0.0025   # hand movement (about this fraction of the frame width) ignored when still
    SPIKE = 0.015       # a sudden one-frame jump bigger than this (fraction of frame height) waits a frame

    def __init__(self, screen_w, screen_h, margin=0.18, scroll_speed=1.0, speed=1.0, mode="relative",
                 bounds=None, pointer="hand", style="pinch", game=False):
        self.mouse = Controller()
        # The tracker thread runs update(); the window / tray change settings and let go of
        # buttons from other threads. Everything that touches the gesture state holds this.
        self.lock = threading.RLock()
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
        self.raw_h = None          # last accepted raw hand position (spike check)
        self.scroll_acc = 0.0
        self.last_t = None
        self.released_at = -1.0
        self.gliding = False
        self.aspect = 1.0  # camera width / height, so distances aren't squashed sideways
        self.left_down = False
        self.left_count = 0          # frames the left button has wanted to change (debounce)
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
        self.set_game(game)

    def set_game(self, on):
        """Game mode: raw relative mouse movement (games that read raw input ignore cursor
        jumps), a fixed gain with no acceleration, and lighter smoothing for less lag."""
        with self.lock:
            self._set_game(on)

    def _set_game(self, on):
        self.game = bool(on) and RAW_MOUSE
        self.fx, self.fy = (OneEuro(2.5, 0.05), OneEuro(2.5, 0.05)) if self.game else (OneEuro(), OneEuro())
        self.prev_h = None
        self.rx = self.ry = 0.0

    def configure(self, **changes):
        """Change settings (style, pointer, ...) from another thread: buttons are let go first,
        never in the middle of the tracker's update."""
        with self.lock:
            self.release_all()
            for k, v in changes.items():
                setattr(self, k, v)

    def set_bounds(self, bounds):
        """Area the cursor may go (all monitors), e.g. after a monitor was plugged in."""
        with self.lock:
            self.bx, self.by, self.bw, self.bh = bounds

    def release_all(self):
        with self.lock:
            self._release_all()

    def _release_all(self):
        if self.left_down:
            self.mouse.release(Button.left)
            self.left_down = False
        if self.right_down:
            self.mouse.release(Button.right)
            self.right_down = False
        self.right_pinched = False
        self.right_count = 0
        self.left_count = self.right_conf = 0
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
        with self.lock:
            self._release_all()
            self.state = "no hand"

    def _dist(self, a, b):
        return math.hypot((a.x - b.x) * self.aspect, a.y - b.y)

    def measure(self, lm):
        """Raw hand measurements in the units the gestures use (palm lengths), for calibration."""
        d = self._dist
        size = d(lm[WRIST], lm[MIDDLE_MCP]) or 1e-6
        fingers = sum(d(lm[tip], lm[WRIST]) > d(lm[pip], lm[WRIST]) * 1.1 for tip, pip in
                      ((INDEX_TIP, INDEX_PIP), (MIDDLE_TIP, MIDDLE_PIP), (RING_TIP, RING_PIP),
                       (PINKY_TIP, PINKY_PIP)))
        return {"palm": size, "fingers": fingers,
                "pinch_l": d(lm[THUMB_TIP], lm[INDEX_TIP]) / size,
                "pinch_r": d(lm[THUMB_TIP], lm[MIDDLE_TIP]) / size,
                "thumb": min(d(lm[THUMB_TIP], lm[INDEX_PIP]), d(lm[THUMB_TIP], lm[INDEX_MCP])) / size}

    def _to_screen(self, x, y):
        m = self.margin
        # A smaller box in the middle of the camera view maps to the whole screen,
        # so you can reach the edges without your hand leaving the frame.
        nx = min(max((x - m) / (1 - 2 * m), 0.0), 1.0)
        ny = min(max((y - m) / (1 - 2 * m), 0.0), 1.0)
        return self.bx + nx * (self.bw - 1), self.by + ny * (self.bh - 1)

    def _clearly(self, lm, fingers, straight):
        """All these fingers clearly straight (or clearly bent). Entering a pose needs this;
        staying in it only the usual test, so a relaxed or tilted hand, whose fingers are
        half-way, doesn't fall into scrolling or the fist."""
        k = 1.2 if straight else 0.95
        return all((self._dist(lm[t], lm[WRIST]) > self._dist(lm[p], lm[WRIST]) * k) == straight
                   for t, p in fingers)

    def _release_left(self):
        if self.left_down:
            self.mouse.release(Button.left)
            self.left_down = False

    def update(self, lm, now):
        with self.lock:
            self._update(lm, now)

    def _update(self, lm, now):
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
        clearly = lambda fingers, straight: self._clearly(lm, fingers, straight)  # noqa: E731

        # Track the knuckles rather than a fingertip: they barely move when you pinch.
        ax = (lm[INDEX_MCP].x + lm[MIDDLE_MCP].x) / 2
        ay = (lm[INDEX_MCP].y + lm[MIDDLE_MCP].y) / 2
        if self.style == "trigger":
            self._update_trigger(lm, now, dt, size, idx, mid, ring, pinky, ax, ay)
            return

        # --- classify the hand pose
        curled = not (idx or mid or ring or pinky)
        if not (self.pose == "fist" and self.pose_count >= self.CONFIRM):
            curled = curled and clearly(FINGERS, False)
        # In a fist the thumb often rests near the curled index tip; it only counts as a
        # pinch if the index tip reaches out past its knuckle towards the thumb.
        # Real hands (MediaPipe on photos) pinch tighter than that: with the index curled right
        # down onto the thumb its tip can end up nearer the wrist than its knuckle. That's fine
        # while the middle finger is clearly straight - a hand curling into a fist bends it too.
        reach = d(lm[INDEX_TIP], lm[WRIST]) / (d(lm[INDEX_MCP], lm[WRIST]) or 1e-6)
        reaching = reach > 1 or (reach > self.REACH_TIGHT and clearly(FINGERS[1:2], True))
        if self.left_down:
            # mid-drag: only a clearly opened pinch may turn into a fist
            is_fist = curled and pinch_l > self.PINCH_OFF
        else:
            is_fist = curled and not (pinch_l <= self.PINCH_OFF and reaching)
        if is_fist:
            pose = "fist"
        elif (idx and mid and not ring and not pinky and not self.left_down and pinch_l > self.PINCH_OFF
              and ((self.pose == "scroll" and self.pose_count >= self.CONFIRM)
                   or (clearly(FINGERS[:2], True) and clearly(FINGERS[2:], False)))):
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
            self.right_pinched, self.right_count, self.left_count = False, 0, 0
            self.fx.reset()
            self.fy.reset()
            self.scroll_ref = None
            self.prev_h = None
            self.resume = True
            self.state = "clutch (fist)"
            return

        # --- scroll: index + middle up, ring + pinky down, no pinch
        if pose == "scroll":
            self.right_pinched, self.right_count, self.left_count = False, 0, 0
            self._scroll_joystick(ay, dt, ax)
            return
        self.scroll_ref = None

        # --- left click / drag (thumb + index). Not while a right pinch is held, and only if
        # the thumb is nearer the index than the middle finger. Pressing and letting go both
        # need two frames in a row (a drag three): one noisy frame, or a hand curling into a
        # fist (which passes the thumb by the index tip), must not click or drop a drag.
        if not self.left_down:
            want = (not self.right_pinched and pinch_l < self.PINCH_ON and pinch_l < pinch_r
                    and reaching)
        else:
            want = pinch_l > self.PINCH_OFF
        self.left_count = self.left_count + 1 if want else 0
        dragging = self.left_down and now - self.left_since > self.CLICK_FREEZE
        if self.left_count >= self.CONFIRM + dragging:
            self.left_count = 0
            if not self.left_down:
                self._snap_double_click(now)
                self.mouse.press(Button.left)
                self.left_down = True
                self.left_since = now
            else:
                self._release_left()
                self.released_at = now
                self._remember_click(now)

        # --- right click (thumb + middle), only when not left-pinching. The thumb must be
        # clearly nearer the middle tip than the index tip for a couple of frames, so closing
        # a left pinch (which passes the middle finger) doesn't right-click by accident.
        if not self.left_down:
            if not self.right_pinched:
                # Not when the thumb merely rests on a curled-up middle finger (pointing, the
                # rock sign): there the ring finger is curled too. In a real thumb + middle pinch
                # the ring finger stays (mostly) open, and the middle finger may be bent right
                # down to the thumb (its tip a bit nearer the wrist than its knuckle) but isn't
                # folded into the palm.
                if (pinch_r < self.PINCH_ON and pinch_r < 0.8 * pinch_l
                        and d(lm[RING_TIP], lm[WRIST]) > self.RING_OPEN * d(lm[RING_PIP], lm[WRIST])
                        and d(lm[MIDDLE_TIP], lm[WRIST]) > self.MID_REACH * d(lm[MIDDLE_MCP], lm[WRIST])):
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
        hold = (frozen or just_released or self.right_pinched or self.right_count > 0
                or self.left_count > 0)  # ...or while a press / let-go is being confirmed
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
        clearly = lambda fingers, straight: self._clearly(lm, fingers, straight)  # noqa: E731
        held = self.pose_count >= self.CONFIRM
        if not (idx or mid or ring or pinky) and ((self.pose == "fist" and held) or clearly(FINGERS, False)):
            pose = "fist"
        elif idx and pinky and not mid and not ring and ((self.pose == "scroll" and held) or (
                clearly(FINGERS[::3], True) and clearly(FINGERS[1:3], False))):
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
            # let go of everything, but stay in the fist pose: resetting it (release_all)
            # would make a relaxed fist prove itself "clearly" curled again every 2 frames
            pose_now = self.pose, self.pose_count
            self._release_all()
            self.pose, self.pose_count = pose_now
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

        # left button: thumb pressed against the side of the straight index finger, two frames
        # in a row (curling into a fist folds the thumb over the index too: that's no shot)
        if not self.left_down:
            # ...and not with an open hand whose thumb is folded across the palm (it lies by
            # the index knuckle too): a finger gun has the ring and pinky curled.
            want = thumb < self.TRIG_ON and clearly(FINGERS[:1], True) and not (ring and pinky)
        else:
            want = thumb > self.TRIG_OFF
        self.left_count = self.left_count + 1 if want else 0
        if self.left_count >= self.CONFIRM:
            self.left_count = 0
            if not self.left_down:
                self.mouse.press(Button.left)
                self.left_down, self.left_since = True, now
            else:
                self._release_left()
                self.released_at = now
        # right button: middle finger raised next to the index (2 frames to confirm)
        want_right = idx and mid and not ring and not pinky and (self.right_down or clearly(FINGERS[1:2], True))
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
        # A lone jump (the tracker misplacing the hand for one frame) is held back a frame: if
        # the hand really is there it's taken on the next frame, otherwise it never shows.
        if self.prev_h is None or self.resume or self.raw_h is None:
            self.raw_h, self.raw_v, self.spike_wait = (ax, ay), 0.0, False
        else:
            jump = math.hypot((ax - self.raw_h[0]) * self.aspect, ay - self.raw_h[1])
            if jump > self.SPIKE and self.raw_v < self.SPIKE / 2 and not self.spike_wait:
                self.spike_wait = True
                ax, ay = self.raw_h
            else:
                self.raw_h, self.raw_v, self.spike_wait = (ax, ay), jump, False
        # Filter in a pixel-like scale so the One Euro settings behave as in absolute mode.
        hx, hy = self.fx(ax * self.sw, now), self.fy(ay * self.sh, now)
        if self.prev_h is None or self.resume:
            self.prev_h = self.band = (hx, hy)
            self.resume = False
            self._sync_cursor()
            return
        # Rubber band: the hand must pull this anchor further than the tracking noise before
        # the cursor moves, so a hand held still leaves the cursor still.
        ex, ey = hx - self.band[0], hy - self.band[1]
        e, r = math.hypot(ex, ey), self.DEADBAND * self.sw
        if e > r:
            self.band = (hx - ex * r / e, hy - ey * r / e)
        hx, hy = self.band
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
                    self.set_game(False)  # back to normal movement + smoothing; the window unticks it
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
        # use_last_error: ctypes' own calls can overwrite GetLastError() before we read it
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        _instance_lock = k32.CreateMutexW(None, False, "Local\\GhostMouseSingleInstance")
        return ctypes.get_last_error() != 183  # ERROR_ALREADY_EXISTS
    import fcntl
    path = os.path.join(tempfile.gettempdir(), f"ghostmouse-{os.getuid()}.lock")
    _instance_lock = open(path, "w")
    try:
        fcntl.flock(_instance_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


_SHOW_EVENT = "Local\\GhostMouseShow"


def signal_running_instance():
    """Windows: ask the copy that is already running to show its window (e.g. the desktop
    shortcut was double-clicked while it waits in the tray, where Windows 11 hides its icon).
    True if it was asked."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenEventW.restype = ctypes.c_void_p
        h = k32.OpenEventW(0x0002, False, _SHOW_EVENT)  # EVENT_MODIFY_STATE
        if not h:
            return False
        try:
            # let it come to the front: only the app the user just started may do that
            ctypes.WinDLL("user32").AllowSetForegroundWindow(-1)  # ASFW_ANY
            return bool(k32.SetEvent(ctypes.c_void_p(h)))
        finally:
            k32.CloseHandle(ctypes.c_void_p(h))
    except Exception:  # noqa: BLE001
        return False


def listen_for_show(callback):
    """Windows: call callback (on a background thread) each time signal_running_instance()
    is used by a second launch. Returns the thread, or None."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateEventW.restype = ctypes.c_void_p
        k32.WaitForSingleObject.argtypes = (ctypes.c_void_p, ctypes.c_uint32)
        k32.WaitForSingleObject.restype = ctypes.c_uint32
        h = k32.CreateEventW(None, False, False, _SHOW_EVENT)  # auto-reset
        if not h:
            return None
    except Exception:  # noqa: BLE001
        return None

    def run():
        while k32.WaitForSingleObject(h, 0xFFFFFFFF) == 0:  # INFINITE, WAIT_OBJECT_0
            try:
                callback()
            except Exception:  # noqa: BLE001
                pass
    t = threading.Thread(target=run, daemon=True, name="show-listener")
    t.start()
    return t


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


def _in_temp_folder(path):
    """Is path inside the temp folder? E.g. HandMouse.exe started from inside the zip:
    Windows unpacks it to %TEMP% and deletes it later."""
    try:
        tmp = os.path.normcase(os.path.realpath(tempfile.gettempdir()))
        return os.path.normcase(os.path.realpath(path)).startswith(tmp.rstrip("\\/") + os.sep)
    except (OSError, ValueError):
        return False


def _command_exe(cmd):
    """The program a Run-key command starts: '"C:\\a b\\x.exe" --minimized' -> 'C:\\a b\\x.exe'."""
    cmd = str(cmd).strip()
    if cmd.startswith('"'):
        return cmd[1:].split('"', 1)[0]
    return cmd.split(" ", 1)[0]


def repair_autostart():
    """Windows app: "Start when computer starts" runs the exe by its full path. If the user
    moved the app (the portable exe) since turning it on, that path is gone and nothing
    starts at sign-in: point it at this copy instead."""
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as k:
            cmd, _ = winreg.QueryValueEx(k, "GhostMouse")
        exe = _command_exe(cmd)
        if exe and not os.path.exists(exe) and not _in_temp_folder(sys.executable):
            set_autostart(True)
            return True
    except OSError:
        pass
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
        with open(SETTINGS_PATH, encoding="utf-8-sig") as f:  # -sig: saved by Notepad
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


SPEED_RANGE = (0.4, 2.5)   # the window's sliders
SCROLL_RANGE = (0.3, 3.0)


def setting_number(value, table, default=1.0, lo=None, hi=None):
    """Settings may hold a preset name ("Fast") or a number from the slider. A number from a
    hand-edited file is kept within [lo, hi]; NaN / infinity give the default (they would
    stop the cursor or crash the tracker)."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        v = float(value)
        if not math.isfinite(v):
            return default
        return min(max(v, lo if lo is not None else v), hi if hi is not None else v)
    try:
        return table.get(value, default)
    except TypeError:  # unhashable (a list, ...)
        return default


def save_settings(**changes):
    import json
    data = load_settings()
    data.update(changes)
    # Write a temp file and swap it in: a crash, power cut or full disk halfway through
    # leaves the old settings (and calibration) intact instead of a broken file.
    tmp = SETTINGS_PATH + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        try:
            os.replace(tmp, SETTINGS_PATH)
        except PermissionError:
            # Windows: the file is briefly held open (antivirus, backup, sync): write in place.
            with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            os.remove(tmp)
    except (OSError, TypeError, ValueError) as e:
        print(f"Could not save settings: {e}", file=sys.stderr)
        try:
            os.remove(tmp)
        except OSError:
            pass


# ---------------------------------------------------------------- update check
UPDATE_INTERVAL = 24 * 3600  # ask GitHub at most once a day


def parse_version(v):
    """"v1.0.42" / "1.0.42" -> (1, 0, 42); None if it isn't a release version (e.g. "dev")."""
    parts = str(v or "").strip().lstrip("vV").split(".")
    try:
        return tuple(int(p) for p in parts) if len(parts) >= 2 else None
    except ValueError:
        return None


def newer_release(tag, current=None):
    """tag if that release is newer than the running version, else None."""
    have, latest = parse_version(VERSION if current is None else current), parse_version(tag)
    return tag if have and latest and latest > have else None


def fetch_latest_tag(timeout=5):
    """Tag of the latest GitHub release, e.g. "v1.0.42". Raises on any network problem."""
    import json
    req = urllib.request.Request(UPDATE_API, headers={
        "User-Agent": "GhostMouse-update-check", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return str(json.loads(r.read(65536).decode("utf-8"))["tag_name"])


def check_for_update(cfg, now=None, fetch=None, current=None):
    """Runs on a background thread. Returns (newer tag or None, settings to save or None).
    Never raises; asks GitHub at most once a day (otherwise uses the last answer); does
    nothing when turned off or when running from source (version "dev")."""
    current = VERSION if current is None else current
    if not cfg.get("update_check", True) or parse_version(current) is None:
        return None, None
    now = time.time() if now is None else now
    last = cfg.get("update_checked")
    if isinstance(last, (int, float)) and 0 <= now - last < UPDATE_INTERVAL:
        return newer_release(cfg.get("update_latest"), current), None
    try:
        tag = (fetch or fetch_latest_tag)()
    except Exception:  # noqa: BLE001 - offline, rate limited, bad answer: try next start
        return newer_release(cfg.get("update_latest"), current), None
    return newer_release(tag, current), {"update_checked": now, "update_latest": tag}


def open_releases_page():
    import webbrowser
    try:
        webbrowser.open(RELEASES_URL)
    except Exception:  # noqa: BLE001
        pass


# ---------------------------------------------------------------- calibration
# Per-user thresholds that override GestureMouse's class defaults, with the range a saved
# value must be in to be used (a hand-edited settings file can't make clicking impossible).
CAL_LIMITS = {"PINCH_ON": (0.12, 0.5), "PINCH_OFF": (0.18, 0.7), "PRE_PINCH": (0.2, 0.8),
              "TRIG_ON": (0.12, 0.5), "TRIG_OFF": (0.16, 0.7)}


def _pct(xs, q):
    s = sorted(xs)
    return s[min(int(q * (len(s) - 1) + 0.5), len(s) - 1)]


def _clamp(v, lo, hi):
    return min(max(v, lo), hi)


def derive_thresholds(meas):
    """Per-user gesture thresholds from calibration measurements, in palm lengths like
    GestureMouse uses. meas: "open" = measure dicts of the relaxed open hand; "pinch_l" /
    "pinch_r" = the closest the thumb got to the index / middle tip in each pinch;
    "thumb_up" = thumb-to-index-base distances with the finger-gun thumb up; "thumb_down" =
    the closest reached in each trigger press. Returns (thresholds, problems): a gesture whose
    closed and open readings are too alike to separate safely is left at the defaults."""
    cal, problems = {}, []
    opn = meas.get("open") or []
    if opn:
        cal["palm"] = round(_pct([m["palm"] for m in opn], 0.5), 4)
    closed = list(meas.get("pinch_l") or []) + list(meas.get("pinch_r") or [])
    if opn and closed:
        relaxed = _pct([min(m["pinch_l"], m["pinch_r"]) for m in opn], 0.2)  # a low-ish open reading
        tight = _pct(closed, 0.8)  # (nearly) the loosest pinch must still click; one sloppy one is ignored
        gap = relaxed - tight
        # click a margin above the user's pinch (allowing for tracking jitter; never below 0.2:
        # hard to hit, never above 0.45: a half-closed hand mustn't click), release further
        # out but well inside the relaxed open hand, so moving around never holds the button.
        on = _clamp(tight + _clamp(0.2 * gap, 0.12, 0.2), 0.2, 0.45)
        off = min(_clamp(on + _clamp(0.12 * gap, 0.08, 0.15), on + 0.06, 0.65), relaxed - 0.10)
        # finger mode stops the cursor as the thumb approaches: between click and open hand
        pre = max(min(on + 0.3 * (relaxed - on), 0.75, relaxed - 0.12), on + 0.05)
        if tight > on - 0.03 or off < on + 0.05:
            problems.append("pinch")
        else:
            cal.update(PINCH_ON=round(on, 3), PINCH_OFF=round(off, 3), PRE_PINCH=round(pre, 3))
    ups, downs = meas.get("thumb_up") or [], meas.get("thumb_down") or []
    if ups and downs:
        up, down = _pct(ups, 0.2), _pct(downs, 0.8)
        gap = up - down
        on = _clamp(down + max(0.07, 0.3 * gap), 0.2, 0.45)
        off = min(_clamp(on + max(0.06, 0.15 * gap), on + 0.05, 0.65), up - 0.05)
        if down > on - 0.03 or off < on + 0.04:
            problems.append("trigger")
        else:
            cal.update(TRIG_ON=round(on, 3), TRIG_OFF=round(off, 3))
    return cal, problems


def apply_calibration(gm, cal):
    """Set saved per-user thresholds on the GestureMouse instance (overriding the class
    defaults). cal=None (or nothing valid) goes back to the defaults. Called from the window
    thread: holds the gesture lock, so the tracker never sees half-applied thresholds."""
    with gm.lock:
        _apply_calibration(gm, cal)


def _apply_calibration(gm, cal):
    for k in CAL_LIMITS:
        gm.__dict__.pop(k, None)
    if not isinstance(cal, dict):
        return
    vals = {k: float(v) for k, v in cal.items() if k in CAL_LIMITS and isinstance(v, (int, float))
            and not isinstance(v, bool) and CAL_LIMITS[k][0] <= v <= CAL_LIMITS[k][1]}
    for on, off in (("PINCH_ON", "PINCH_OFF"), ("TRIG_ON", "TRIG_OFF")):
        if on in vals and off in vals and vals[off] > vals[on]:
            setattr(gm, on, vals[on])
            setattr(gm, off, vals[off])
    if "PRE_PINCH" in vals:
        gm.PRE_PINCH = vals["PRE_PINCH"]


def is_calibrated(gm):
    return any(k in gm.__dict__ for k in CAL_LIMITS)


class CalibrationSession:
    """The calibration steps, fed with the tracker's hand measurements (state.measure) by the
    window. Hold steps record a still pose for HOLD seconds; press steps record the closest
    the fingers get in each of PRESSES pinches. No Tk in here, so it can be tested alone."""
    HOLD = 2.0
    PRESSES = 3
    STEPS = {"pinch": ("open", "pinch_l", "pinch_r"), "trigger": ("open", "thumb_up", "thumb_down")}
    KEY = {"pinch_l": ("pinch_l", "pinch_r"), "pinch_r": ("pinch_r", "pinch_l"), "thumb_down": ("thumb", None)}
    PRESS_AT = {"thumb_down": (0.72, 0.85)}  # (closed below, open again above) x the open reading
    TEXT = {  # title, instructions, hint when nothing happens for a while
        "open": ("Relax your hand",
                 "Hold your hand up, palm to the camera, open and relaxed - the way you'll hold it "
                 "to move the cursor. Keep it there for 2 seconds.",
                 "Open your hand, palm towards the camera."),
        "pinch_l": ("Pinch thumb + index, 3 times",
                    "Touch your thumb and index fingertips together, then open again. Pinch the way "
                    "you naturally would to click.",
                    "Not seeing a pinch yet: bring the fingertips fully together, then apart."),
        "pinch_r": ("Pinch thumb + middle, 3 times",
                    "Now the same with your middle finger (that's the right click).",
                    "Not seeing a pinch yet: touch thumb and middle fingertip, then open."),
        "thumb_up": ("Make a finger gun",
                     "Point your index finger up, other fingers curled, thumb sticking up. "
                     "Hold it for 2 seconds.",
                     "Index finger up, the other fingers curled into your palm."),
        "thumb_down": ("Press the trigger, 3 times",
                       "Lower your thumb onto the side of your index finger, then lift it again.",
                       "Not seeing it yet: press the thumb right down onto the index finger."),
    }

    def __init__(self, style="pinch"):
        self.steps = self.STEPS.get(style, self.STEPS["pinch"])
        self.i = 0
        self.data = {k: [] for k in ("open", "pinch_l", "pinch_r", "thumb_up", "thumb_down")}
        self.result = None  # (thresholds, problems) once done
        self.hint = ""
        self._new_step()

    def _new_step(self):
        self.held, self.prev_t, self.t0 = 0.0, None, None
        self.down, self.low, self.low_other, self.wrong = False, None, None, 0
        self.hint = ""

    @property
    def done(self):
        return self.i >= len(self.steps)

    @property
    def step(self):
        return None if self.done else self.steps[self.i]

    def progress(self):
        if self.done:
            return 1.0
        if self.step in self.KEY:
            return len(self.data[self.step]) / self.PRESSES
        return min(self.held / self.HOLD, 1.0)

    def _baseline(self):
        if self.step == "thumb_down":
            return _pct(self.data["thumb_up"], 0.5)
        return _pct([m[self.step] for m in self.data["open"]], 0.5)

    def feed(self, m):
        """One measurement (or None: no hand). Returns True when a step finished."""
        if self.done:
            return False
        if m is None:
            self.prev_t = None
            self.hint = "Show your hand to the camera."
            return False
        t = m.get("t", 0.0)
        if t == self.prev_t:
            return False  # same camera frame as last time
        dt = min(t - self.prev_t, 0.15) if self.prev_t is not None else 0.0
        self.prev_t = t
        self.t0 = t if self.t0 is None else self.t0
        step, slow = self.step, t - self.t0 > 12
        if step in ("open", "thumb_up"):
            good = m["fingers"] >= 3 if step == "open" else 1 <= m["fingers"] <= 2
            if not good:
                self.hint = self.TEXT[step][2]
                return False
            self.held += dt
            self.data[step].append(m if step == "open" else m["thumb"])
            self.hint = "Hold still..."
            if self.held < self.HOLD:
                return False
        else:
            key, other = self.KEY[step]
            base = self._baseline()
            v = m[key]
            lo, hi = self.PRESS_AT.get(step, (0.6, 0.8))
            if not self.down:
                if v < lo * base:
                    self.down, self.low, self.low_other = True, v, m[other] if other else None
            else:
                if v < self.low:
                    self.low, self.low_other = v, m[other] if other else None
                if v > hi * base:  # opened again: one pinch done
                    self.down = False
                    if self.low_other is not None and self.low_other < self.low:
                        self.wrong += 1  # the thumb went to the other finger
                    else:
                        self.data[step].append(self.low)
            n = len(self.data[step])
            if self.wrong and not n:
                self.hint = ("That looked like the " + ("middle" if step == "pinch_l" else "index")
                             + " finger - use the one shown above.")
            else:
                self.hint = (f"{n} of {self.PRESSES} done" + (". " + self.TEXT[step][2]
                                                          if slow and not n else ""))
            if n < self.PRESSES:
                return False
        self.i += 1
        self._new_step()
        if self.done:
            self.result = derive_thresholds(self.data)
        return True


# ---------------------------------------------------------------- shared state
class AppState:
    """Shared between the tracking thread, the tray menu and the global hotkey."""

    def __init__(self, show_preview, hand="Right"):
        self.paused = False
        self.show_preview = show_preview  # OpenCV camera window (--window mode only)
        self.publish = False   # the app window wants camera pictures
        self.frame = None      # latest annotated camera picture (RGB) for the app window
        self.fps = 0.0
        self.lag_ms = 0.0      # frame arrival to mouse update, smoothed (shown next to fps)
        self.hand = hand       # "Right" or "Left"
        self.quit = False
        self.calibrating = False  # the window is calibrating: no mouse control
        self.measure = None       # latest GestureMouse.measure() of the hand (+ "t"), for calibration
        self.update_tag = None    # newer release to offer in the tray menu, set by the window
        self.error = None         # why tracking stopped, if it stopped because of an error
        self.indicator = False    # on-screen status badge on (app setting), set by the window
        self.on_change = lambda: None  # set by the UI/tray to refresh their display

    def toggle_pause(self):
        self.paused = not self.paused
        self.on_change()


def _win_ctrl_alt_down():
    """Windows: are Ctrl and Alt really held right now?"""
    import ctypes
    u = ctypes.windll.user32
    return bool(u.GetAsyncKeyState(0x11) & 0x8000) and bool(u.GetAsyncKeyState(0x12) & 0x8000)


def _win_hotkey(state):
    """Windows: Ctrl+Alt+H registered with the system (RegisterHotKey). Unlike a keyboard
    hook it doesn't see every key typed in every app (no typing lag while the app is busy,
    nothing for antivirus to mistake for a keylogger) and can't get stuck after
    Ctrl+Alt+Del. Returns the thread, or None if another app already took Ctrl+Alt+H."""
    import ctypes
    from ctypes import wintypes
    ready, result = threading.Event(), {}

    def run():
        try:
            u = ctypes.WinDLL("user32", use_last_error=True)
            u.RegisterHotKey.argtypes = (wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT)
            u.GetMessageW.argtypes = (ctypes.POINTER(wintypes.MSG), wintypes.HWND,
                                      wintypes.UINT, wintypes.UINT)
            # MOD_ALT | MOD_CONTROL | MOD_NOREPEAT, the H key: WM_HOTKEY arrives on this thread
            result["ok"] = bool(u.RegisterHotKey(None, 1, 0x0001 | 0x0002 | 0x4000, 0x48))
        except Exception:  # noqa: BLE001
            result["ok"] = False
        finally:
            ready.set()
        if not result["ok"]:
            return
        msg = wintypes.MSG()
        while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == 0x0312 and not result.get("gave_up"):  # WM_HOTKEY
                state.toggle_pause()

    t = threading.Thread(target=run, daemon=True, name="hotkey")
    t.start()
    if not ready.wait(2.0):
        result["gave_up"] = True  # too slow: the keyboard listener takes over
        return None
    return t if result["ok"] else None


def start_hotkey(state, mods_down=None):
    """Ctrl+Alt+H pauses/resumes from anywhere, even if hand control misbehaves.
    Matches the physical H key: with Ctrl held, many systems report it as a control
    character rather than "h", which pynput's GlobalHotKeys doesn't always recognise.
    mods_down() (default on Windows: ask the OS) double-checks Ctrl and Alt are really held:
    after Ctrl+Alt+Del or locking the screen their key-up never reaches us, and every "h"
    typed afterwards would otherwise toggle pause."""
    if mods_down is None and sys.platform == "win32":
        hk = _win_hotkey(state)
        if hk is not None:
            return hk
        mods_down = _win_ctrl_alt_down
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

    def really_held():
        try:
            return mods_down is None or mods_down()
        except Exception:  # noqa: BLE001 - can't tell: trust what we saw
            return True

    def on_press(key):
        if is_h(key):
            if "h" not in held and held & ctrl and held & alt:
                if really_held():
                    state.toggle_pause()
                else:  # their key-up was swallowed (secure desktop): forget them
                    held.difference_update(ctrl | alt)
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
IDLE_AFTER = 3.0      # seconds without the hand before tracking slows down to save power
IDLE_INTERVAL = 0.1   # ...to this many seconds per frame; full speed again once a hand shows
PREVIEW_INTERVAL = 1 / 15  # the app window's camera picture is updated at most this often
CAMERA_TIMEOUT = 3.0  # a camera silent this long is closed and opened again
CAMERA_RETRY = 2.0    # seconds between attempts to open a missing / busy camera
BOUNDS_EVERY = 3.0    # seconds between checks for monitors being plugged in or rearranged
TRACKER_MAX_ERRORS = 30  # unexpected errors in a row before tracking gives up (and says why)


def pick_hand(result, hand):
    for i, handed in enumerate(result.handedness):
        if handed[0].category_name == hand:
            return result.hand_landmarks[i]
    return None


class HandTracker:
    """Finds the wanted hand (Right/Left) in each frame, as cheaply as it safely can.

    A model looking for 2 hands tells the hands apart, so the other hand is never mistaken for
    this one, but while only one hand is in view it runs its palm detector on every frame,
    searching for the second: about twice the work (and lag) of following one hand. So once
    the 2-hand model has seen only the wanted hand for a few frames, a 1-hand model follows
    it. As soon as that one loses it or ends up on the other hand, the 2-hand model takes over
    again, on that same frame."""
    SOLO_AFTER = 5  # frames with only the wanted hand in view before switching

    def __init__(self, make):
        self.duo = make(2)
        try:
            self.solo = make(1)
        except Exception as e:  # noqa: BLE001 - the 2-hand model alone still works
            print(f"1-hand model unavailable: {e}", file=sys.stderr)
            self.solo = None
        self.use_solo, self.alone = False, 0

    def find(self, image, ts, hand):
        if self.use_solo:
            lm = pick_hand(self.solo.detect_for_video(image, ts), hand)
            if lm is not None:
                return lm
            self.use_solo, self.alone = False, 0
        result = self.duo.detect_for_video(image, ts)
        lm = pick_hand(result, hand)
        self.alone = self.alone + 1 if lm is not None and len(result.hand_landmarks) == 1 else 0
        if self.alone >= self.SOLO_AFTER and self.solo is not None:
            self.use_solo = True
        return lm

    def close(self):
        for m in (self.duo, self.solo):
            if m is not None:
                m.close()


PREVIEW_W = 352  # width of the app window's camera picture


def preview_picture(frame, lm, gm, fps):
    """Small annotated RGB picture of the (mirrored, BGR) camera frame for the app window."""
    h, w = frame.shape[:2]
    view = cv2.resize(frame, (PREVIEW_W, int(PREVIEW_W * h / w)),
                      interpolation=cv2.INTER_AREA)  # draw small: cheaper
    draw(view, lm, gm.state, False, None, fps,
         gm.scroll_ref if gm.state == "scroll" else None, gm.SCROLL_DEADZONE, label=False,
         edge=gm.EDGE if gm.mode == "relative" or gm.game else 0.0, gliding=gm.gliding)
    return cv2.cvtColor(view, cv2.COLOR_BGR2RGB)


def run_tracker(args, state, gm, cap, landmarker, tray_mode):
    """Read the camera and drive the mouse until state.quit is set.
    In tray mode, closing the camera window only hides it; otherwise it quits.
    A camera that is missing, busy or stops sending (unplugged, laptop asleep) is retried
    every CAMERA_RETRY seconds; an unexpected error lets go of the buttons and carries on."""
    last_ts, fps, t_prev = 0, 0.0, time.monotonic()
    seen_at = last_preview = bounds_at = t_prev  # hand last seen / last preview / monitors checked
    fail_since = None
    retry_at = 0.0  # next attempt to open the camera
    errors = 0      # unexpected errors in a row
    window_open = close_check = False
    grab = FrameGrabber(cap) if cap is not None else None
    seq = 0

    def camera_gone():
        """No camera: let go of everything and say so (status line / tray)."""
        gm.release_all()
        state.frame = None
        if gm.state != "no camera":
            gm.state = "no camera"
            print(f"Camera {args.camera} not available; trying again every {CAMERA_RETRY:.0f} s.",
                  file=sys.stderr)
            state.on_change()

    def blank_window(text):
        """Window mode: a window with a message, so "p" can resume and "q" can quit.
        Returns False if the user asked to quit."""
        nonlocal window_open
        blank = np.zeros((480, 640, 3), np.uint8)
        cv2.putText(blank, text, (40, 240), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 165, 255), 2)
        cv2.imshow(WINDOW, blank)
        window_open = True
        key = cv2.waitKey(100) & 0xFF
        if key in (ord("q"), 27):
            return False
        if key == ord("p"):
            state.toggle_pause()
        return True

    try:
        while not state.quit:
            try:
                # Paused: let go of the camera so its light turns off.
                if state.paused:
                    gm.release_all()
                    if grab is not None:
                        grab.release()
                        grab = cap = None
                    state.frame = None
                    state.fps = fps = 0.0  # on resume: "Starting camera", not the last gesture
                    retry_at = 0.0  # on resume, try the camera straight away
                    if not tray_mode and state.show_preview:
                        if not blank_window("PAUSED - press p to resume"):
                            break
                        continue
                    if window_open:
                        cv2.destroyWindow(WINDOW)
                        window_open = close_check = False
                        cv2.waitKey(1)
                    time.sleep(0.1)
                    continue
                if cap is None:
                    if time.monotonic() < retry_at:
                        if not tray_mode and state.show_preview:
                            if not blank_window("NO CAMERA - retrying (q = quit)"):
                                break
                        else:
                            time.sleep(0.1)
                        continue
                    cap = open_camera(args.camera, tries=1)
                    if cap is None:
                        retry_at = time.monotonic() + CAMERA_RETRY
                        camera_gone()
                        continue
                    grab, seq = FrameGrabber(cap), 0
                    gm.resume = True  # don't jump if the real mouse was used meanwhile
                    if gm.state == "no camera":
                        gm.state = "no hand"
                        state.on_change()
                    fail_since = None
                    seen_at = t_prev = time.monotonic()

                ok, frame, seq = grab.read(seq)
                now = time.monotonic()
                if not ok or frame is None:
                    # Cameras sometimes drop a frame (or need a moment to start); only give up
                    # on this one if it stays silent, then keep trying to open it again.
                    gm.lost(now)
                    if fail_since is None:
                        fail_since = now
                    elif now - fail_since > CAMERA_TIMEOUT:
                        grab.release()
                        grab = cap = None
                        fail_since = None
                        retry_at = now + CAMERA_RETRY
                        camera_gone()
                    continue
                fail_since = None

                # Monitors plugged in / unplugged / rearranged while running.
                if now - bounds_at > BOUNDS_EVERY:
                    bounds_at = now
                    b = desktop_bounds(0, 0)
                    if b[2] > 0 and b[3] > 0 and tuple(b) != (gm.bx, gm.by, gm.bw, gm.bh):
                        gm.set_bounds(tuple(b))

                frame = cv2.flip(frame, 1)  # mirror view; MediaPipe expects this for handedness
                h, w = frame.shape[:2]
                gm.aspect = w / h
                ts = max(int(now * 1000), last_ts + 1)  # must strictly increase for VIDEO mode
                last_ts = ts

                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                lm = landmarker.find(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), ts, state.hand)

                state.measure = dict(gm.measure(lm), t=now) if lm else None
                if state.calibrating:  # setting up in the window: measure only, no mouse control
                    gm.release_all()
                    gm.resume = True
                    gm.state = "calibrating" if lm else "no hand"
                elif lm:
                    gm.update(lm, now)
                else:
                    gm.lost(now)

                lag = (time.monotonic() - grab.frame_t) * 1000  # waiting for the tracker + tracking
                state.lag_ms = 0.9 * state.lag_ms + 0.1 * lag if state.lag_ms else lag
                fps = 0.9 * fps + 0.1 / max(now - t_prev, 1e-3)
                t_prev = now
                state.fps = fps

                # Nobody's hand in view for a while (and no camera picture on screen): look less often.
                if lm or state.calibrating or state.publish or state.show_preview:
                    seen_at = now
                grab.idle = IDLE_INTERVAL if now - seen_at > IDLE_AFTER else 0.0

                if state.publish and now - last_preview >= PREVIEW_INTERVAL:  # picture for the app window
                    last_preview = now
                    state.frame = preview_picture(frame, lm, gm, fps)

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
                errors = 0
            except Exception as e:  # noqa: BLE001 - never leave a button held or die silently
                errors += 1
                import traceback
                traceback.print_exc()
                try:
                    gm.release_all()
                    gm.resume = True
                except Exception:  # noqa: BLE001
                    pass
                if errors >= TRACKER_MAX_ERRORS:  # not a glitch: stop and tell the user why
                    state.error = f"Hand tracking stopped because of an error:\n{type(e).__name__}: {e}"
                    break
                time.sleep(0.05)
    finally:
        state.quit = True
        try:
            gm.release_all()
        finally:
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

    def radio(label, kind, value, current):
        return Item(label, lambda i, it: post(kind, value), checked=lambda it: current() == value, radio=True)

    def speed_item(label, table, attr):
        return Item(label, lambda i, it: post(attr, table[label]),
                    checked=lambda it: abs(getattr(gm, attr) - table[label]) < 1e-6, radio=True)

    return pystray.Icon(
        "GhostMouse", tray_image(state.paused), APP_NAME,
        menu=Menu(
            Item("Open Ghost Mouse", lambda i, it: post("show"), default=True),
            Item(lambda it: "Resume  (Ctrl+Alt+H)" if state.paused else "Pause  (Ctrl+Alt+H)",
                 lambda i, it: post("pause")),
            Menu.SEPARATOR,
            Item("Hand", Menu(radio("Right hand", "hand", "Right", lambda: state.hand),
                              radio("Left hand", "hand", "Left", lambda: state.hand))),
            Item("Move with", Menu(radio("Whole hand", "pointer", "hand", lambda: gm.pointer),
                                   radio("Index finger (wrist resting)", "pointer", "finger",
                                         lambda: gm.pointer))),
            Item("Cursor speed", Menu(*[speed_item(n, SPEEDS, "speed") for n in SPEEDS])),
            Menu.SEPARATOR,
            Item("Gestures", Menu(radio("Pinch (everyday)", "style", "pinch", lambda: gm.style),
                                  radio("Finger gun (games)", "style", "trigger", lambda: gm.style))),
            Item("Game mode", lambda i, it: post("game", not gm.game), checked=lambda it: gm.game,
                 enabled=RAW_MOUSE),
            Item("Scroll speed", Menu(*[speed_item(n, SCROLL_SPEEDS, "scroll_speed") for n in SCROLL_SPEEDS])),
            Item("Status badge on screen", lambda i, it: post("indicator", not state.indicator),
                 checked=lambda it: state.indicator),
            Item("Start when computer starts", lambda i, it: post("autostart", not autostart_enabled()),
                 checked=lambda it: autostart_enabled()),
            Item("Calibrate...", lambda i, it: post("calibrate")),
            Menu.SEPARATOR,
            Item(lambda it: f"Download update ({state.update_tag})", lambda i, it: post("download"),
                 visible=lambda it: bool(state.update_tag)),
            Item("Quit Ghost Mouse", lambda i, it: post("quit")),
        ))


# ---------------------------------------------------------------- app window
# One line each (the first-run tour explains more). The window highlights the row of the
# gesture it is seeing right now: GUIDE_ROW maps the engine's state to a row.
GESTURES_TRIGGER = [
    ("Finger gun, move it", "Aim / move the cursor."),
    ("Thumb down on index", "Left button (hold to shoot)."),
    ("Middle finger up too", "Right button (aim sights)."),
    ("Index + pinky up, tilt", "Scroll (switch weapons)."),
    ("Make a fist", "Freeze, move hand back."),
    ("Hand at the side edge", "Keep turning that way."),
]

GESTURES = [
    ("Open hand, move it", "Move. Flick to go far."),
    ("Pinch thumb + index", "Click. Hold to drag."),
    ("Pinch thumb + middle", "Right click."),
    ("Peace sign, tilt", "Scroll up / down / sideways."),
    ("Make a fist", "Freeze, move hand back."),
    ("Hand at the side edge", "Glide on to the next screen."),
]

GUIDE_ROW = {"move": 0, "aim": 0, "click": 1, "drag": 1, "shoot": 1, "right click": 2,
             "aim (right)": 2, "scroll": 3, "clutch (fist)": 4, "gliding": 5}

TOUR = {  # first-run quick tour: the essentials, before calibrating
    "pinch": [
        ("Move", "Palm to the camera, move your hand like on a trackpad. "
                 "Slow is precise, a flick goes far."),
        ("Click", "Pinch thumb + index (keep pinching to drag). Thumb + middle = right click."),
        ("Scroll", "Peace sign, then tilt your hand up or down and hold."),
        ("Re-center", "Make a fist: the cursor stays put while you move your hand back."),
    ],
    "trigger": [
        ("Aim", "Point your index finger like a finger gun, thumb up, and move it."),
        ("Shoot", "Press your thumb down onto the index finger (held = button held). "
                  "Middle finger up too = right button."),
        ("Scroll", "Index + pinky up, then tilt and hold."),
        ("Re-center", "Make a fist: the cursor stays put while you move your hand back."),
    ],
}

STATUS_TEXT = {
    "move": "Tracking", "click": "Click", "drag": "Dragging", "right click": "Right click",
    "scroll": "Scrolling", "clutch (fist)": "Cursor frozen (fist)", "no hand": "No hand in view",
    "aim": "Aiming", "shoot": "Left button down", "aim (right)": "Right button down",
    "calibrating": "Setting up", "gliding": "Gliding to the edge",
    "no camera": "Camera not found or in use - retrying",
}


def _mix(c1, c2, t):
    """Colour t of the way from c1 to c2 ("#rrggbb")."""
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(a, b))


def ui_scale(root):
    """How many times bigger than at 100 % display scaling (96 dpi) to draw sizes given in
    pixels. Tk enlarges text by itself (font sizes are in points) but not pixel sizes, so on
    Windows at 150 % the text no longer fit its boxes and was cut off. 1.0 at normal DPI."""
    try:
        s = float(root.tk.call("tk", "scaling")) * 72 / 96
    except Exception:  # noqa: BLE001
        return 1.0
    return min(s, 3.0) if s >= 1.15 else 1.0


class StatusBadge:
    """Optional tiny always-on-top badge in the bottom-right screen corner that shows what
    the hand is doing while the window is hidden. It must never take focus or catch clicks:
    on Windows it is made click-through (WS_EX_TRANSPARENT) and never activated; elsewhere
    the window manager ignores it (override-redirect), it is small and out of the way."""

    H = 34
    KEY = "#010203"  # Windows: this colour is see-through (the pill's rounded corners)

    def __init__(self, root, font, scale=1.0):
        import tkinter as tk
        self.root, self.shown, self.drawn = root, False, None
        self.s = scale
        self.H = round(self.H * scale)
        self.top = top = tk.Toplevel(root)
        top.withdraw()
        top.overrideredirect(True)
        self.win = sys.platform == "win32"
        bg = self.KEY if self.win else "#0d0e14"
        try:
            top.attributes("-topmost", True)
            if self.win:
                top.attributes("-transparentcolor", bg)
        except tk.TclError:
            pass
        self.canvas = tk.Canvas(top, width=120, height=self.H, bg=bg, highlightthickness=0, bd=0)
        self.canvas.pack()
        self.font = font
        self._place(120)
        if self.win:
            # Mapped once (see-through), then shown / hidden by transparency only: mapping
            # a window again could activate it and take the focus from a game.
            top.attributes("-alpha", 0.0)
            top.deiconify()
            top.update_idletasks()
            self._click_through()

    def _click_through(self):
        try:
            import ctypes
            u = ctypes.WinDLL("user32")  # own copy: argtypes here don't affect pynput's calls
            P = ctypes.c_void_p
            u.GetParent.argtypes, u.GetParent.restype = (P,), P
            get = getattr(u, "GetWindowLongPtrW", u.GetWindowLongW)  # 32-bit Windows: no ...Ptr
            put = getattr(u, "SetWindowLongPtrW", u.SetWindowLongW)
            get.argtypes, get.restype = (P, ctypes.c_int), ctypes.c_ssize_t
            put.argtypes, put.restype = (P, ctypes.c_int, ctypes.c_ssize_t), ctypes.c_ssize_t
            # Tk draws in a child window; the top-level window (its parent) gets the styles
            hwnd = u.GetParent(self.top.winfo_id()) or self.top.winfo_id()
            GWL_EXSTYLE, LAYERED, TRANSPARENT, TOOL, NOACTIVATE = -20, 0x80000, 0x20, 0x80, 0x8000000
            style = get(hwnd, GWL_EXSTYLE)
            put(hwnd, GWL_EXSTYLE, style | LAYERED | TRANSPARENT | TOOL | NOACTIVATE)
        except Exception:  # noqa: BLE001 - cosmetic
            pass

    def show(self, text, color):
        if not self.shown:
            if self.win:
                self.top.attributes("-alpha", 0.92)
            else:
                self.top.deiconify()
            self.shown = True
        if self.drawn == (text, color):
            return
        self.drawn = (text, color)
        c, H = self.canvas, self.H
        px = self._px
        W = int(self.root.tk.call("font", "measure", self.font, text)) + px(46)
        c.configure(width=W)
        self._place(W)
        c.delete("all")
        fill, edge = _mix("#0d0e14", color, 0.22), _mix("#0d0e14", color, 0.6)
        r = H // 2
        for x in (0, W - H):  # rounded pill: two circles and a rectangle
            c.create_oval(x + 1, 1, x + H - 2, H - 2, fill=fill, outline=edge)
        c.create_rectangle(r, 1, W - r, H - 2, fill=fill, outline="")
        c.create_line(r, 1, W - r, 1, fill=edge)
        c.create_line(r, H - 2, W - r, H - 2, fill=edge)
        c.create_oval(px(13), r - px(5), px(23), r + px(5), fill=color, outline="")
        c.create_text(px(31), r, text=text, anchor="w", fill="#e9eaf2", font=self.font)

    def _px(self, n):
        return round(n * self.s)

    def _place(self, w):
        """Bottom-right corner of the main screen, above the taskbar."""
        x = self.root.winfo_screenwidth() - w - self._px(18)
        y = self.root.winfo_screenheight() - self.H - self._px(64)
        self.top.geometry(f"{w}x{self.H}+{x}+{y}")

    def hide(self):
        if not self.shown:
            return
        if self.win:
            self.top.attributes("-alpha", 0.0)
        else:
            self.top.withdraw()
        self.shown = False

    def destroy(self):
        try:
            self.top.destroy()
        except Exception:  # noqa: BLE001
            pass


class ControlPanel:
    """The Ghost Mouse window. Runs on the main thread (Tk requires it). The tracking loop
    and the tray talk to it only through the post() queue and shared state.

    Layout: a header with the live status and a big Pause button; on the left the camera
    picture and the everyday settings (hand, move with, speed); on the right a "Gestures"
    page (the gesture being recognised lights up) and a "Settings" page with the rest.
    The first-run tour and calibration take the place of the right-hand pages."""

    BG, PANEL, LINE, TEXT, MUTED = "#0d0e14", "#161823", "#2a2e42", "#e9eaf2", "#9a9fb8"
    ACCENT, OK, WARN, BLUE = "#7c6cff", "#36d6b5", "#f5a524", "#4cc2ff"
    CAM_W, CAM_H = PREVIEW_W, PREVIEW_W * 3 // 4  # camera picture box (fixed: no jumping)
    SIDE_W = 384  # right-hand pages

    def __init__(self, state, gm, has_tray, start_hidden):
        import queue
        import tkinter as tk
        from tkinter import ttk
        self.tk, self.ttk = tk, ttk
        self.state, self.gm, self.has_tray = state, gm, has_tray
        self.queue = queue.Queue()
        self.tray = None
        self.photo = self.shown = None
        self.cal = None  # CalibrationSession while measuring
        self.update_tag = None  # newer release, if any (see check_updates)
        self.badge = None  # StatusBadge, when turned on
        self._status_drawn = self._guide_lit = None
        cfg = load_settings()
        state.indicator = cfg.get("indicator") is True  # a hand-edited "false" must not count
        # first launch: offer the tour + calibration as soon as the window is on screen
        self.cal_pending = not cfg.get("setup_done") and not cfg.get("calibration")

        self.root = root = tk.Tk()
        # Windows at 125-200 % display scaling: draw pixel sizes bigger too (fonts already are)
        self.s = ui_scale(root)
        if self.s != 1.0:
            global PREVIEW_W
            PREVIEW_W = self.px(ControlPanel.CAM_W)  # the tracker makes pictures this wide
            self.CAM_W, self.CAM_H = PREVIEW_W, PREVIEW_W * 3 // 4
            self.SIDE_W = self.px(ControlPanel.SIDE_W)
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
        # Space pauses / resumes (unless a focused button or box wants the Space itself).
        # Mouse clicks give the focus back to the window so Space keeps meaning "pause".
        root.bind("<space>", self._space)
        root.bind("<ButtonRelease-1>", lambda e: root.after_idle(self._refocus), add="+")
        if start_hidden and has_tray:
            root.withdraw()
        self.refresh()
        root.after(40, self.poll)
        root.after(3000, self.check_updates)

    # ---------------------------------------------------------- look
    def px(self, n):
        """n pixels at 100 % display scaling, in real pixels."""
        return round(n * self.s)

    def font(self, size=10, bold=False, underline=False):
        win = sys.platform == "win32"
        return ("Segoe UI" if win else "Helvetica", size if win else size + 1,
                " ".join(w for w, on in (("bold", bold), ("underline", underline)) if on) or "normal")

    def _style(self):
        st = self.ttk.Style(self.root)
        try:
            st.theme_use("clam")
        except Exception:  # noqa: BLE001
            pass
        B, P, L, T, M, A = self.BG, self.PANEL, self.LINE, self.TEXT, self.MUTED, self.ACCENT
        HOVER = "#262a3d"
        st.configure(".", background=B, foreground=T, fieldbackground=P, bordercolor=L, font=self.font())
        st.configure("Panel.TFrame", background=P)
        st.configure("Panel.TLabel", background=P, foreground=T)
        st.configure("Muted.TLabel", background=P, foreground=M)
        st.configure("Bar.TLabel", background=B, foreground=M)
        st.configure("Head.TLabel", background=B, foreground=T, font=self.font(15, True))
        st.configure("Section.TLabel", background=P, foreground=T, font=self.font(10, True))
        px = self.px
        st.configure("TButton", background=P, foreground=T, bordercolor=L, padding=(px(10), px(4)),
                     focuscolor=A)
        st.map("TButton", background=[("disabled", P), ("active", HOVER)],
               foreground=[("disabled", "#5c6078")], bordercolor=[("disabled", "#22253a")])
        st.configure("Accent.TButton", background=A, foreground="white", bordercolor=A)
        st.map("Accent.TButton", background=[("active", "#6b5bf0")])
        st.configure("Big.TButton", background=A, foreground="white", bordercolor=A, padding=(px(18), px(6)),
                     font=self.font(11, True))
        st.map("Big.TButton", background=[("active", "#6b5bf0")])
        st.configure("Resume.TButton", background=self.WARN, foreground="#1a1206", bordercolor=self.WARN,
                     padding=(px(18), px(6)), font=self.font(11, True))
        st.map("Resume.TButton", background=[("active", "#ffb948")])
        st.configure("Tab.TButton", background=P, foreground=M, bordercolor=P, lightcolor=P,
                     darkcolor=P, padding=(px(14), px(5)), font=self.font(10, True))
        st.map("Tab.TButton", background=[("active", HOVER)], foreground=[("active", T)],
               lightcolor=[("active", HOVER)], darkcolor=[("active", HOVER)])
        on = _mix(P, A, 0.25)
        st.configure("TabOn.TButton", background=on, foreground=T, bordercolor=A, lightcolor=on,
                     darkcolor=on, padding=(px(14), px(5)), font=self.font(10, True))
        st.map("TabOn.TButton", background=[("active", on)])
        st.configure("TCheckbutton", background=P, foreground=T, indicatorbackground=B,
                     indicatorforeground="white", indicatorcolor=B, focuscolor=P,
                     indicatorsize=px(10))
        st.map("TCheckbutton", indicatorcolor=[("selected", A)], indicatorbackground=[("selected", A)],
               background=[("active", P)], foreground=[("disabled", "#5c6078")])
        st.configure("Bar.TCheckbutton", background=B, foreground=M)
        st.map("Bar.TCheckbutton", background=[("active", B)])
        st.configure("Horizontal.TScale", background=P, troughcolor=B, arrowsize=px(14),
                     sliderlength=px(30))
        st.configure("Title.TLabel", background=P, foreground=T, font=self.font(13, True))
        st.configure("Hint.TLabel", background=P, foreground=self.OK)
        st.configure("Cal.Horizontal.TProgressbar", troughcolor=B, background=A, bordercolor=L,
                     lightcolor=A, darkcolor=A)

    def _build(self):
        tk, ttk, root = self.tk, self.ttk, self.root
        root.columnconfigure(0, weight=1)

        # header: name, live status, Pause
        top = ttk.Frame(root, padding=(16, 12, 16, 10))
        top.grid(row=0, column=0, columnspan=2, sticky="ew")
        ttk.Label(top, text=APP_NAME, style="Head.TLabel").pack(side="left")
        self.pause_btn = ttk.Button(top, text="Pause", style="Big.TButton", width=8, command=self.toggle_pause)
        self.pause_btn.pack(side="right")
        self.pill = tk.Canvas(top, width=10, height=self.px(30), bg=self.BG, highlightthickness=0, bd=0)
        self.pill.pack(side="right", padx=(0, 12))

        # "Update available" banner, shown by show_update() when there is a newer release
        self.banner = tk.Frame(root, bg=_mix(self.BG, self.ACCENT, 0.18))
        self.update_link = tk.Label(self.banner, text="", bg=self.banner["bg"], fg=self.TEXT,
                                    cursor="hand2", font=self.font(10, underline=True), pady=5)
        self.update_link.pack(side="left", padx=12)
        self.update_link.bind("<Button-1>", lambda e: open_releases_page())

        # left: camera + everyday settings
        left = ttk.Frame(root, style="Panel.TFrame", padding=12)
        left.grid(row=2, column=0, sticky="nsew", padx=(16, 6), pady=(0, 10))
        box = tk.Frame(left, bg="#000000", width=self.CAM_W, height=self.CAM_H)
        box.pack()
        box.pack_propagate(False)
        self.preview = tk.Label(box, bg="#000000", fg=self.MUTED, text="", font=self.font(10),
                                justify="center", wraplength=self.CAM_W - self.px(40))
        self.preview.pack(fill="both", expand=True)
        row = ttk.Frame(left, style="Panel.TFrame")
        row.pack(fill="x", pady=(6, 4))
        self.show_cam = tk.BooleanVar(value=True)
        ttk.Checkbutton(row, text="Show camera", variable=self.show_cam,
                        command=self.refresh).pack(side="left")
        self.fps_label = ttk.Label(row, text="", style="Muted.TLabel")
        self.fps_label.pack(side="right")

        grid = ttk.Frame(left, style="Panel.TFrame")
        grid.pack(fill="x", pady=(6, 0))
        grid.columnconfigure(1, weight=1)

        def label(r, text):
            ttk.Label(grid, text=text, style="Section.TLabel").grid(row=r, column=0, sticky="w",
                                                                    padx=(0, 12), pady=4)

        def seg(r, items, cmd):
            f = ttk.Frame(grid, style="Panel.TFrame")
            f.grid(row=r, column=1, sticky="w", pady=4)
            btns = {}
            for key, text in items:
                b = ttk.Button(f, text=text, command=lambda k=key: cmd(k))
                b.pack(side="left", padx=(0, 6))
                btns[key] = b
            return btns

        label(0, "Hand")
        self.hand_var = tk.StringVar(value=self.state.hand)
        self.hand_btns = seg(0, (("Right", "Right hand"), ("Left", "Left hand")), self.set_hand)
        self._show_hand()
        label(1, "Move with")
        self.ptr_btns = seg(1, (("hand", "Whole hand"), ("finger", "Index finger")), self.set_pointer)
        self.ptr_hint = ttk.Label(grid, text="", style="Muted.TLabel", wraplength=self.CAM_W - self.px(8),
                                  justify="left")
        self.ptr_hint.grid(row=2, column=0, columnspan=2, sticky="w", pady=(0, 6))
        self._show_pointer()
        label(3, "Speed")
        self.speed_var = tk.DoubleVar(value=self.gm.speed)
        self._slider(grid, 3, self.speed_var, 0.4, 2.5, "speed")

        # right: Gestures / Settings pages (and the setup panel in their place)
        right = ttk.Frame(root, style="Panel.TFrame")
        right.grid(row=2, column=1, sticky="nsew", padx=(6, 16), pady=(0, 10))
        right.rowconfigure(1, weight=1)
        right.columnconfigure(0, weight=1)
        self.right = right
        tabs = ttk.Frame(right, style="Panel.TFrame", padding=(12, 12, 12, 0))
        tabs.grid(row=0, column=0, sticky="ew")
        self.tabs = tabs
        self.tab_btns = {}
        for key, text in (("gestures", "Gestures"), ("settings", "Settings")):
            b = ttk.Button(tabs, text=text, style="Tab.TButton", command=lambda k=key: self.show_tab(k))
            b.pack(side="left", padx=(0, 4))
            self.tab_btns[key] = b
        self.pages = {k: ttk.Frame(right, style="Panel.TFrame", padding=(14, 10, 14, 12))
                      for k in ("gestures", "settings")}
        self.side = self.pages["settings"]  # (older name: the settings)
        # calibration / first-run tour: shown in place of the pages (camera stays visible)
        self.calib = ttk.Frame(right, style="Panel.TFrame", padding=14)

        self._build_settings(self.pages["settings"])
        self._build_gestures(self.pages["gestures"])

        bottom = ttk.Frame(root, padding=(16, 0, 16, 12))
        bottom.grid(row=3, column=0, columnspan=2, sticky="ew")
        hint = "Space or Ctrl+Alt+H: pause / resume"
        if self.has_tray:
            hint += "  \u00b7  Closing keeps it running in the tray"
        ttk.Label(bottom, text=hint, style="Bar.TLabel").pack(side="left")
        ttk.Button(bottom, text="Quit", command=self.quit).pack(side="right")

        # The right side keeps one size whatever is showing (pages, tour, calibration).
        root.update_idletasks()
        need = max(p.winfo_reqheight() for p in self.pages.values())
        right.configure(width=self.SIDE_W, height=max(need + tabs.winfo_reqheight(),
                                                       left.winfo_reqheight()))
        right.grid_propagate(False)
        self.show_tab("gestures")

    def _build_gestures(self, page):
        tk = self.tk
        self.guide = page
        self.guide_rows = []
        self.guide_head = self.ttk.Label(page, text="", style="Muted.TLabel")
        self.guide_head.pack(anchor="w", pady=(0, 6))
        for _ in range(len(GESTURES)):
            f = tk.Frame(page, bg=self.PANEL)
            f.pack(fill="x", pady=1)
            bar = tk.Frame(f, bg=self.PANEL, width=self.px(3))
            bar.pack(side="left", fill="y")
            name = tk.Label(f, bg=self.PANEL, fg=self.TEXT, font=self.font(10, True), anchor="w", padx=8)
            name.pack(side="top", fill="x", pady=(5, 0))
            what = tk.Label(f, bg=self.PANEL, fg=self.MUTED, font=self.font(10), anchor="w", padx=8)
            what.pack(side="top", fill="x", pady=(0, 5))
            self.guide_rows.append((f, bar, name, what))
        self._show_style()

    def _build_settings(self, page):
        tk, ttk = self.tk, self.ttk
        W = self.SIDE_W - self.px(30)

        def head(text, top=12):
            f = ttk.Frame(page, style="Panel.TFrame")
            f.pack(fill="x", pady=(top, 4))
            ttk.Label(f, text=text, style="Section.TLabel").pack(side="left")
            return f

        head("Gesture style", top=0)
        sty_row = ttk.Frame(page, style="Panel.TFrame")
        sty_row.pack(anchor="w")
        self.style_btns = {}
        for key, text in (("pinch", "Pinch (everyday)"), ("trigger", "Finger gun (games)")):
            b = ttk.Button(sty_row, text=text, command=lambda k=key: self.set_style(k))
            b.pack(side="left", padx=(0, 6))
            self.style_btns[key] = b
        self.game_var = tk.BooleanVar(value=self.gm.game)
        gcb = ttk.Checkbutton(page, text="Game mode (for 3D games)",
                              variable=self.game_var, command=lambda: self.set_game(self.game_var.get()))
        gcb.pack(anchor="w", pady=(8, 0))
        ttk.Label(page, text="Turns the in-game camera like a real mouse, with steady speed "
                  "(no acceleration)." if RAW_MOUSE else "Not available on this computer.",
                  style="Muted.TLabel",
                  wraplength=W - self.px(28)).pack(anchor="w", padx=(20, 0))
        if not RAW_MOUSE:
            gcb.state(["disabled"])

        f = head("Scroll speed")
        self.scroll_var = tk.DoubleVar(value=self.gm.scroll_speed)
        self._slider(page, None, self.scroll_var, 0.3, 3.0, "scroll_speed", value_parent=f)

        f = head("Fit to your hand")
        self.fit_label = ttk.Label(f, text="", style="Muted.TLabel")
        self.fit_label.pack(side="right")
        fit_row = ttk.Frame(page, style="Panel.TFrame")
        fit_row.pack(anchor="w")
        ttk.Button(fit_row, text="Calibrate", command=self.open_calibration).pack(side="left", padx=(0, 6))
        self.reset_btn = ttk.Button(fit_row, text="Reset to defaults", command=self.reset_calibration)
        self.reset_btn.pack(side="left")
        self._show_fit()

        head("Options")
        self.badge_var = tk.BooleanVar(value=self.state.indicator)
        ttk.Checkbutton(page, text="Status badge in the screen corner", variable=self.badge_var,
                        command=lambda: self.set_indicator(self.badge_var.get())).pack(anchor="w")
        self.auto_var = tk.BooleanVar(value=autostart_enabled())
        ttk.Checkbutton(page, text="Start when the computer starts", variable=self.auto_var,
                        command=lambda: self.set_autostart(self.auto_var.get())).pack(anchor="w", pady=(4, 0))
        self.upd_var = tk.BooleanVar(value=load_settings().get("update_check", True))
        ttk.Checkbutton(page, text="Check for updates", variable=self.upd_var,
                        command=lambda: self.set_update_check(self.upd_var.get())).pack(
                            anchor="w", pady=(4, 0))
        ver = "development version" if VERSION == "dev" else f"version {VERSION}"
        ttk.Label(page, text=f"Ghost Mouse {ver}", style="Muted.TLabel", wraplength=W).pack(
            anchor="w", pady=(10, 0))

    def _slider(self, parent, row, var, lo, hi, attr, value_parent=None):
        """Speed slider. row: grid row in parent (label in column 0), or None to pack it."""
        ttk = self.ttk
        if row is None:
            val = ttk.Label(value_parent, text="", style="Muted.TLabel")
            val.pack(side="right")
            s = ttk.Scale(parent, from_=lo, to=hi, variable=var)
            s.pack(fill="x")
        else:
            f = ttk.Frame(parent, style="Panel.TFrame")
            f.grid(row=row, column=1, sticky="ew", pady=4)
            s = ttk.Scale(f, from_=lo, to=hi, variable=var)
            s.pack(side="left", fill="x", expand=True)
            val = ttk.Label(f, text="", style="Muted.TLabel", width=6, anchor="e")
            val.pack(side="left", padx=(8, 0))

        def changed(_=None):
            v = round(var.get(), 2)
            val.configure(text="slow" if v < 0.8 else "fast" if v > 1.3 else "normal")
            setattr(self.gm, attr, v)

        def saved(_=None):
            save_settings(**{attr: round(var.get(), 2)})
            self.update_tray()
        s.configure(command=changed)
        s.bind("<ButtonRelease-1>", saved)
        s.bind("<KeyRelease>", saved)  # arrow keys change the slider too
        changed()
        setattr(self, f"_{attr}_label", changed)

    def show_tab(self, key):
        if self.state.calibrating:
            return
        self.tab = key
        for k, p in self.pages.items():
            if k == key:
                p.grid(row=1, column=0, sticky="nsew")
            else:
                p.grid_remove()
        for k, b in self.tab_btns.items():
            b.configure(style="TabOn.TButton" if k == key else "Tab.TButton")

    # ---------------------------------------------------------- keyboard
    def _space(self, event):
        w = self.root.focus_get()
        if w is not None and w.winfo_class() in ("TButton", "TCheckbutton", "TScale"):
            return None  # Tab-focused control: Space presses it, as usual
        self.toggle_pause()
        return "break"

    def _refocus(self):
        try:
            w = self.root.focus_get()
            if w is not None and w.winfo_toplevel() is self.root:
                self.root.focus_set()
        except Exception:  # noqa: BLE001 - e.g. a closed menu
            pass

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
        self.gm.configure(style=key)  # thread-safe: the tracker may be mid-update
        save_settings(style=key)
        self._show_style()
        self.update_tray()

    def set_game(self, on):
        with self.gm.lock:  # not in the middle of the tracker's update
            self.gm.release_all()
            self.gm.set_game(on)
        self.game_var.set(self.gm.game)
        save_settings(game=self.gm.game)
        self.update_tray()

    def set_indicator(self, on):
        self.state.indicator = bool(on)
        self.badge_var.set(self.state.indicator)
        save_settings(indicator=self.state.indicator)
        self._update_badge()
        self.update_tray()

    def _show_style(self):
        for key, b in self.style_btns.items():
            b.configure(style="Accent.TButton" if self.gm.style == key else "TButton")
        trigger = self.gm.style == "trigger"
        self.guide_head.configure(text="Finger-gun gestures (for games)" if trigger
                                  else "Pinch gestures. The one I see lights up.")
        for (f, bar, name, what), (g, desc) in zip(self.guide_rows, GESTURES_TRIGGER if trigger else GESTURES):
            name.configure(text=g)
            what.configure(text=desc)
        self._guide_lit = None

    def _light_guide(self, row):
        if row == self._guide_lit:
            return
        self._guide_lit = row
        lit_bg = _mix(self.PANEL, self.ACCENT, 0.2)
        for i, (f, bar, name, what) in enumerate(self.guide_rows):
            on = i == row
            bg = lit_bg if on else self.PANEL
            f.configure(bg=bg)
            bar.configure(bg=self.ACCENT if on else self.PANEL)
            name.configure(bg=bg)
            what.configure(bg=bg, fg=self.TEXT if on else self.MUTED)

    def set_pointer(self, key):
        if key not in ("hand", "finger"):
            return
        self.gm.configure(pointer=key)
        save_settings(pointer=key)
        self._show_pointer()
        self.update_tray()

    def _show_pointer(self):
        for key, b in self.ptr_btns.items():
            b.configure(style="Accent.TButton" if self.gm.pointer == key else "TButton")
        self.ptr_hint.configure(text=(
            "Rest your wrist and steer with your fingertip: the least arm movement."
            if self.gm.pointer == "finger" else
            "Move your whole hand, like on a trackpad."))

    def _show_hand(self):
        for name, b in self.hand_btns.items():
            b.configure(style="Accent.TButton" if self.hand_var.get() == name else "TButton")

    def set_autostart(self, on):
        if on and getattr(sys, "frozen", False) and _in_temp_folder(sys.executable):
            notify("Ghost Mouse is running from inside the zip file, from a temporary folder "
                   "that Windows deletes later.\n\nExtract HandMouse.exe to a folder first "
                   "(for example Documents), start it from there, then turn this on.")
            self.auto_var.set(autostart_enabled())
            return
        try:
            set_autostart(on)
        except Exception as e:  # noqa: BLE001
            notify(f"Could not change the start-at-login setting:\n{e}")
        self.auto_var.set(autostart_enabled())
        self.update_tray()

    # ---------------------------------------------------------- update check
    def check_updates(self):
        """Ask GitHub for a newer release on a background thread (at most once a day)."""
        import threading
        cfg = load_settings()

        def work():
            self.post("update", check_for_update(cfg))
        threading.Thread(target=work, daemon=True).start()

    def set_update_check(self, on):
        save_settings(update_check=bool(on))
        if on:
            self.check_updates()
        else:
            self.show_update(None)

    def show_update(self, tag):
        self.update_tag = self.state.update_tag = tag
        if tag:
            self.update_link.configure(text=f"A new version is ready: {tag} \u2014 click to download")
            self.banner.grid(row=1, column=0, columnspan=2, sticky="ew", padx=16, pady=(0, 10))
        else:
            self.banner.grid_remove()
        self.update_tray()

    # ---------------------------------------------------------- calibration
    def _show_fit(self):
        on = is_calibrated(self.gm)
        self.fit_label.configure(text="tuned to you" if on else "default settings")
        self.reset_btn.state(["!disabled"] if on else ["disabled"])

    def reset_calibration(self):
        apply_calibration(self.gm, None)
        save_settings(calibration=None)
        self._show_fit()

    def open_calibration(self, first_run=False):
        """Show the setup panel (tour on first run) in place of the pages. Mouse control
        is paused while it is open; the camera is turned on if it was paused."""
        if self.state.calibrating:
            return
        self.cal_first, self.cal_was_paused, self.cal = first_run, self.state.paused, None
        self.state.calibrating = True
        self.gm.release_all()
        if self.state.paused:
            self.state.toggle_pause()
        self.tabs.grid_remove()
        for p in self.pages.values():
            p.grid_remove()
        self.calib.grid(row=0, column=0, rowspan=2, sticky="nsew")
        self._cal_intro()
        self.refresh()

    def close_calibration(self):
        if not self.state.calibrating:
            return
        self.cal = None
        self.state.calibrating = False
        self.calib.grid_remove()
        self.tabs.grid()
        self.show_tab(getattr(self, "tab", "gestures"))
        save_settings(setup_done=True)
        if self.cal_was_paused and not self.state.paused:
            self.state.toggle_pause()
        self._show_fit()
        self.refresh()

    def _cal_screen(self, kicker, title, body, buttons, rows=(), progress=False, notes=()):
        """Rebuild the setup panel. buttons: (text, command, "accent" | "normal" | "right")."""
        ttk, c, W = self.ttk, self.calib, self.SIDE_W - self.px(32)
        for w in c.winfo_children():
            w.destroy()
        bar = ttk.Frame(c, style="Panel.TFrame")
        bar.pack(side="bottom", fill="x", pady=(10, 0))
        for text, cmd, kind in buttons:
            ttk.Button(bar, text=text, command=cmd, width=-6, style="Accent.TButton" if kind == "accent"
                       else "TButton").pack(side="right" if kind == "right" else "left", padx=(0, 6))
        ttk.Label(c, text=kicker.upper(), style="Muted.TLabel").pack(anchor="w")
        ttk.Label(c, text=title, style="Title.TLabel", wraplength=W).pack(anchor="w", pady=(0, 6))
        ttk.Label(c, text=body, style="Panel.TLabel", wraplength=W, justify="left").pack(anchor="w")
        for name, what in rows:
            f = ttk.Frame(c, style="Panel.TFrame")
            f.pack(fill="x", pady=(6, 0))
            ttk.Label(f, text=name, style="Section.TLabel", width=9).pack(side="left", anchor="n")
            ttk.Label(f, text=what, style="Muted.TLabel", wraplength=W - self.px(86), justify="left").pack(side="left")
        self.cal_bar = self.cal_hint = None
        if progress:
            self.cal_bar = ttk.Progressbar(c, style="Cal.Horizontal.TProgressbar", maximum=1.0, length=W)
            self.cal_bar.pack(anchor="w", pady=(16, 6))
            self.cal_hint = ttk.Label(c, text="", style="Hint.TLabel", wraplength=W, justify="left")
            self.cal_hint.pack(anchor="w")
        for n in notes:
            ttk.Label(c, text=n, style="Muted.TLabel", wraplength=W, justify="left").pack(anchor="w", pady=(10, 0))

    def _cal_intro(self):
        hand, skip = self.state.hand.lower(), ("Skip", self.close_calibration, "right")
        start = ("Start calibration", self._cal_start, "accent")
        if self.cal_first:
            self._cal_screen(
                "Welcome", "Quick tour", f"Ghost Mouse follows your {hand} hand. The basics:",
                [start, skip], rows=TOUR.get(self.gm.style, TOUR["pinch"]),
                notes=["Next: a 20-second check fits the clicks to your hand. The mouse "
                       "ignores your hand until you finish or skip."])
        else:
            buttons = [("Start", self._cal_start, "accent")] + ([("Reset to defaults", self._cal_reset, "normal")]
                                 if is_calibrated(self.gm) else []) + [skip]
            self._cal_screen(
                "Calibrate", "Fit the gestures to your hand",
                "A 20-second check measures your open hand and how far you close your fingers, "
                "then sets the click points to match.",
                buttons, notes=[f"Use your {hand} hand. The mouse ignores your hand until you finish."])

    def _cal_reset(self):
        self.reset_calibration()
        self.close_calibration()

    def _cal_start(self):
        self.cal = CalibrationSession(self.gm.style)
        self._cal_step_screen()

    def _cal_step_screen(self):
        cal = self.cal
        title, text, _ = cal.TEXT[cal.step]
        self._cal_screen(f"Step {cal.i + 1} of {len(cal.steps)}", title, text,
                         [("Start over", self._cal_start, "normal"),
                          ("Skip", self.close_calibration, "right")], progress=True,
                         notes=["Watch your hand in the camera picture. The mouse doesn't react "
                                "to it until you finish."])

    def _cal_tick(self):
        cal = self.cal
        if cal is None or cal.done:
            return
        next_step = cal.feed(self.state.measure)
        if cal.done:
            self._cal_result()
        elif next_step:
            self._cal_step_screen()
        elif self.cal_bar is not None:
            self.cal_bar.configure(value=cal.progress())
            self.cal_hint.configure(text=cal.hint)

    def _cal_result(self):
        cal, problems = self.cal.result
        trigger = "thumb_down" in self.cal.steps
        on_k, off_k = ("TRIG_ON", "TRIG_OFF") if trigger else ("PINCH_ON", "PINCH_OFF")
        what = "trigger press" if trigger else "pinch"
        skip = ("Skip", self.close_calibration, "right")
        if on_k not in cal:
            self._cal_screen("Calibration", "Couldn't measure that",
                             f"Your {what} and your open hand looked too alike to set a safe click "
                             "point, so the defaults stay. Try again with the fingertips fully "
                             "touching and your hand clearly in view.",
                             [("Try again", self._cal_start, "accent"), skip])
            return
        on, off = cal[on_k], cal[off_k]
        d_on, d_off = getattr(GestureMouse, on_k), getattr(GestureMouse, off_k)
        if on > d_on + 0.03:
            verdict = (f"Your {what} stops a little short of the standard click point, "
                       "so clicking is now easier for you.")
        elif on < d_on - 0.03:
            verdict = ("You close your fingers fully, so the click point is a bit tighter "
                       "now: fewer accidental clicks.")
        else:
            verdict = "Your hand is close to the standard settings; only small adjustments."
        notes = [f"Click at {on:.2f}, release at {off:.2f} palm lengths "
                 f"(standard {d_on:.2f} / {d_off:.2f})."]
        if cal.get("palm", 1.0) < 0.08:
            notes.append("Tip: your hand looks small in the picture. Sitting a little closer "
                         "to the camera makes tracking steadier.")
        self._cal_screen("Done", "Fitted to your hand", verdict,
                         [("Save", lambda: self._cal_save(cal), "accent"),
                          ("Redo", self._cal_start, "normal"), ("Don't save", self.close_calibration, "right")],
                         notes=notes)

    def _cal_save(self, cal):
        merged = load_settings().get("calibration")
        merged = dict(merged) if isinstance(merged, dict) else {}
        merged.update(cal)
        apply_calibration(self.gm, merged)
        save_settings(calibration=merged)
        self.close_calibration()

    def show(self):
        self.root.deiconify()
        self.root.lift()
        try:
            self.root.focus_force()
        except Exception:  # noqa: BLE001
            pass

    def on_close(self):
        self.close_calibration()  # hidden, it can't be finished: give the mouse back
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
        if self.badge is not None:
            self.badge.destroy()
        self.root.destroy()

    def update_tray(self):
        if self.tray is None:
            return
        try:
            self.tray.icon = tray_image(self.state.paused)
            self.tray.title = (f"{APP_NAME} (paused)" if self.state.paused else
                               f"{APP_NAME} (no camera)" if self.gm.state == "no camera" else APP_NAME)
            self.tray.update_menu()
        except Exception:  # noqa: BLE001
            pass

    # ---------------------------------------------------------- live status
    def status_info(self):
        """(short text, colour, gesture-guide row or None) for what is happening now."""
        st, gm = self.state, self.gm
        if st.quit:
            return "Stopped", self.WARN, None
        if st.paused:
            return "Paused", self.WARN, None
        if st.calibrating:
            return ("Setting up \u00b7 show your hand" if gm.state == "no hand" else "Setting up",
                    self.WARN, None)
        s = gm.state
        if s == "no camera":  # checked before fps: with no camera at startup fps stays 0
            return STATUS_TEXT[s], self.WARN, None
        if not st.fps:
            return "Starting camera\u2026", self.MUTED, None
        if s == "no hand":
            return f"No hand \u00b7 show your {st.hand.lower()} hand", self.MUTED, None
        if s in ("move", "aim") and getattr(gm, "gliding", False):
            s = "gliding"
        color = (self.OK if s in ("move", "aim") else self.BLUE if s == "scroll"
                 else "#b9bdd6" if s == "clutch (fist)" else self.ACCENT)
        return STATUS_TEXT.get(s, s), color, GUIDE_ROW.get(s)

    def _draw_pill(self, text, color):
        if self._status_drawn == (text, color):
            return
        self._status_drawn = (text, color)
        px = self.px
        c, H, f = self.pill, px(30), self.font(10, True)
        w = self.root.tk.call("font", "measure", f, text) + px(44)
        c.configure(width=w)
        c.delete("all")
        fill = _mix(self.BG, color, 0.2)
        for x in (0, w - H):
            c.create_oval(x, 0, x + H - 1, H - 1, fill=fill, outline="")
        c.create_rectangle(H // 2, 0, w - H // 2, H - 1, fill=fill, outline="")
        c.create_oval(px(12), H // 2 - px(5), px(22), H // 2 + px(5), fill=color, outline="")
        c.create_text(px(30), H // 2, text=text, anchor="w", fill=color, font=f)

    def _update_badge(self, info=None):
        want = self.state.indicator and not self.state.quit
        if not want:
            if self.badge is not None:
                self.badge.hide()
            return
        if self.badge is None:
            try:
                self.badge = StatusBadge(self.root, self.font(10, True), self.s)
            except Exception as e:  # noqa: BLE001 - optional extra
                print(f"Status badge unavailable: {e}", file=sys.stderr)
                self.state.indicator = False
                return
        text, color, _ = info or self.status_info()
        self.badge.show(text, color)

    # ---------------------------------------------------------- updates
    def refresh(self):
        """Update everything that depends on shared state."""
        paused = self.state.paused
        self.pause_btn.configure(text="Resume" if paused else "Pause",
                                 style="Resume.TButton" if paused else "Big.TButton")
        self.refresh_status_light()
        if self.hand_var.get() != self.state.hand:
            self.hand_var.set(self.state.hand)
            self._show_hand()
        self.update_tray()

    def poll(self):
        """Runs every 40 ms on the Tk thread. An error in one step must not end the loop:
        the window, tray menu and hotkey would all stop responding."""
        try:
            again = self._poll()
        except Exception:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            again = not self.state.quit
        if again:
            self.root.after(40, self.poll)

    def _poll(self):
        """One poll step. Returns False once the app is quitting."""
        import queue
        if self.game_var.get() and not self.gm.game:  # game input failed on this system
            self.game_var.set(False)
            save_settings(game=False)
            self.update_tray()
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
                elif kind == "indicator":
                    self.set_indicator(arg)
                elif kind == "calibrate":
                    self.show()
                    self.cal_pending = False
                    self.open_calibration()
                elif kind in ("speed", "scroll_speed"):
                    setattr(self.gm, kind, arg)
                    (self.speed_var if kind == "speed" else self.scroll_var).set(arg)
                    getattr(self, f"_{kind}_label")()
                    save_settings(**{kind: arg})
                    self.update_tray()
                elif kind == "autostart":
                    self.set_autostart(arg)
                elif kind == "update":  # (newer tag or None, settings to save) from check_updates
                    tag, changes = arg
                    if changes:
                        save_settings(**changes)
                    if self.upd_var.get():
                        self.show_update(tag)
                elif kind == "download":
                    open_releases_page()
                elif kind == "refresh":
                    self.refresh()
                elif kind == "quit":
                    self.quit()
                    return False
        except queue.Empty:
            pass
        if self.state.quit:  # tracking stopped
            if self.state.error:  # ...because of an error: say so rather than vanish
                notify(self.state.error + "\n\nPlease start Ghost Mouse again.")
            self.quit()
            return False

        visible = self.root.state() != "withdrawn"
        if visible and self.cal_pending:
            self.cal_pending = False
            self.open_calibration(first_run=True)
        self.state.publish = (visible and (self.show_cam.get() or self.state.calibrating)
                              and not self.state.paused)
        self._cal_tick()
        if self.state.indicator or self.badge is not None:
            self._update_badge()
        if visible:
            self.refresh_status_light()
            frame = self.state.frame
            if self.state.publish and frame is not None:
                if frame is not self.shown:  # the tracker makes new pictures less often than this runs
                    from PIL import Image, ImageTk
                    self.photo = ImageTk.PhotoImage(Image.fromarray(frame))
                    self.preview.configure(image=self.photo, text="")
                    self.shown = frame
            else:
                self.photo = self.shown = None
                if self.state.paused:
                    text = "Paused \u2014 the camera is off.\n\nPress Resume or Space to carry on."
                elif self.gm.state == "no camera":
                    text = "Camera not found or in use.\nTrying again every few seconds\u2026"
                elif self.show_cam.get() or self.state.calibrating:
                    text = "Starting the camera\u2026"
                else:
                    text = "Camera picture hidden.\nGhost Mouse is still working."
                self.preview.configure(image="", text=text)
            self.fps_label.configure(text=f"{self.state.fps:.0f} fps \u00b7 {self.state.lag_ms:.0f} ms delay"
                                     if self.state.publish and self.state.fps else "")
        return True

    def refresh_status_light(self):
        text, color, row = self.status_info()
        self._draw_pill(text, color)
        self._light_guide(row)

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
        if not signal_running_instance():  # Windows: the running copy shows its window
            notify("Ghost Mouse is already running. Look for its icon near the clock.")
        return
    repair_autostart()
    if _PYNPUT_ERROR is not None:
        hint = ("\n\nOn Linux this needs an X11 session (Wayland is not supported)."
                if sys.platform.startswith("linux") else "")
        fatal(f"Cannot control the mouse on this system:\n{_PYNPUT_ERROR}{hint}")

    use_ui = not args.window and ui_supported()
    has_tray = use_ui and tray_supported()
    ensure_model()
    sw, sh = screen_size()
    cfg = load_settings()
    speed = (args.speed if args.speed is not None
             else setting_number(cfg.get("speed"), SPEEDS, lo=SPEED_RANGE[0], hi=SPEED_RANGE[1]))
    scroll = (args.scroll_speed if args.scroll_speed is not None
              else setting_number(cfg.get("scroll_speed"), SCROLL_SPEEDS,
                                  lo=SCROLL_RANGE[0], hi=SCROLL_RANGE[1]))
    hand = args.hand or (cfg.get("hand") if cfg.get("hand") in ("Right", "Left") else "Right")
    pointer = args.pointer or (cfg.get("pointer") if cfg.get("pointer") in ("hand", "finger") else "hand")
    style = args.style or (cfg.get("style") if cfg.get("style") in ("pinch", "trigger") else "pinch")
    game = args.game or cfg.get("game") is True
    gm = GestureMouse(sw, sh, args.margin, scroll, speed, "absolute" if args.absolute else "relative",
                      bounds=desktop_bounds(sw, sh), pointer=pointer, style=style, game=game)
    apply_calibration(gm, cfg.get("calibration"))
    check_macos_accessibility()

    # macOS shows the camera-permission prompt on first use; keep retrying while it's open.
    cap = open_camera(args.camera, tries=15 if sys.platform == "darwin" else 2)
    if cap is None and use_ui and sys.platform != "darwin":
        # e.g. started at login before the webcam is ready, or Teams has it: the window
        # says "Camera not found or in use" and the tracker keeps trying.
        print(f"Could not open camera {args.camera}; will keep trying.", file=sys.stderr)
        gm.state = "no camera"
    elif cap is None:
        extra = ("\n\nAllow camera access in System Settings > Privacy & Security > Camera, "
                 "then start the app again." if sys.platform == "darwin" else "")
        fatal(f"Could not open camera {args.camera}. Is another app using it? "
              f"Try --camera {args.camera + 1}.{extra}")

    # Load the model ourselves and hand MediaPipe the bytes: its own file loading fails on
    # Windows when the path has non-ASCII characters (a user name like "José" in the temp
    # folder the packaged app unpacks to).
    try:
        with open(MODEL_PATH, "rb") as f:
            model_data = f.read()
        landmarker = HandTracker(lambda n: vision.HandLandmarker.create_from_options(
            vision.HandLandmarkerOptions(
                base_options=BaseOptions(model_asset_buffer=model_data),
                running_mode=vision.RunningMode.VIDEO,
                num_hands=n,  # 2 = detect both, so the other hand can't be mistaken for this one
                min_hand_detection_confidence=0.6,
                min_tracking_confidence=0.5,
            )))
    except Exception as e:  # noqa: BLE001
        if cap is not None:
            cap.release()
        if MODEL_PATH != _BUNDLED:  # a damaged download: fetch it again next time
            try:
                os.remove(MODEL_PATH)
            except OSError:
                pass
        fatal(f"Could not load the hand model:\n{e}\n\nPlease start Ghost Mouse again.")

    state = AppState(show_preview=not use_ui and not args.no_preview, hand=hand)
    start_hotkey(state)
    print(f"Screen {sw}x{sh}. Tracking your {hand.lower()} hand. Ctrl+Alt+H = pause.")
    try:
        if use_ui:
            import threading
            ui = ControlPanel(state, gm, has_tray, start_hidden=args.minimized)
            state.on_change = lambda: ui.post("refresh")  # called from other threads
            listen_for_show(lambda: ui.post("show"))  # started again: show this window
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
