"""Draw the Ghost Mouse app icon (the tray cursor arrow on a dark rounded square) and write
icon.ico (Windows, 16-256 px), icon.icns (macOS) and icon.png next to this file.
    python assets/make_icons.py"""
import os

from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
# Same arrow as tray_image() in hand_mouse.py (64x64 coordinates).
ARROW = [(14, 6), (48, 28), (32, 31), (41, 49), (34, 52.6), (25, 34.6), (14, 46)]


def icon(size=1024):
    s = size / 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, size - 1, size - 1], radius=int(14 * s), fill=(22, 24, 35, 255),
                        outline=(42, 46, 66, 255), width=max(1, int(1.2 * s)))
    # arrow scaled to ~80% and centered (its box is x 14..48, y 6..52.6)
    k, cx, cy = 0.82, 31, 29.3
    pts = [((x - cx) * k * s + size / 2, (y - cy) * k * s + size / 2) for x, y in ARROW]
    d.polygon(pts, fill=(124, 108, 255, 255))
    return img


if __name__ == "__main__":
    big = icon(1024)
    big.resize((512, 512), Image.LANCZOS).save(os.path.join(HERE, "icon.png"))
    big.resize((256, 256), Image.LANCZOS).save(
        os.path.join(HERE, "icon.ico"), sizes=[(n, n) for n in (16, 20, 24, 32, 40, 48, 64, 128, 256)])
    big.save(os.path.join(HERE, "icon.icns"))
    print("wrote icon.png, icon.ico, icon.icns")
