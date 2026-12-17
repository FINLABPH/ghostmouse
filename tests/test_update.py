"""Update check: version compare, once-a-day caching, errors/offline, the GitHub request.
Plain script, no network: python3 -I tests/test_update.py"""
import io
import json
import os
import sys
import types
import urllib.error

m = types.ModuleType("pynput.mouse"); m.Controller = object; m.Button = types.SimpleNamespace(left="L", right="R")
sys.modules["pynput"] = types.ModuleType("pynput"); sys.modules["pynput.mouse"] = m
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # repo root
import hand_mouse as hm  # noqa: E402

R = []


def check(name, ok):
    R.append(ok)
    print(("PASS " if ok else "FAIL ") + name)


def fetch_ok(tag):
    calls = []

    def f():
        calls.append(1)
        return tag
    f.calls = calls
    return f


def fail(exc):
    def f():
        raise exc
    return f


DAY, NOW = hm.UPDATE_INTERVAL, 1_800_000_000.0

STAMPED = hm.VERSION != "dev"  # CI may run the tests after installer/stamp_version.py
check("version is dev (source) or a release number", hm.VERSION == "dev" or hm.parse_version(hm.VERSION))
check("parse v1.0.42", hm.parse_version("v1.0.42") == (1, 0, 42))
check("parse dev / junk / empty", hm.parse_version("dev") is None and hm.parse_version("v1.x") is None
      and hm.parse_version(None) is None and hm.parse_version("") is None)
check("numeric, not text, compare (v1.0.10 > 1.0.9)", hm.newer_release("v1.0.10", "1.0.9") == "v1.0.10")

cur = "1.0.40"
tag, save = hm.check_for_update({}, NOW, fetch_ok("v1.0.41"), cur)
check("newer release is offered", tag == "v1.0.41" and save == {"update_checked": NOW, "update_latest": "v1.0.41"})
tag, save = hm.check_for_update({}, NOW, fetch_ok("v1.0.40"), cur)
check("same version: nothing offered, check remembered", tag is None and save["update_checked"] == NOW)
tag, save = hm.check_for_update({}, NOW, fetch_ok("v1.0.39"), cur)
check("older release: nothing offered", tag is None and save is not None)
tag, save = hm.check_for_update({}, NOW, fetch_ok("nightly"), cur)
check("unparseable tag: nothing offered", tag is None)

for name, exc in [("offline", urllib.error.URLError("no network")), ("timeout", TimeoutError()),
                  ("HTTP 403 rate limit", urllib.error.HTTPError(hm.UPDATE_API, 403, "x", {}, None)),
                  ("bad JSON", ValueError("x")), ("no tag_name", KeyError("tag_name"))]:
    tag, save = hm.check_for_update({}, NOW, fail(exc), cur)
    check(f"error ({name}) is swallowed, nothing saved (try again next start)", tag is None and save is None)
tag, save = hm.check_for_update({"update_latest": "v1.0.45"}, NOW, fail(OSError()), cur)
check("error but an earlier check found an update: still offered", tag == "v1.0.45")

f = fetch_ok("v1.0.50")
tag, save = hm.check_for_update({"update_checked": NOW - 3600, "update_latest": "v1.0.41"}, NOW, f, cur)
check("checked an hour ago: no request, cached answer used", not f.calls and tag == "v1.0.41" and save is None)
tag, save = hm.check_for_update({"update_checked": NOW - DAY - 1, "update_latest": "v1.0.41"}, NOW, f, cur)
check("checked over a day ago: asks again", f.calls and tag == "v1.0.50")
f = fetch_ok("v1.0.50")
tag, save = hm.check_for_update({"update_checked": NOW + 3 * DAY}, NOW, f, cur)
check("clock went backwards: asks again", f.calls and tag == "v1.0.50")
tag, save = hm.check_for_update({"update_checked": NOW - 60, "update_latest": "v1.0.40"}, NOW, f, "1.0.41")
check("cached tag older than the installed app (just updated): not offered", tag is None)

f = fetch_ok("v1.0.99")
check("turned off in settings: no request", hm.check_for_update({"update_check": False}, NOW, f, cur) == (None, None)
      and not f.calls)
check("running from source (dev): no request", hm.check_for_update({}, NOW, f, "dev") == (None, None)
      and not f.calls)
if not STAMPED:
    check("default (VERSION=dev) makes no request", hm.check_for_update({}, NOW, f) == (None, None) and not f.calls)

# the real request, with urlopen stubbed
seen = {}


def fake_urlopen(req, timeout=None):
    seen.update(url=req.full_url, ua=req.get_header("User-agent"), timeout=timeout)
    return io.BytesIO(json.dumps({"tag_name": "v1.0.77", "name": "Ghost Mouse v1.0.77"}).encode())


real = hm.urllib.request.urlopen
hm.urllib.request.urlopen = fake_urlopen
try:
    got = hm.fetch_latest_tag()
finally:
    hm.urllib.request.urlopen = real
check("fetch reads tag_name from the GitHub API", got == "v1.0.77" and seen["url"] == hm.UPDATE_API)
check("generic User-Agent, short timeout", seen["ua"] == "GhostMouse-update-check" and 0 < seen["timeout"] <= 10)

# stamp_version.py turns VERSION = "dev" into the release version
import re  # noqa: E402
src = open(os.path.join(os.path.dirname(hm.__file__), "hand_mouse.py"), encoding="utf-8").read()
check('hand_mouse.py has the line stamp_version.py replaces',
      len(re.findall(r'^VERSION = "(dev|[0-9.]+)"', src, re.M)) == 1)

print("ALL OK" if all(R) else f"{R.count(False)} FAILED")
sys.exit(0 if all(R) else 1)
