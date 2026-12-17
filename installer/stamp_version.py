"""Release builds: put the version into hand_mouse.py (VERSION = "dev" -> "1.0.42", used by
the update check) and write version_info.txt for PyInstaller's --version-file (Windows).
    python installer/stamp_version.py 1.0.42"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VERSION_INFO = """VSVersionInfo(
  ffi=FixedFileInfo(filevers={t}, prodvers={t}, mask=0x3f, flags=0x0, OS=0x40004,
                    fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', 'Ghost Mouse'),
      StringStruct('FileDescription', 'Ghost Mouse'),
      StringStruct('FileVersion', '{v}'),
      StringStruct('InternalName', 'HandMouse'),
      StringStruct('LegalCopyright', 'Ghost Mouse contributors'),
      StringStruct('OriginalFilename', 'HandMouse.exe'),
      StringStruct('ProductName', 'Ghost Mouse'),
      StringStruct('ProductVersion', '{v}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""


def main(version):
    nums = [int(p) for p in version.split(".")]  # must be all numbers, e.g. 1.0.42
    path = os.path.join(ROOT, "hand_mouse.py")
    with open(path, encoding="utf-8") as f:
        src = f.read()
    src, n = re.subn(r'^VERSION = "dev"', f'VERSION = "{version}"', src, count=1, flags=re.M)
    if n != 1:
        sys.exit('hand_mouse.py has no line starting with VERSION = "dev"')
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(src)
    t = tuple((nums + [0, 0, 0, 0])[:4])
    with open(os.path.join(ROOT, "version_info.txt"), "w", encoding="utf-8") as f:
        f.write(VERSION_INFO.format(t=t, v=version))
    print(f"version {version}")


if __name__ == "__main__":
    main(sys.argv[1])
