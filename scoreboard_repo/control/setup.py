"""
First-run / display setup: how many panels, brightness, time zone.

Choices are written into a clearly marked block at the end of config_local.py
(everything else in that file is left alone), a flag file records that setup
has been done, and the scoreboard service restarts to pick them up.
"""
import os
import re
import socket
import subprocess
import time
from zoneinfo import ZoneInfo

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE_DIR = os.environ.get("SCOREBOARD_SETUP_DIR", "/var/lib/scoreboard")
FLAG = os.path.join(STATE_DIR, "setup_done")
LOCAL_CONFIG = os.environ.get("SCOREBOARD_CONFIG_LOCAL") or os.path.join(APP_DIR, "config_local.py")

BEGIN = "# >>> display setup (managed by the web page - use Display setup to change) >>>"
END = "# <<< display setup <<<"

BRIGHTNESS = {"dim": 40, "normal": 60, "bright": 85}
TIMEZONES = [
    ("America/New_York", "Eastern (New York)"),
    ("America/Chicago", "Central (Chicago)"),
    ("America/Denver", "Mountain (Denver)"),
    ("America/Phoenix", "Arizona (no daylight saving)"),
    ("America/Los_Angeles", "Pacific (Los Angeles)"),
    ("America/Anchorage", "Alaska"),
    ("Pacific/Honolulu", "Hawaii"),
    ("America/Toronto", "Toronto"),
    ("America/Vancouver", "Vancouver"),
    ("Europe/London", "London"),
    ("Europe/Berlin", "Central Europe (Berlin)"),
    ("Australia/Sydney", "Sydney"),
]


def is_done():
    if os.path.exists(FLAG):
        return True
    # A board that has already been in use (it has saved a mode or favourites)
    # must never be sent back to the welcome screen by an update.
    for name in (".scoreboard_mode_override.json", ".scoreboard_favorites.json"):
        if os.path.exists(os.path.join(os.path.expanduser("~"), name)):
            try:
                mark_done()
            except OSError:
                pass
            return True
    return False


def mark_done():
    os.makedirs(STATE_DIR, exist_ok=True)
    with open(FLAG, "w") as f:
        f.write(str(time.time()))


def pi_model():
    try:
        return open("/proc/device-tree/model", "rb").read().decode(errors="ignore").strip("\x00 \n")
    except OSError:
        return ""


def _slowdown_for_model():
    """A starting point only - raise it in config_local.py if a panel flickers."""
    model = pi_model()
    if "Raspberry Pi 3" in model or "Raspberry Pi Zero 2" in model:
        return 2
    if "Raspberry Pi 4" in model:
        return 3
    return None


def current_settings():
    import config
    brightness = config.MATRIX_CONFIG.get("brightness", 60)
    nearest = min(BRIGHTNESS, key=lambda k: abs(BRIGHTNESS[k] - brightness))
    mc = config.MATRIX_CONFIG
    total = mc.get("chain_length", 1) * (mc.get("parallel", 1) if getattr(config, "PARALLEL_AS_STRIP", False) else 1)
    return {"panels": total, "brightness": nearest,
            "timezone": getattr(config, "TIMEZONE", "America/Chicago")}


def validate(panels, brightness, timezone):
    panels = int(panels)
    if not 1 <= panels <= 12:
        raise ValueError("Panels must be between 1 and 12.")
    if brightness not in BRIGHTNESS:
        raise ValueError("Pick a brightness.")
    ZoneInfo(timezone)    # raises if unknown
    return panels, BRIGHTNESS[brightness], timezone


def write_block(panels, brightness_value, timezone, path=None):
    path = path or LOCAL_CONFIG
    try:
        text = open(path).read()
    except OSError:
        text = ""
    text = re.sub(r"\n*" + re.escape(BEGIN) + r".*?" + re.escape(END) + r"\n?", "\n", text, flags=re.S).rstrip("\n")
    try:
        import config as _c
        par = _c.MATRIX_CONFIG.get("parallel", 1) if getattr(_c, "PARALLEL_AS_STRIP", False) else 1
    except Exception:  # noqa: BLE001
        par = 1
    if par > 1 and panels % par:
        raise ValueError(f"This board has {par} chains, so panels must be a multiple of {par}.")
    matrix = {"chain_length": panels // par, "brightness": brightness_value}
    slow = _slowdown_for_model()
    if slow is not None:
        matrix["gpio_slowdown"] = slow
    block = f"{BEGIN}\nMATRIX_CONFIG.update({matrix!r})\nTIMEZONE = {timezone!r}\n{END}\n"
    with open(path, "w") as f:
        f.write((text + "\n\n" if text else "") + block)


def apply(panels, brightness, timezone):
    """Validate, save, mark setup done. Returns the cleaned values."""
    panels, value, timezone = validate(panels, brightness, timezone)
    write_block(panels, value, timezone)
    try:        # keep the Pi's own clock/log timestamps in step (best effort; needs root)
        subprocess.run(["timedatectl", "set-timezone", timezone], capture_output=True, timeout=15)
    except Exception:  # noqa: BLE001
        pass
    mark_done()
    return panels, value, timezone


def restart_service_soon():
    """Restart the scoreboard a moment after the web response has been sent."""
    try:
        if subprocess.run(["systemd-run", "--on-active=3", "systemctl", "restart", "scoreboard"],
                          capture_output=True).returncode == 0:
            return
    except Exception:  # noqa: BLE001
        pass
    subprocess.Popen("sleep 3; systemctl restart scoreboard", shell=True, start_new_session=True)


# ------------------------------------------------------------------ for the LED panel
def _ip():
    try:
        out = subprocess.run(["hostname", "-I"], capture_output=True, text=True, timeout=3).stdout.split()
        for a in out:
            if "." in a and not a.startswith("10.42."):
                return a
    except Exception:  # noqa: BLE001
        pass
    return None


def welcome_text():
    host = socket.gethostname()
    ip = _ip()
    if not ip:
        return "Welcome! Connect to the Wi-Fi network named Scoreboard-Setup (password: scoreboard) to get started"
    return f"Welcome! On your phone open  http://{ip}:5000  (or http://{host}.local:5000)  to finish setup"


def address_text(wait_seconds=20):
    """'Control panel: http://IP:5000' once the board has an address (waits a bit after boot)."""
    import time
    ip = _ip()
    waited = 0
    while not ip and waited < wait_seconds:
        time.sleep(2)
        waited += 2
        ip = _ip()
    if not ip:
        return None
    return f"Control panel: http://{ip}:5000"
