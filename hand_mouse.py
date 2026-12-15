"""
Ghost Mouse - control your mouse cursor with your right hand via webcam.

Gestures (right hand, palm facing the camera):
  Open hand, move it ......... moves the cursor
  Thumb + index pinch ........ left click (hold the pinch to drag)
  Thumb + middle pinch ....... right click
  Index + middle up only ..... scroll mode (move hand up/down to scroll)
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

    # Joystick scrolling: hold the peace sign above/below where you started it.
    SCROLL_DEADZONE = 0.035  # fraction of frame height you can drift without scrolling
    SCROLL_MAX = 30.0        # notches per second at full tilt (times scroll_speed)

    def __init__(self, screen_w, screen_h, margin=0.18, scroll_speed=1.0, speed=1.0, mode="relative"):
        self.mouse = Controller()
        self.sw, self.sh = screen_w, screen_h
        self.margin = min(max(margin, 0.0), 0.45)
        self.scroll_speed = scroll_speed
        self.speed = speed    # cursor speed multiplier (relative mode)
        self.mode = mode      # "relative" = trackpad-like with acceleration, "absolute" = hand maps to screen
        self.cx = self.cy = None   # cursor position we are steering (floats, keeps sub-pixel motion)
        self.last_set = None       # last position we gave the OS, to notice the real mouse being used
        self.prev_h = None         # previous filtered hand position (relative mode)
        self.scroll_acc = 0.0
        self.last_t = None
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
        return nx * (self.sw - 1), ny * (self.sh - 1)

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
            # Joystick: where you make the peace sign is "neutral". Hold your hand a little
            # above it to keep scrolling up, below to scroll down; further = faster.
            if self.scroll_ref is None:
                self.scroll_ref = ay
                self.scroll_acc = 0.0
            off = self.scroll_ref - ay  # > 0: hand is higher than where it started
            mag = max(abs(off) - self.SCROLL_DEADZONE, 0.0)
            if mag > 0:
                rate = self.SCROLL_MAX * self.scroll_speed * min(mag / 0.15, 1.0) ** 1.5
                self.scroll_acc += math.copysign(rate * dt, off)
            # Windows accepts fractions of a notch (smooth); elsewhere send whole notches.
            unit = 0.1 if sys.platform == "win32" else 1.0
            steps = int(self.scroll_acc / unit) * unit
            if steps:
                self.mouse.scroll(0, steps)
                self.scroll_acc -= steps
            self.right_pinched, self.right_count = False, 0
            self.prev_h = None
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
        frozen = self.left_down and now - self.left_since < self.CLICK_FREEZE
        hold = frozen or self.right_pinched or self.right_count > 0
        if self.mode == "relative":
            self._move_relative(ax, ay, now, dt, hold)
        else:
            self._move_absolute(ax, ay, now, hold)

        if self.left_down:
            self.state = "click" if frozen else "drag"
        elif self.right_pinched:
            self.state = "right click"
        else:
            self.state = "move"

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
        stay low and relaxed anywhere in view."""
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
        self._sync_cursor()
        # hand speed in screen-widths per second -> gain between 1x (slow) and 5x (fast)
        v = math.hypot(dx / self.sw, dy / self.sh) / dt
        t = min(max((v - 0.15) / 1.2, 0.0), 1.0)
        gain = self.speed * (1.0 + 4.0 * t * t * (3 - 2 * t))
        self.cx = min(max(self.cx + dx * gain, 0), self.sw - 1)
        self.cy = min(max(self.cy + dy * gain, 0), self.sh - 1)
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
        sx = min(max(sx + self.offx, 0), self.sw - 1)
        sy = min(max(sy + self.offy, 0), self.sh - 1)
        sx, sy = self.fx(sx, now), self.fy(sy, now)
        if not hold:
            self.mouse.position = (int(sx), int(sy))


# ---------------------------------------------------------------- drawing
CONNECTIONS = [(c.start, c.end) for c in vision.HandLandmarksConnections.HAND_CONNECTIONS]


