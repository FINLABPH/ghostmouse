"""App window end to end, with a fake camera and a fake hand landmarker (no webcam needed).
Needs a display (Xvfb), a tray (stalonetray) and a Python with tkinter: see tests/run_ui.sh.
  python tests/test_ui.py normal|minimized|calib|restart [screenshot dir]"""
import faulthandler
import json
import os
import sys
import tempfile
import threading
import time
import types

faulthandler.dump_traceback_later(90, exit=True)
HOME = tempfile.mkdtemp(prefix="ghostmouse-home-")  # fresh settings: a first launch
os.environ["HOME"] = HOME
mode = sys.argv[1] if len(sys.argv) > 1 else "normal"
SHOTS = sys.argv[2] if len(sys.argv) > 2 else tempfile.gettempdir()
os.makedirs(SHOTS, exist_ok=True)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import numpy as np  # noqa: E402
import cv2  # noqa: E402
import hand_mouse as hm  # noqa: E402
from pynput.mouse import Controller as MC  # noqa: E402
from pynput.keyboard import Controller as KC, Key  # noqa: E402

P = types.SimpleNamespace
R = []


def check(n, ok):
    R.append(ok)
    print(("PASS " if ok else "FAIL ") + n, flush=True)


def hand(cx, cy, pose="open", g=0.0, s=0.1):
    """Synthetic right hand (palm length 2*s). pose: open, pinch_l / pinch_r (thumb g palm
    lengths below the index / middle tip)."""
    lm = [P(x=cx, y=cy + 2 * s) for _ in range(21)]
    for (mcp, pip, tip, dx) in [(5, 6, 8, -0.6), (9, 10, 12, 0), (13, 14, 16, 0.5), (17, 18, 20, 1.0)]:
        lm[mcp] = P(x=cx + dx * s, y=cy)
        lm[pip] = P(x=cx + dx * s, y=cy - 0.5 * s)
        lm[tip] = P(x=cx + dx * s, y=cy - 1.2 * s)
    if pose == "open":
        lm[4] = P(x=cx - 1.5 * s, y=cy + s)
    else:
        t = lm[8 if pose == "pinch_l" else 12]
        lm[4] = P(x=t.x, y=t.y + 2 * g * s)
    return lm


pos = {"x": 0.4, "y": 0.5, "pose": "open", "g": 0.0}
cams = {"open": 0, "released": 0}


class FakeCap:
    def __init__(self): cams["open"] += 1
    def isOpened(self): return True
    def set(self, *a): pass

    def read(self):
        time.sleep(0.03)
        img = np.full((480, 640, 3), (60, 40, 30), np.uint8)
        cv2.circle(img, (int((1 - pos["x"]) * 640), int(pos["y"] * 480)), 60, (120, 160, 200), -1)
        return True, img

    def release(self): cams["released"] += 1


hm.open_camera = lambda idx, tries: FakeCap()


class FakeLM:
    def detect_for_video(self, img, ts):
        return P(handedness=[[P(category_name="Right")]],
                 hand_landmarks=[hand(pos["x"], pos["y"], pos["pose"], pos["g"])])

    def close(self): pass


hm.vision.HandLandmarker.create_from_options = staticmethod(lambda o: FakeLM())
hm.ensure_model = lambda: None
hm.MODEL_PATH = os.path.join(HOME, "fake.task")  # read by main(), then given to the fake model
open(hm.MODEL_PATH, "wb").close()
uis = []
_CP = hm.ControlPanel


class CapCP(_CP):
    def __init__(s, *a, **k):
        super().__init__(*a, **k)
        uis.append(s)


hm.ControlPanel = CapCP
mouse = MC()
kb = KC()

if mode == "normal":  # a release build that finds a newer release (no network: stubbed)
    hm.VERSION = "1.0.1"
    hm.fetch_latest_tag = lambda: "v1.0.999"
    hm.open_releases_page = lambda: opened.append(1)
