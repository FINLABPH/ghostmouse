# Ghost Mouse

Control your mouse with your right hand using your webcam.

**Website and downloads:** https://finlabph.github.io/ghostmouse/

## Download (no Python needed)
Get the file for your computer from the **Releases** page (right side of the repo page):

- **Windows**: `HandMouse-Windows.zip` → unzip → double-click `HandMouse.exe`.
  If SmartScreen warns you, click *More info → Run anyway*.
- **macOS (Apple Silicon, M1 and newer)**: `HandMouse-macOS.zip`. **Intel Mac**: `HandMouse-macOS-Intel.zip`.
  Unzip and double-click `HandMouse.app`. The first time, macOS blocks it: open
  System Settings → Privacy & Security, scroll down and click **Open Anyway**.
  Then allow **Camera** and **Accessibility** for it in the same place.
- **Linux**: `HandMouse-Linux.tar.gz` → extract → `./HandMouse`. Needs an X11 session (not Wayland);
  if it complains about `libEGL`, run `sudo apt install libegl1 libgles2`. The tray icon needs a
  desktop with a system tray / AppIndicator support.

## Run from source
Python 3.9–3.13 and a webcam.

    pip install -r requirements.txt
    python hand_mouse.py

The hand model (~8 MB) downloads automatically on first run.

## Using it
On Windows and Linux, Ghost Mouse runs in the background with an icon near the clock.
Right-click the icon to:
- **Pause** hand control (the camera turns off while paused)
- **Show camera**, to see what it sees
- Set **Cursor speed** and **Scroll speed** (Slow / Normal / Fast, remembered)
- Turn on **Start when computer starts**
- **Quit**

**Ctrl+Alt+H** pauses and resumes from anywhere.
On macOS it runs with a camera window: **p** pauses, **q** quits.

## Gestures (right hand, palm toward the camera)
| Gesture | Action |
|---|---|
| Open hand, move it | Move the cursor like a trackpad: slow small moves are precise, a quick flick crosses the screen |
| Thumb + index pinch | Left click; hold to drag; pinch twice fast to double-click |
| Thumb + middle pinch | Right click |
| Peace sign (index + middle up) | Scroll like a joystick: tilt your hand a little up or down and hold. Further = faster |
| Fist | Freeze the cursor so you can move your hand back to a comfy spot |

Keep your hand low and relaxed: it doesn't need to point at the screen.

## Options
    --camera 1           use another webcam
    --speed 1.5          faster cursor (also in the tray menu)
    --scroll-speed 2     faster scrolling (also in the tray menu)
    --hand Left          track the left hand instead
    --window             use a camera window instead of the tray icon
    --absolute           old mode: hand position maps straight to the screen
    --autostart on|off   start at login, then exit

## OS notes
- **macOS**: allow Camera and Accessibility for your terminal (System Settings → Privacy & Security).
- **Linux**: works on X11. On Wayland, mouse control may be blocked; log in with an X11 session.
- If it tracks the wrong hand, run with `--hand Left`.
