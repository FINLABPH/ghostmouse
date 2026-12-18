"""Gesture engine on REAL hands: photos of known hand signs run through the real MediaPipe
hand model (mirrored, like the app does with the camera frame), and the landmarks fed to
GestureMouse in both styles. Checks that each sign does what it should (and nothing else).

    python3 -I tests/test_real_hands.py [--table]

The photos are downloaded on first run into a cache (pinned commits, nothing is committed):
  * Sign Language Digits Dataset, github.com/ardamavi/Sign-Language-Digits-Dataset (Apache-2.0):
    ASL digits 1 = pointing, 2 = peace, 3 = thumb + index + middle out, 4 = four fingers (thumb
    folded), 5 = open hand, 7 = thumb on ring tip, 8 = thumb on middle tip (right pinch),
    9 = thumb on index tip (left pinch, the others up)
  * MediaPipe gesture recognizer test data, github.com/google-ai-edge/mediapipe (Apache-2.0):
    call (thumb + pinky out), four, rock (index + pinky)
  * mediapipe-samples images, github.com/google-ai-edge/mediapipe-samples (Apache-2.0):
    thumbs up / down (a fist with the thumb out), pointing up, victory, open hands
Each photo is also tried rotated +-20 degrees and darkened. Skips (passes) when mediapipe, the
model or the network isn't there.
"""
import collections
import os
import sys
import tempfile
import types
import urllib.request
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TABLE = "--table" in sys.argv
events = []


class _Mouse:
    position = (960, 540)
    def press(self, b): events.append("press" + b)
    def release(self, b): events.append("release" + b)
    def click(self, b, n=1): events.append("click" + b)
    def scroll(self, dx, dy): events.append("scroll")


_m = types.ModuleType("pynput.mouse")
_m.Controller = _Mouse
_m.Button = types.SimpleNamespace(left="L", right="R")
sys.modules["pynput"] = types.ModuleType("pynput")
sys.modules["pynput.mouse"] = _m
sys.path.insert(0, ROOT)
import hand_mouse as hm  # noqa: E402


def skip(why):
    print("SKIP", why)
    sys.exit(0)


try:
    import cv2
    import numpy as np
    import mediapipe as mp
    from mediapipe.tasks.python import BaseOptions, vision
except Exception as e:  # noqa: BLE001
    skip(f"mediapipe / opencv not available ({e})")

MODEL = next((p for p in (hm.MODEL_PATH, os.path.join(ROOT, "docs", "models", "hand_landmarker.task"))
              if os.path.exists(p)), None)
if MODEL is None:
    skip("no hand_landmarker.task model")

DIGITS = ("https://raw.githubusercontent.com/ardamavi/Sign-Language-Digits-Dataset/"
          "4b09433ef9d5c60602e8805bb54b8aa2428527f8/Dataset/{c}/IMG_{n}.JPG")
MP = ("https://raw.githubusercontent.com/google-ai-edge/mediapipe/4898baa0c4458a1badb35cf005f44a12cc7ce1c0/"
      "mediapipe/model_maker/python/vision/gesture_recognizer/testdata/raw_data/{c}/{n}.jpg")
