#!/bin/sh
# Window tests on a virtual screen:
#   xvfb-run -a -s "-screen 0 1366x768x24 +extension RECORD" sh tests/run_ui.sh [screenshot dir]
# Needs stalonetray (a tray for the icon) and a Python with tkinter ($PYTHON, default python3).
cd "$(dirname "$0")/.." || exit 1
PY=${PYTHON:-python3}
stalonetray >/dev/null 2>&1 &
TRAY=$!
sleep 1
rc=0
for mode in normal minimized calib restart; do
    echo "== $mode"
    "$PY" -u tests/test_ui.py "$mode" "$@" || rc=1
done
kill $TRAY 2>/dev/null
exit $rc
