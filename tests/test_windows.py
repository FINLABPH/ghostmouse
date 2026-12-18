"""Windows-only code paths, run on any OS with fake Windows APIs (ctypes.WinDLL, winreg):
the Ctrl+Alt+H hotkey (RegisterHotKey), a second launch showing the running copy, start at
sign-in after the exe was moved / from inside the zip, and window scaling at 125-200 %.
Plain script: python3 -I tests/test_windows.py"""
import ctypes
import os
import sys
import tempfile
import threading
import time
import types

m = types.ModuleType("pynput.mouse"); m.Controller = object; m.Button = types.SimpleNamespace(left="L", right="R")
sys.modules["pynput"] = types.ModuleType("pynput"); sys.modules["pynput.mouse"] = m
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # repo root
import hand_mouse as hm  # noqa: E402

R = []


def check(name, ok):
    R.append(ok)
    print(("PASS " if ok else "FAIL ") + name, flush=True)


class Fn:
    """A fake DLL function: settable argtypes/restype, calls go to impl."""
    def __init__(self, impl):
        self.impl, self.argtypes, self.restype = impl, None, None

    def __call__(self, *a):
        return self.impl(*a)


class FakeDLL:
    def __init__(self, **fns):
        for k, v in fns.items():
            setattr(self, k, Fn(v))


real_platform, real_windll = sys.platform, getattr(ctypes, "WinDLL", None)


def as_windows(dlls):
    sys.platform = "win32"
    ctypes.WinDLL = lambda name, **kw: dlls[name.lower()]()


def restore():
    sys.platform = real_platform
    if real_windll is None:
        del ctypes.WinDLL
    else:
        ctypes.WinDLL = real_windll


# ---- window scaling: Tk enlarges fonts by itself at 125-200 %, pixel sizes need ui_scale
class Root:
    def __init__(self, scaling):
        self.tk = types.SimpleNamespace(call=lambda *a: scaling)


check("100 % (96 dpi): no change", hm.ui_scale(Root(96 / 72)) == 1.0)
check("Linux / Xvfb ~100 dpi: no change", hm.ui_scale(Root(1.388)) == 1.0)
check("macOS (72 dpi points): no change", hm.ui_scale(Root(1.0)) == 1.0)
check("150 %: 1.5x", abs(hm.ui_scale(Root(2.0)) - 1.5) < 1e-9)
check("125 %: 1.25x", abs(hm.ui_scale(Root(1.25 * 96 / 72)) - 1.25) < 1e-9)
check("absurd DPI capped", hm.ui_scale(Root(50.0)) == 3.0)


def boom(*a):
    raise RuntimeError("no tk")


check("tk error: no change", hm.ui_scale(types.SimpleNamespace(tk=types.SimpleNamespace(call=boom))) == 1.0)

# ---- Ctrl+Alt+H through RegisterHotKey
from ctypes import wintypes  # noqa: E402


class St:
    def __init__(self):
        self.n = 0

    def toggle_pause(self):
        self.n += 1


def user32(register_ok, n_hotkeys=2):
    msgs = [0x0312] * n_hotkeys + [0x0113]  # two WM_HOTKEY, one WM_TIMER, then WM_QUIT
    seen = {}

    def register(hwnd, ident, mods, vk):
        seen["args"] = (hwnd, ident, mods, vk)
        return 1 if register_ok else 0

    def get_message(pmsg, hwnd, lo, hi):
        if not msgs:
            return 0
        pmsg._obj.message = msgs.pop(0)
        return 1
    d = FakeDLL(RegisterHotKey=register, GetMessageW=get_message)
    d.seen, d.msgs = seen, msgs
    return d


u = user32(True)
as_windows({"user32": lambda: u})
try:
    st = St()
    t = hm.start_hotkey(st)
    t.join(2)
finally:
    restore()
check("RegisterHotKey(Ctrl+Alt+H, no repeat) used on Windows",
      u.seen.get("args") == (None, 1, 0x0001 | 0x0002 | 0x4000, 0x48))
check("each WM_HOTKEY toggles pause once (other messages ignored)", st.n == 2)

# taken by another app: falls back to the keyboard listener, with the Ctrl/Alt double-check
made = []


class Listener:
    def __init__(self, on_press, on_release):
        made.append(self)

    def start(self):
        pass


kb = types.ModuleType("pynput.keyboard")
kb.Key = types.SimpleNamespace(ctrl=1, ctrl_l=2, ctrl_r=3, alt=4, alt_l=5, alt_r=6, alt_gr=7)
kb.Listener = Listener
sys.modules["pynput.keyboard"] = kb
sys.modules["pynput"].keyboard = kb
u = user32(False)
as_windows({"user32": lambda: u})
try:
    got = hm.start_hotkey(St())
finally:
    restore()
check("Ctrl+Alt+H taken by another app: keyboard listener instead", got is made[0] if made else False)

# ---- a second launch shows the running copy's window (named event)
events = {}  # name -> [signalled]


class Kernel32:
    def __init__(self):
        self.closed = []
        self.OpenEventW = Fn(lambda access, inherit, name: id(events[name]) if name in events else 0)
        self.CreateEventW = Fn(self._create)
        self.SetEvent = Fn(self._set)
        self.CloseHandle = Fn(lambda h: self.closed.append(h) or 1)
        self.WaitForSingleObject = Fn(self._wait)

    def _create(self, sa, manual, initial, name):
        events.setdefault(name, threading.Event())
        return id(events[name])

    def _find(self, h):
        h = h.value if isinstance(h, ctypes.c_void_p) else h
        return next(e for e in events.values() if id(e) == h)

    def _set(self, h):
        self._find(h).set()
        return 1

    def _wait(self, h, ms):
        e = self._find(h)
        e.wait()
        e.clear()  # auto-reset
        return 0