opened = []

if mode == "restart":  # a returning user with a saved calibration
    with open(hm.SETTINGS_PATH, "w") as f:
        json.dump({"setup_done": True, "calibration": {"PINCH_ON": 0.4, "PINCH_OFF": 0.52,
                                                       "PRE_PINCH": 0.62, "palm": 0.2}}, f)


def shot(name):
    from PIL import ImageGrab
    path = os.path.join(SHOTS, name)
    ImageGrab.grab().save(path)
    print("   screenshot:", path, flush=True)


def on_ui(fn):
    """Run fn on the Tk thread and wait for its result."""
    out, done = [], threading.Event()
    uis[0].root.after(0, lambda: (out.append(fn()), done.set()))
    done.wait(5)
    return out[0] if out else None


def buttons(widget):
    for w in widget.winfo_children():
        if w.winfo_class() == "TButton":
            yield w
        yield from buttons(w)


def press(text, where=None):
    """Click a button by its label (in the setup panel unless told otherwise)."""
    def go():
        for b in buttons(where or uis[0].calib):
            if b.cget("text") == text and b.winfo_ismapped():
                b.invoke()
                return True
        return False
    ok = on_ui(go)
    if not ok:
        print(f"   (no button {text!r})", flush=True)
    time.sleep(0.3)
    return ok


def panel_text():
    def walk(w):
        out = []
        for c in w.winfo_children():
            try:
                out.append(str(c.cget("text")))
            except Exception:  # noqa: BLE001
                pass
            out += walk(c)
        return out
    return " | ".join(t for t in on_ui(lambda: walk(uis[0].calib)) if t)


def status(ui):
    return on_ui(ui.status_info)


def settings_tab(ui):
    on_ui(lambda: ui.show_tab("settings"))
    time.sleep(0.2)


def setup_open(ui):
    return ui.state.calibrating and on_ui(lambda: ui.calib.winfo_ismapped()) and "Skip" in panel_text()


def size(ui):
    return on_ui(lambda: (ui.root.winfo_width(), ui.root.winfo_height()))


def record_clicks(ui):
    """Mouse buttons are recorded, not pressed (a real click could land anywhere)."""
    log = []
    for name in ("press", "release", "click"):
        setattr(ui.gm.mouse, name, lambda b, n=name: log.append((n, b)))
    return log


def pinch(kind, g, n=3):
    for _ in range(n):
        pos.update(pose=kind, g=g)
        time.sleep(0.35)
        pos.update(pose="open", g=0.0)
        time.sleep(0.45)


