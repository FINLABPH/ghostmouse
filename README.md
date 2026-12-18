# Ghost Mouse

Turn your webcam into a mouse: move, click, drag and scroll with your bare hand (right or left),
for work and for games. Free for Windows, macOS and Linux; everything runs on your computer.

**Website, downloads and an in-browser demo:** https://finlabph.github.io/ghostmouse/

## Download (no Python needed)
Get the file for your computer from the **Releases** page (right side of the repo page):

- **Windows** (recommended): [`GhostMouse-Setup.exe`](https://github.com/FINLABPH/ghostmouse/releases/latest/download/GhostMouse-Setup.exe)
  1. Open the downloaded file. If your browser asks, choose **Keep**.
  2. If *Windows protected your PC* appears, click **More info → Run anyway** (the app isn't
     code-signed, so Windows doesn't recognise it yet).
  3. Click **Install**. No admin rights needed; Ghost Mouse opens by itself when it's done,
     with a quick tour of the gestures and a 20-second check that fits the clicks to your hand.

  It installs to your user folder with a Start menu and desktop shortcut (untick the desktop
  one if you like; *start when I sign in* is off unless you tick it). Uninstall from
  Settings → Apps. When a new version is out the app shows a banner; running the new installer
  updates it in place and keeps your settings.
  **Portable** (no install): [`HandMouse-Windows.zip`](https://github.com/FINLABPH/ghostmouse/releases/latest/download/HandMouse-Windows.zip)
  → unzip → double-click `HandMouse.exe` (starts a little slower than the installed app).
- **macOS (Apple Silicon, M1 and newer)**: `HandMouse-macOS.zip`. **Intel Mac**: `HandMouse-macOS-Intel.zip`.
  Unzip and double-click `HandMouse.app`. The first time, macOS blocks it: open
  System Settings → Privacy & Security, scroll down and click **Open Anyway**.
  Then allow **Camera** and **Accessibility** for it in the same place.
- **Linux** (x86-64): `HandMouse-Linux.tar.gz` → extract → `./HandMouse`. Needs an X11 session (not Wayland);
  if it complains about `libEGL`, run `sudo apt install libegl1 libgles2`. The tray icon needs a
  desktop with a system tray / AppIndicator support.

## Run from source
Python 3.9–3.13 and a webcam.

    pip install -r requirements.txt
    python hand_mouse.py

The hand model (~8 MB) downloads automatically on first run.

The downloaded apps check GitHub for a newer release at most once a day and show
*Update available* in the window and tray menu (turn it off with **Check for updates**).
Running from source never checks.

## Using it
Open Ghost Mouse and its window appears:
- At the top, a **status light** that says what it sees right now (*Tracking*, *Click*,
  *Scrolling*, *No hand · show your right hand*, *Paused*...) and a big **Pause / Resume**
  button (the camera turns off while paused; **Space** in the window does the same)
- **Camera view** with your hand drawn on it
- **Hand:** Right or Left - **Move with:** Whole hand, or **Index finger** (rest your wrist and
  steer with your fingertip: the least arm movement) - **Speed**
- **Gestures** tab: the gesture guide; the gesture it's seeing right now lights up
- **Settings** tab: gesture style (*Pinch* for everyday use, *Finger gun* for games),
  **Game mode**, scroll speed, **Calibrate** (fit the clicks to your hand), an optional
  **status badge** in the screen corner (shows click / drag / scroll / paused while the window
  is closed), **Start when the computer starts** and **Check for updates**

Your choices are remembered. Closing the window keeps Ghost Mouse running in the tray (Windows/Linux):
click the tray icon to open the window again, or right-click it for quick settings and **Quit**.
On macOS, closing the window quits.

**Ctrl+Alt+H** pauses and resumes from anywhere.

## Gestures (right hand, palm toward the camera)
| Gesture | Action |
|---|---|
| Open hand, move it | Move the cursor like a trackpad: slow small moves are precise, a quick flick crosses the screen |
| Thumb + index pinch | Left click; hold to drag; pinch twice fast to double-click (the second pinch snaps back onto the first one's spot, so a little hand wobble doesn't break it). While dragging, slow moves are extra fine for selecting text; a quick move still goes far |
| Thumb + middle pinch | Right click |
| Peace sign (index + middle up) | Scroll like a joystick: tilt your hand a little up or down and hold. Further = faster. Move it left or right to scroll sideways (wide spreadsheets); a scroll sticks to the direction it started in until you come back to the middle |
| Fist | Freeze the cursor so you can move your hand back to a comfy spot |
| Hand at the left/right edge of the camera view | Cursor keeps gliding that way, e.g. onto your other monitor |
| Your other hand on the keyboard | Works together with the gestures: Ctrl + pinch opens a link in a new tab (Cmd on a Mac), Ctrl + scroll zooms, Shift + pinch extends a selection |

Keep your hand low and relaxed: it doesn't need to point at the screen. Movement is measured
relative to your hand's size, so it feels the same whether you sit close to the camera or far away.
Works across all your monitors.

## Gaming: Finger gun style + Game mode
In **Settings** choose **Finger gun (games)** and tick **Game mode** (Windows/Linux):

| Gesture | Action |
|---|---|
| Point with your index finger (finger gun) | Aim / move |
| Thumb down onto the side of your index | Left button, held while down (shoot, drag) |
| Middle finger up next to the index | Right button, held while up (aim down sights) |
| Index + pinky up, tilt and hold | Scroll (switch weapons) |
| Fist | Freeze |
| Hand at the left/right edge | Keep turning |

Game mode sends raw mouse movement like a real mouse (games ignore cursor jumps), with no
acceleration and lighter smoothing, so your aim stays predictable. Tune it with the **Speed** slider.

## Options
    --camera 1           use another webcam
    --speed 1.5          faster cursor (also in the tray menu)
    --scroll-speed 2     faster scrolling (also in the tray menu)
    --hand Left          track the left hand (also in the app window)
    --pointer finger     move with the index finger (also in the app window)
    --style trigger      finger-gun gestures (also in the app window)
    --game               game mode: raw mouse movement (also in the app window)
    --minimized          start hidden in the tray
    --window             simple mode: camera window only, no app window
    --absolute           old mode: hand position maps straight to the screen
    --autostart on|off   start at login, then exit

## OS notes
- **macOS**: when running from source, allow Camera and Accessibility for your terminal
  (System Settings → Privacy & Security).
- **Linux**: works on X11. On Wayland, mouse control may be blocked; log in with an X11 session.
- If it follows the wrong hand, switch **Hand** in the app window.
- Clicks not registering, or the cursor too fast or slow: **Settings → Calibrate**, and the **Speed** slider.