SAMPLES = "https://raw.githubusercontent.com/google-ai-edge/mediapipe-samples/a5d5037e07f92f9919f4cc595d9f537249c0e471/"
DIGIT_IMAGES = {
    "1": "1119 1200 1281 4070 4150 4234 4318 4404 4487 4585 4685 4766 4857 4937 5018",
    "2": "1120 1201 1282 4071 4151 4235 4319 4405 4488 4586 4686 4767 4858 4938 5019",
    "3": "1121 1202 1283 4072 4152 4236 4309 4394 4479 4577 4677 4758 4849 4929 5010",
    "4": "1122 1203 1284 4073 4153 4237 4321 4407 4490 4588 4678 4759 4840 4920 5001",
    "5": "1123 1204 1285 4074 4154 4238 4322 4408 4491 4589 4679 4760 4841 4921 5002",
    "7": "1125 1206 1287 4076 4156 4240 4324 4410 4493 4591 4681 4762 4843 4923 5004",
    # 1126 is really a "9" (thumb on the index), 1278 the model reads wrongly: both left out
    "8": "1197 4067 4147 4231 4314 4399 4484 4583 4672 4753 4834 4914 4994",
    "9": "1127 1208 1289 4078 4158 4242 4326 4412 4495 4593 4693 4775 4865 4945 5026",
}
MP_IMAGES = {
    "call": "0413d5c5-f5ba-476f-a921-ea5e967692a9 044768ad-1709-44ba-b041-c2f8cbe4c166 "
            "0e022ee9-74fd-44fe-adad-60c11835e44f 143f8b21-1dc3-4383-bf36-0a54244dfbc0 "
            "172ba7f6-c6ba-4398-89a2-25375dccfefa 17b3aa02-dc4d-448d-8601-e2b67193d436 "
            "17d804b5-7118-462d-8191-58d764f591b8 1d65a858-623a-4984-9420-958c7e870c3e "
            "1f5fb137-c7a9-435b-85dd-6d7b63ea233a 21de0cfe-af9f-42c2-95d4-aa3d852e7dad",
    "four": "06aa70cc-a12a-4b1e-85cf-e54d44c19a3a 077fa4bf-a99e-496b-b895-709afc614eec "
            "07a5a144-c635-4441-aedb-5c8e9da79aac 07fdea90-1102-4419-a3af-b394cb29531b "
            "0c960166-75b0-4c1b-a3cc-2ddbd5a21703 105f8f8e-ccd6-45a0-b22a-e314930bc13e "
            "116292ef-5947-4d6c-a479-630ebb8a1050 15a73593-b13e-4a1b-99bb-51775cfdfc42 "
            "249c5023-6106-447a-84ac-17eb4713731b 25bb4c45-e40b-482c-b588-04db60b7e450",
    "rock": "026fd791-8f64-4fae-8cb0-0e01dc4362ce 055f8be9-f7fd-4c7f-ad3f-7b404b6489c3 "
            "09a619ab-cdf7-4a66-911f-347113f050f1 0c6628ea-4a8c-49c9-b7cf-c30aef18dc3d "
            "0cc7ad09-ae5f-45a8-b264-4216176369b6 10eacf4b-8aaf-46d9-be21-7fb8d8353005 "
            "15cb4e8b-ba1d-46f1-8456-247016a599a4 18e20af8-8fe1-48d4-bd0e-83fa9e2db88e "
            "1bed937b-7ae4-4070-891c-daf69415da41 20e2164d-3473-4d42-8755-22cdbd4417ba",
}
SAMPLE_IMAGES = {
    "thumbs": ["examples/gesture_recognizer/ios/GestureRecognizer/images/thumbs_up.jpg",
               "examples/gesture_recognizer/ios/GestureRecognizer/images/thumbs_down.jpg",
               "examples/gesture_recognizer/android/app/src/main/assets/sample_gesture.jpg",
               "examples/hand_landmarker/android/app/src/main/assets/sample_hand.jpg"],
    "point": ["examples/gesture_recognizer/ios/GestureRecognizer/images/pointing_up.jpg"],
    "victory": ["examples/gesture_recognizer/ios/GestureRecognizer/images/victory.jpg"],
    "open": ["examples/hand_landmarker/ios/HandLandmarker/images/woman_hands.jpg"],
}
# Sign names used below: what each photo shows.
SIGN = {"1": "point", "2": "peace", "3": "peace3", "4": "open", "5": "open", "7": "thumb-ring",
        "8": "pinch-middle", "9": "pinch-index", "call": "call", "four": "open", "rock": "rock",
        "thumbs": "fist", "point": "point", "victory": "peace", "open": "open"}


def image_list():
    out = []
    for c, names in DIGIT_IMAGES.items():
        out += [(SIGN[c], f"asl{c}_{n}.jpg", DIGITS.format(c=c, n=n)) for n in names.split()]
    for c, names in MP_IMAGES.items():
        out += [(SIGN[c], f"mp_{c}_{n[:8]}.jpg", MP.format(c=c, n=n)) for n in names.split()]
    for c, paths in SAMPLE_IMAGES.items():
        out += [(SIGN[c], "mps_" + os.path.basename(p), SAMPLES + p) for p in paths]
    return out


def fetch(cache, items):
    os.makedirs(cache, exist_ok=True)

    def get(item):
        path = os.path.join(cache, item[1])
        if not os.path.exists(path):
            try:
                with urllib.request.urlopen(item[2], timeout=20) as r:
                    data = r.read()
            except Exception:  # noqa: BLE001 - offline, moved: just skip that photo
                return None
            with open(path + ".part", "wb") as f:
                f.write(data)
            os.replace(path + ".part", path)
        return path

    with ThreadPoolExecutor(8) as ex:
        return list(ex.map(get, items))


def variants(img):
    h, w = img.shape[:2]
    yield "orig", img
    for a in (-20, 20):
        rot = cv2.getRotationMatrix2D((w / 2, h / 2), a, 1.0)
        yield f"rot{a}", cv2.warpAffine(img, rot, (w, h), borderMode=cv2.BORDER_REPLICATE)
    yield "dark", (img * 0.45).astype(np.uint8)


