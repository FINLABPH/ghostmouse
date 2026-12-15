# Ghost Mouse

Control your mouse with your right hand using your webcam.

**Website and downloads:** https://finlabph.github.io/ghostmouse/

## Download (no Python needed)
Get the file for your computer from the **Releases** page (right side of the repo page):

- **Windows**: `HandMouse-Windows.zip` → unzip → double-click `HandMouse.exe`.
  If SmartScreen warns you, click *More info → Run anyway*.
- **macOS**: `HandMouse-macOS.zip` → unzip → right-click `HandMouse.app` → *Open* (first time only).
  Then allow it in System Settings → Privacy & Security → **Camera** and **Accessibility**.
- **Linux**: `HandMouse-Linux.tar.gz` → extract → `./HandMouse`

## Run from source
Python 3.9–3.13 and a webcam.

    pip install -r requirements.txt
    python hand_mouse.py

The hand model (~8 MB) downloads automatically on first run.

## Gestures (right hand, palm toward the camera)
| Gesture | Action |
|---|---|
| Open hand, move it | Move cursor |
| Thumb + index pinch | Left click; hold to drag; pinch twice fast to double-click |
| Thumb + middle pinch | Right click |
| Index + middle up (peace sign) | Scroll: move hand up/down |
| Fist | Clutch: cursor freezes so you can re-center your hand |

In the preview window: **p** pauses/resumes, **q** or **Esc** quits.

## Options
    --camera 1          use another webcam
    --margin 0.25       bigger = less hand movement needed to reach screen edges
    --scroll-speed 40   faster scrolling
    --hand Left         track the left hand instead
    --no-preview        hide the camera window (Ctrl+C to quit)

## OS notes
- **macOS**: allow Camera and Accessibility for your terminal (System Settings → Privacy & Security).
- **Linux**: works on X11. On Wayland, mouse control may be blocked; log in with an X11 session.
- If it tracks the wrong hand, run with `--hand Left`.