def driver_normal():
    ui = uis[0]
    st = ui.state
    check("first launch: tour + calibration offered", setup_open(ui) and "Quick tour" in panel_text())
    a = mouse.position
    pos["x"] = 0.6
    time.sleep(0.8)
    check("no mouse control while the setup panel is open", mouse.position == a)
    press("Skip")
    check("Skip closes it and gives the mouse back", not st.calibrating and not setup_open(ui))
    check("skipping is remembered (not offered again)",
          json.load(open(hm.SETTINGS_PATH)).get("setup_done") is True)
    pos["x"] = 0.4
    time.sleep(0.8)
    check("window opens on normal start", ui.root.state() == "normal")
    check("camera picture reaches the window", ui.photo is not None and st.frame is not None)
    a = mouse.position
    pos["x"] = 0.7
    time.sleep(1.0)
    b = mouse.position
    check(f"hand moves the cursor {a} -> {b}", b[0] > a[0] + 100)
    pos["x"] = 0.5
    time.sleep(0.6)
    check(f"status pill says Tracking, guide lights 'move' ({status(ui)})",
          status(ui)[0] == "Tracking" and ui._guide_lit == 0)
    log = record_clicks(ui)
    pos.update(pose="pinch_l", g=0.0)
    time.sleep(0.6)
    check(f"pinching: pill shows the click, guide lights the click row ({status(ui)})",
          status(ui)[0] in ("Click", "Dragging") and ui._guide_lit == 1)
    shot("ui_clicking.png")
    pos.update(pose="open")
    time.sleep(0.5)
    check("...and the click went through", ("press", hm.Button.left) in log)
    w, h = size(ui)
    check(f"window fits a 1366x768 screen ({w}x{h})", w <= 1366 and h <= 700)
    for _ in range(50):  # the update check starts 3 s after the window
        if st.update_tag:
            break
        time.sleep(0.1)
    time.sleep(0.3)
    check("newer release shown in the window and the tray menu",
          on_ui(lambda: ui.update_link.winfo_ismapped()) and st.update_tag == "v1.0.999"
          and "v1.0.999" in ui.update_link.cget("text"))
    saved = json.load(open(hm.SETTINGS_PATH))
    check("update check remembered (once a day)", saved.get("update_latest") == "v1.0.999"
          and isinstance(saved.get("update_checked"), float))
    w, h = size(ui)
    check(f"window with the update link still fits ({w}x{h})", w <= 1366 and h <= 700)
    on_ui(lambda: ui.update_link.event_generate("<Button-1>"))
    ui.post("download")
    time.sleep(0.3)
    check("Download link and tray item open the releases page", len(opened) == 2)
    shot("ui_shot.png")
    on_ui(lambda: (ui.upd_var.set(False), ui.set_update_check(False)))
    check("turning update checks off hides it", not on_ui(lambda: ui.update_link.winfo_ismapped())
          and st.update_tag is None and json.load(open(hm.SETTINGS_PATH)).get("update_check") is False)
    time.sleep(0.2)
    w0, h0 = size(ui)
    ui.post("hand", "Left")
    time.sleep(1.0)
    shot("ui_left.png")
    c = mouse.position
    pos["x"] = 0.3
    time.sleep(0.8)
    check("Left hand selected: right hand is ignored", mouse.position == c and ui.hand_var.get() == "Left")
    check("hand choice saved", json.load(open(hm.SETTINGS_PATH)).get("hand") == "Left")
    ui.post("hand", "Right")
    time.sleep(0.8)
    pos["x"] = 0.05
    time.sleep(0.8)
    check("back to Right hand: cursor follows again", mouse.position != c)
    with kb.pressed(Key.ctrl_l):
        with kb.pressed(Key.alt_l):
            kb.press('h')
            kb.release('h')
    time.sleep(1.0)
    check("Ctrl+Alt+H pauses; button says Resume", st.paused and ui.pause_btn.cget("text") == "Resume")
    check("camera off while paused", cams["released"] >= 1 and st.frame is None)
    time.sleep(0.3)
    check(f"pill says Paused, window keeps its size ({status(ui)}, {size(ui)})",
          status(ui)[0] == "Paused" and size(ui) == (w0, h0))
    shot("ui_paused.png")
    on_ui(lambda: ui.root.event_generate("<space>"))
    time.sleep(1.2)
    check("Space in the window resumes", not st.paused)
    on_ui(lambda: ui.root.event_generate("<space>"))
    time.sleep(0.5)
    check("...and pauses", st.paused)
    ui.root.after(0, ui.toggle_pause)
    time.sleep(1.2)
    check("Resume button works and camera reopens", not st.paused and cams["open"] >= 2)
    ui.post("speed", 2.0)
    time.sleep(0.5)
    check("tray speed change updates app + slider + saved",
          ui.gm.speed == 2.0 and abs(ui.speed_var.get() - 2.0) < 1e-6
          and json.load(open(hm.SETTINGS_PATH)).get("speed") == 2.0)
    settings_tab(ui)
    shot("ui_settings.png")
    on_ui(lambda: ui.show_tab("gestures"))
    check(f"settings tab: same window size ({size(ui)})", size(ui) == (w0, h0))
    on_ui(lambda: ui.set_indicator(True))
    time.sleep(0.5)
    b = ui.badge
    check("status badge: on, saved, always on top, no window frame",
          b is not None and on_ui(lambda: b.top.winfo_ismapped())
          and json.load(open(hm.SETTINGS_PATH)).get("indicator") is True
          and on_ui(lambda: bool(b.top.attributes("-topmost")) and bool(b.top.overrideredirect())))
    ui.root.after(0, ui.on_close)
    time.sleep(0.8)
    check("closing the window hides it to the tray", ui.root.state() == "withdrawn" and not st.quit)
    pos["x"] = 0.5
    time.sleep(0.5)
    check(f"badge keeps showing what the hand does while hidden ({b.drawn})",
          on_ui(lambda: b.top.winfo_ismapped()) and b.drawn and b.drawn[0] == "Tracking")
    shot("ui_badge.png")
    ui.post("indicator", False)
    time.sleep(0.4)
    check("badge off (from the tray) hides it", not on_ui(lambda: b.top.winfo_ismapped())
          and json.load(open(hm.SETTINGS_PATH)).get("indicator") is False)
    check("stops making camera pictures while hidden", st.publish is False)
    d = mouse.position
    pos["x"] = 0.4
    time.sleep(0.8)
    check("still controls the mouse while hidden", mouse.position != d)
    ui.post("show")
    time.sleep(0.8)
    check("reopens from the tray", ui.root.state() == "normal")
    check("setup not offered again", not setup_open(ui))
    check("tray icon is running", ui.tray is not None)
    ui.post("quit")