def action(lm, aspect, style):
    """What the app does when this hand is held still for a few frames."""
    events.clear()
    gm = hm.GestureMouse(1920, 1080, style=style)
    gm.aspect = aspect
    for i in range(8):
        gm.update(lm, 1.0 + i / 30)
    if "pressL" in events:
        return "LEFT" if style == "pinch" else "SHOOT"
    if "clickR" in events:
        return "RIGHT"
    if "pressR" in events:
        return "aim+right"
    if gm.state.startswith("clutch"):
        return "fist"
    if "scroll" in events or gm.scroll_ref is not None:
        return "scroll"
    return "move" if style == "pinch" else "aim"


def main():
    items = image_list()
    cache = os.path.join(tempfile.gettempdir(), "ghost_mouse_real_hands")
    paths = fetch(cache, items)
    if sum(p is not None for p in paths) < 0.8 * len(items):
        skip(f"could not download the test photos (offline?) - got {sum(p is not None for p in paths)}")
    lmk = vision.HandLandmarker.create_from_options(vision.HandLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=MODEL), running_mode=vision.RunningMode.IMAGE,
        num_hands=1, min_hand_detection_confidence=0.5))
    table = {s: collections.defaultdict(collections.Counter) for s in ("pinch", "trigger")}
    P = types.SimpleNamespace
    for (sign, name, _), path in zip(items, paths):
        img = cv2.imread(path) if path else None
        if img is None:
            continue
        if max(img.shape[:2]) < 300:  # the 100x100 digit photos: the model wants more pixels
            img = cv2.resize(img, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
        for _, v in variants(img):
            v = cv2.flip(v, 1)  # the app mirrors the camera frame before detection
            res = lmk.detect(mp.Image(image_format=mp.ImageFormat.SRGB,
                                      data=np.ascontiguousarray(cv2.cvtColor(v, cv2.COLOR_BGR2RGB))))
            if not res.hand_landmarks:
                continue
            lm = [P(x=p.x, y=p.y, z=p.z) for p in res.hand_landmarks[0]]
            for style in table:
                table[style][sign][action(lm, v.shape[1] / v.shape[0], style)] += 1
    lmk.close()

    for style, t in table.items():
        print(f"--- {style} style (sign: what the app did, over photos x 4 variants)")
        for sign in sorted(t):
            print(f"  {sign:13s} " + ", ".join(f"{a} {n}" for a, n in t[sign].most_common()))
    if TABLE:
        return 0

    fails = 0

    def rate(style, signs, acts):
        signs, acts = signs.split(), acts.split()
        tot = sum(sum(table[style][s].values()) for s in signs)
        hit = sum(table[style][s][a] for s in signs for a in acts)
        return hit / tot if tot else float("nan"), tot

    def check(style, signs, acts, lo=None, hi=None):
        nonlocal fails
        r, tot = rate(style, signs, acts)
        ok = tot >= 4 and (lo is None or r >= lo) and (hi is None or r <= hi)
        want = (f">= {lo:.0%}" if lo is not None else "") + (f"<= {hi:.0%}" if hi is not None else "")
        print(("PASS " if ok else "FAIL ") + f"{style}: {signs} -> {acts}: {r:.0%} of {tot} (want {want})")
        fails += not ok

    # pinch style (the default)
    check("pinch", "open", "move", lo=1.0)
    check("pinch", "pinch-index", "LEFT", lo=0.9)
    check("pinch", "pinch-middle", "RIGHT", lo=0.85)
    check("pinch", "pinch-middle", "LEFT", hi=0.05)
    check("pinch", "peace peace3", "scroll", lo=0.85)
    check("pinch", "peace peace3", "LEFT RIGHT", hi=0.0)
    check("pinch", "point", "RIGHT", hi=0.0)  # thumb resting on the curled middle finger
    check("pinch", "point rock call thumb-ring", "LEFT RIGHT", hi=0.04)
    check("pinch", "fist", "fist", lo=1.0)
    # trigger style (finger gun)
    check("trigger", "open", "SHOOT", hi=0.0)  # thumb folded across an open palm isn't a shot
    check("trigger", "pinch-index pinch-middle", "SHOOT", hi=0.03)
    check("trigger", "rock", "scroll", lo=0.75)
    check("trigger", "peace3", "aim+right", lo=0.9)
    check("trigger", "fist", "fist", lo=1.0)
    print("ALL OK" if not fails else f"{fails} FAILED")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
