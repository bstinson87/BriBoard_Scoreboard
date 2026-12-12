"""
Run this from the Scoreboard folder BEFORE restarting the service:

    cd ~/Scoreboard && python3 check_install.py

It imports every part of the scoreboard the same way the service does and
says exactly which file or config.py setting is missing, instead of the
service silently crash-looping.
"""
import importlib
import os
import re
import sys

sys.path.insert(0, os.getcwd())

MODULES = [
    "config",
    "control.state", "control.setup", "control.custom", "control.single_game", "control.favorites",
    "matrix.logos", "matrix.emoji_text", "matrix.custom_display", "matrix.render", "matrix.display",
    "sources.team_logos", "sources.live_scores", "sources.single_game",
    "sources.yahoo", "sources.espn",
    "poller", "control.server", "updater.updater",
]

OPTIONAL_PACKAGES = {"yfpy": "Yahoo fantasy", "espn_api": "ESPN fantasy"}   # only needed for fantasy leagues

problems = 0
for name in MODULES:
    try:
        importlib.import_module(name)
        print(f"  ok       {name}")
    except Exception as exc:  # noqa: BLE001 - we want to report anything
        msg = str(exc)
        m = re.search(r"No module named '([\w.]+)'", msg)
        if m and m.group(1).split(".")[0] in OPTIONAL_PACKAGES:
            pkg = m.group(1).split(".")[0]
            print(f"  note     {name}: {pkg} not installed - fine unless you use {OPTIONAL_PACKAGES[pkg]} "
                  f"(pip install --break-system-packages {pkg})")
            continue
        problems += 1
        print(f"  PROBLEM  {name}: {type(exc).__name__}: {exc}")
        n = re.search(r"cannot import name '(\w+)' from '([\w.]+)'", msg)
        if m and m.group(1).split(".")[0] in ("matrix", "control", "sources"):
            path = m.group(1).replace(".", "/") + ".py"
            print(f"           -> the file {path} is missing: copy it into ~/Scoreboard/{path}")
        elif m:
            print(f"           -> a Python package is missing: pip install --break-system-packages {m.group(1).split('.')[0]}")
        elif n and n.group(2) == "config":
            print(f"           -> add {n.group(1)} to config.py (tell Claude the name for the exact line)")
        elif n:
            print(f"           -> {n.group(2)} is an older version than the rest: replace it with the newest copy")

try:
    from matrix import emoji_text
    if emoji_text._emoji_font() is None:
        print("  note     emoji font not found - emoji in team names will be left out. "
              "Install it with: sudo apt install fonts-noto-color-emoji")
    else:
        print("  ok       emoji font")
except Exception:  # noqa: BLE001
    pass

print()
if problems:
    print(f"{problems} problem(s) found - fix those, run this again, then restart the service.")
    sys.exit(1)
print("Everything imports. Restart with:  sudo systemctl restart scoreboard")