def draw(frame, lm, state, paused, margin, fps, scroll_ref=None, deadzone=0.0):
    h, w = frame.shape[:2]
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
    label = "PAUSED (p)" if paused else state
    cv2.putText(frame, label, (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.8,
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
    cmd = _launch_command()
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

    def __init__(self, show_preview):
        self.paused = False
        self.show_preview = show_preview
        self.quit = False
        self.on_change = lambda: None  # set by the tray to refresh its icon/menu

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
    try:
        while not state.quit:
            # Paused: let go of the camera so its light turns off.
            if state.paused:
                gm.release_all()
                if cap is not None:
                    cap.release()
                    cap = None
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
                gm.resume = True  # don't jump if the real mouse was used meanwhile
                fail_since = None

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

            if lm:
                gm.update(lm, now)
            else:
                gm.lost(now)

            fps = 0.9 * fps + 0.1 / max(now - t_prev, 1e-3)
            t_prev = now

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
        if cap is not None:
            cap.release()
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


def run_tray(state, tracker_thread, gm):
    import pystray
    from pystray import Menu, MenuItem as Item

    def on_toggle_autostart(icon, item):
        try:
            set_autostart(not autostart_enabled())
        except Exception as e:  # noqa: BLE001
            notify(f"Could not change the start-at-login setting:\n{e}")
        icon.update_menu()

    def on_toggle_preview(icon, item):
        state.show_preview = not state.show_preview
        icon.update_menu()

    def on_quit(icon, item):
        state.quit = True
        icon.stop()

    def speed_item(label, table, attr, key):
        def pick(icon, item):
            setattr(gm, attr, table[label])
            save_settings(**{key: label})
            icon.update_menu()
        return Item(label, pick, checked=lambda it: abs(getattr(gm, attr) - table[label]) < 1e-6, radio=True)

    icon = pystray.Icon(
        "GhostMouse", tray_image(False), APP_NAME,
        menu=Menu(
            Item(lambda i: "Ghost Mouse: paused" if state.paused else "Ghost Mouse: on", None, enabled=False),
            Menu.SEPARATOR,
            Item("Pause  (Ctrl+Alt+H)", lambda i, it: state.toggle_pause(),
                 checked=lambda it: state.paused, default=True),
            Item("Show camera", on_toggle_preview, checked=lambda it: state.show_preview),
            Item("Cursor speed", Menu(*[speed_item(n, SPEEDS, "speed", "speed") for n in SPEEDS])),
            Item("Scroll speed", Menu(*[speed_item(n, SCROLL_SPEEDS, "scroll_speed", "scroll_speed")
                                        for n in SCROLL_SPEEDS])),
            Item("Start when computer starts", on_toggle_autostart, checked=lambda it: autostart_enabled()),
            Menu.SEPARATOR,
            Item("Quit", on_quit),
        ))

    def on_change():
        if state.quit:
            icon.stop()
            return
        icon.icon = tray_image(state.paused)
        icon.title = f"{APP_NAME} (paused)" if state.paused else APP_NAME
        icon.update_menu()

    def setup(icon):
        icon.visible = True
        state.on_change = on_change
        tracker_thread.start()
        try:
            icon.notify("Ghost Mouse is running. Use the tray icon to pause, show the camera or quit. "
                        "Ctrl+Alt+H pauses from anywhere.", APP_NAME)
        except Exception:  # noqa: BLE001 - not every tray supports notifications
            pass

    icon.run(setup=setup)


def tray_supported():
    if sys.platform == "darwin":
        return False  # OpenCV's window and the menu bar icon both need the main thread there
    try:
        import pystray  # noqa: F401
        return True
    except Exception:  # noqa: BLE001
        return False


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description="Control the mouse with your hand.")
    ap.add_argument("--camera", type=int, default=0, help="webcam index (default 0)")
    ap.add_argument("--hand", choices=["Right", "Left"], default="Right", help="hand to track")
    ap.add_argument("--margin", type=float, default=0.18,
                    help="unused border of the camera view, 0-0.4 (bigger = less hand movement)")
    ap.add_argument("--speed", type=float, help="cursor speed multiplier (default: tray setting, 1.0)")
    ap.add_argument("--scroll-speed", type=float, help="scroll speed multiplier (default: tray setting, 1.0)")
    ap.add_argument("--absolute", action="store_true",
                    help="hand position maps straight to the screen (needs bigger arm movements)")
    ap.add_argument("--window", action="store_true",
                    help="run with the camera window instead of the tray icon")
    ap.add_argument("--no-preview", action="store_true", help="start without the camera window")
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

    tray_mode = not args.window and tray_supported()
    ensure_model()
    sw, sh = screen_size()
    cfg = load_settings()
    speed = args.speed if args.speed is not None else SPEEDS.get(cfg.get("speed"), 1.0)
    scroll = args.scroll_speed if args.scroll_speed is not None else SCROLL_SPEEDS.get(cfg.get("scroll_speed"), 1.0)
    gm = GestureMouse(sw, sh, args.margin, scroll, speed, "absolute" if args.absolute else "relative")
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

    # Tray mode starts hidden; window mode shows the camera unless --no-preview.
    state = AppState(show_preview=not tray_mode and not args.no_preview)
    start_hotkey(state)
    print(f"Screen {sw}x{sh}. Tracking your {args.hand.lower()} hand. Ctrl+Alt+H = pause.")
    try:
        if tray_mode:
            import threading
            t = threading.Thread(target=run_tracker, args=(args, state, gm, cap, landmarker, True), daemon=True)
            run_tray(state, t, gm)
            state.quit = True
            if t.is_alive():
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