allowed = []
k32 = Kernel32()
fake_u32 = FakeDLL(AllowSetForegroundWindow=lambda who: allowed.append(who) or 1)
as_windows({"kernel32": lambda: k32, "user32": lambda: fake_u32})
try:
    check("no running copy: nothing to signal", hm.signal_running_instance() is False)
    shown = []
    t = hm.listen_for_show(lambda: shown.append(1))
    ok1 = hm.signal_running_instance()
    time.sleep(0.2)
    ok2 = hm.signal_running_instance()
    time.sleep(0.2)
finally:
    restore()
check("second launch signals the running copy", ok1 and ok2 and t is not None and t.daemon)
check("...which shows its window once per launch", shown == [1, 1])
check("...and may come to the front (AllowSetForegroundWindow ASFW_ANY)", allowed == [-1, -1])
check("...and the event handle is closed again", len(k32.closed) == 2)
check("not Windows: no event, the old message is shown",
      hm.signal_running_instance() is False and hm.listen_for_show(lambda: None) is None)

# ---- start at sign-in: Run value parsing, moved exe, exe inside the zip
check("quoted Run command", hm._command_exe('"C:\\Users\\Jo Doe\\Ghost Mouse\\HandMouse.exe" --minimized')
      == "C:\\Users\\Jo Doe\\Ghost Mouse\\HandMouse.exe")
check("unquoted Run command", hm._command_exe("C:\\Apps\\HandMouse.exe --minimized") == "C:\\Apps\\HandMouse.exe")
tmp = tempfile.gettempdir()
check("exe in the temp folder (opened from the zip) is spotted",
      hm._in_temp_folder(os.path.join(tmp, "Temp1_HandMouse-Windows.zip", "HandMouse.exe")))
check("exe elsewhere is not", not hm._in_temp_folder(os.path.join(os.path.dirname(tmp.rstrip(os.sep)) or "/", "x", "y.exe"))
      and not hm._in_temp_folder(tmp + "x" + os.sep + "HandMouse.exe"))

reg = {}


class Key:
    def __enter__(self): return self
    def __exit__(self, *a): return False


winreg = types.ModuleType("winreg")
winreg.HKEY_CURRENT_USER, winreg.KEY_SET_VALUE, winreg.REG_SZ = 1, 2, 1
winreg.OpenKey = lambda *a: Key()


def query(k, name):
    if name not in reg:
        raise FileNotFoundError(name)
    return reg[name], 1


winreg.QueryValueEx = query
winreg.SetValueEx = lambda k, name, r, t, v: reg.__setitem__(name, v)
winreg.DeleteValue = lambda k, name: reg.pop(name)
sys.modules["winreg"] = winreg
here = tempfile.mkdtemp(prefix="gm-app-", dir=os.path.expanduser("~"))
exe = os.path.join(here, "HandMouse.exe")
open(exe, "w").close()
real_exe = sys.executable
sys.platform, sys.frozen, sys.executable = "win32", True, exe
try:
    check("autostart off: left alone", hm.repair_autostart() is False and reg == {})
    reg["GhostMouse"] = '"C:\\Old place\\HandMouse.exe" --minimized'
    fixed = hm.repair_autostart()
    check("exe moved since autostart was turned on: Run value points here now",
          fixed and hm._command_exe(reg["GhostMouse"]) == exe and reg["GhostMouse"].endswith(" --minimized"))
    reg["GhostMouse"] = f'"{exe}" --minimized'
    check("Run value still valid: left alone", hm.repair_autostart() is False)
    other = os.path.join(here, "Other.exe")
    open(other, "w").close()
    reg["GhostMouse"] = f'"{other}" --minimized'
    check("another existing copy (installed vs portable) keeps it", hm.repair_autostart() is False
          and reg["GhostMouse"] == f'"{other}" --minimized')

    # the window's checkbox refuses an exe that runs from inside the zip (a temp folder)
    reg.clear()
    sys.executable = os.path.join(tmp, "Temp1_HandMouse-Windows.zip", "HandMouse.exe")
    told = []
    real_notify, hm.notify = hm.notify, lambda msg, *a: told.append(msg)
    var = types.SimpleNamespace(v=None, set=lambda v: setattr(var, "v", v))
    panel = types.SimpleNamespace(auto_var=var, update_tray=lambda: None)
    try:
        hm.ControlPanel.set_autostart(panel, True)
    finally:
        hm.notify = real_notify
    check("start at sign-in from inside the zip: refused with an explanation",
          reg == {} and told and "zip" in told[0] and var.v is False)
    sys.executable = exe
    hm.ControlPanel.set_autostart(panel, True)
    check("...from a real folder: turned on", hm._command_exe(reg.get("GhostMouse", "")) == exe and var.v is True)
finally:
    sys.platform, sys.executable = real_platform, real_exe
    del sys.frozen
    import shutil
    shutil.rmtree(here, ignore_errors=True)

print("ALL OK" if all(R) else f"{R.count(False)} FAILED")
sys.exit(0 if all(R) else 1)