def driver_minimized():
    ui = uis[0]
    st = ui.state
    check("--minimized starts hidden in the tray", ui.root.state() == "withdrawn")
    check("no camera pictures made while hidden", st.publish is False)
    check("first-run setup waits until the window is shown (mouse works meanwhile)", not st.calibrating)
    ui.post("show")
    time.sleep(1)
    check("tray 'Open Ghost Mouse' shows the window", ui.root.state() == "normal")
    check("...and then offers the first-run setup", setup_open(ui))
    ui.root.after(0, ui.on_close)
    time.sleep(0.6)
    check("hiding the window mid-setup gives the mouse back", not st.calibrating)
    ui.post("quit")


def driver_calib():
    ui = uis[0]
    st, gm = ui.state, ui.gm
    log = record_clicks(ui)
    w0, h0 = size(ui)
    check("first launch: tour + calibration offered", setup_open(ui))
    shot("cal_1_tour.png")
    press("Start calibration")
    check("step 1: relax your hand", "STEP 1 OF 3" in panel_text() and "Relax your hand" in panel_text())
    a = mouse.position
    for x in (0.5, 0.6, 0.5):  # moving the hand around while calibrating
        pos["x"] = x
        time.sleep(0.3)
    check("cursor doesn't move during calibration", mouse.position == a)
    shot("cal_2_open.png")
    time.sleep(2.0)
    check("open hand held: on to the index pinch", ui.cal is not None and ui.cal.step == "pinch_l")
    pinch("pinch_l", 0.36, 1)
    shot("cal_3_pinch.png")
    pinch("pinch_l", 0.36, 2)
    check("3 index pinches: on to the middle pinch", ui.cal.step == "pinch_r")
    pinch("pinch_r", 0.36, 3)
    time.sleep(0.3)
    check("all steps done: result shown", ui.cal.done and "Fitted to your hand" in panel_text())
    check("no clicks at all while calibrating (loose pinches included)", log == [])
    check("nothing applied before Save", gm.PINCH_ON == hm.GestureMouse.PINCH_ON)
    shot("cal_4_done.png")
    check(f"window size unchanged by the setup panel ({w0}x{h0} -> {size(ui)})", size(ui) == (w0, h0))
    press("Save")
    saved = json.load(open(hm.SETTINGS_PATH))
    cal = saved.get("calibration") or {}
    print("   saved:", cal, flush=True)
    check("Save: thresholds saved and applied to the engine",
          not st.calibrating and cal.get("PINCH_ON") == gm.PINCH_ON and gm.PINCH_ON > 0.36
          and saved.get("setup_done") is True)
    check("settings panel says tuned", ui.fit_label.cget("text") == "tuned to you")
    shot("cal_5_settings.png")
    log.clear()
    pos.update(pose="open")
    time.sleep(0.5)
    pinch("pinch_l", 0.36, 1)
    time.sleep(0.4)
    check(f"mouse control back, and the user's loose pinch now clicks {log}",
          ("press", hm.Button.left) in log and ("release", hm.Button.left) in log)
    settings_tab(ui)
    press("Calibrate", ui.side)
    check("Calibrate button reopens setup (no tour)", setup_open(ui) and "Quick tour" not in panel_text())
    shot("cal_6_manual.png")
    check(f"...same window size ({size(ui)})", size(ui) == (w0, h0))
    press("Reset to defaults")
    check("Reset to defaults: engine back to class defaults and saved",
          not st.calibrating and gm.PINCH_ON == hm.GestureMouse.PINCH_ON
          and json.load(open(hm.SETTINGS_PATH)).get("calibration") is None
          and ui.fit_label.cget("text") == "default settings")
    # a pinch that never closes: refused, defaults kept
    settings_tab(ui)
    press("Calibrate", ui.side)
    press("Start")
    time.sleep(2.6)
    pinch("pinch_l", 0.85, 3)  # thumb never gets near the index tip
    time.sleep(0.3)
    check("half-hearted pinches aren't counted as pinches", ui.cal.step == "pinch_l")
    press("Skip")
    check("Skip mid-calibration: nothing changed, mouse back",
          not st.calibrating and gm.PINCH_ON == hm.GestureMouse.PINCH_ON)
    # paused + Calibrate: camera comes on for it, and goes off again after
    ui.root.after(0, ui.toggle_pause)
    time.sleep(0.8)
    settings_tab(ui)
    press("Calibrate", ui.side)
    time.sleep(0.8)
    check("Calibrate while paused turns the camera on", not st.paused and st.frame is not None)
    press("Skip")
    time.sleep(0.5)
    check("...and closing it pauses again", st.paused)
    ui.root.after(0, ui.toggle_pause)
    ui.post("style", "trigger")
    time.sleep(0.8)
    shot("cal_7_trigger.png")
    settings_tab(ui)
    press("Calibrate", ui.side)
    press("Start")
    check("trigger style: finger-gun steps", "Relax your hand" in panel_text() and ui.cal.steps[-1] == "thumb_down")
    shot("cal_8_trigger_step.png")
    check(f"trigger style: same window size ({size(ui)})", size(ui) == (w0, h0))
    press("Skip")
    ui.post("quit")


def driver_restart():
    ui = uis[0]
    check("saved calibration: no setup prompt", not setup_open(ui))
    check("saved calibration applied at startup",
          ui.gm.PINCH_ON == 0.4 and ui.gm.PINCH_OFF == 0.52 and ui.gm.PRE_PINCH == 0.62)
    check("settings panel says tuned", ui.fit_label.cget("text") == "tuned to you")
    ui.post("quit")


def driver():
    time.sleep(4)
    try:
        {"normal": driver_normal, "minimized": driver_minimized, "calib": driver_calib,
         "restart": driver_restart}[mode]()
    except Exception:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        check("driver crashed", False)
        uis[0].post("quit")


threading.Thread(target=driver, daemon=True).start()
sys.argv = ["hand_mouse"] + (["--minimized"] if mode == "minimized" else [])
t0 = time.time()
hm.main()
check("quits cleanly", time.time() - t0 < 60)
print("ALL OK" if all(R) else "SOME FAILED", flush=True)
os._exit(0 if all(R) else 1)
