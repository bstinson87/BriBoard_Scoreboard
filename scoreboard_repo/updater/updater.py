"""
Software updates for the scoreboard, straight from its public GitHub repo.

  * Releases are git tags:  v1.2.0 (stable)  /  v1.3.0-beta.1 (beta channel).
  * An update fetches the tag, installs any new Python packages, runs the
    import check, restarts the service and waits for the web page to answer
    with the new version. If anything fails it puts the previous version
    back automatically.
  * Each board's own settings live in config_local.py, which git ignores, so
    an update can never overwrite them.

The apply step runs as its own systemd unit (so restarting the scoreboard
service doesn't kill it). CLI:  python3 -m updater.updater check|apply <tag>|rollback
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from datetime import datetime

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE_DIR = os.environ.get("SCOREBOARD_STATE_DIR", os.path.expanduser("~"))
STATE_FILE = os.path.join(STATE_DIR, ".scoreboard_update.json")
STATUS_FILE = os.path.join(STATE_DIR, ".scoreboard_update_status.json")
HEALTH_URL = os.environ.get("SCOREBOARD_HEALTH_URL", "http://127.0.0.1:5000/health")
RESTART_CMD = os.environ.get("SCOREBOARD_RESTART_CMD", "systemctl restart scoreboard")
HEALTH_TIMEOUT = int(os.environ.get("SCOREBOARD_HEALTH_TIMEOUT", "75"))
CHECK_EVERY_SECONDS = 24 * 3600
AUTO_HOURS = (3, 4)          # local-time window for automatic installs

_TAG_RE = re.compile(r"^v(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.]+))?$")


def _read_version():
    try:
        return open(os.path.join(APP_DIR, "VERSION")).read().strip()
    except OSError:
        return "0.0.0"


RUNNING_VERSION = _read_version()     # fixed when the program starts


def installed_version():
    return _read_version()            # what is on disk right now


def _venv_python():
    p = os.path.join(APP_DIR, "venv", "bin", "python3")
    return p if os.path.exists(p) else sys.executable


def _git(*args, check=True, timeout=120):
    cmd = ["git", "-c", f"safe.directory={APP_DIR}", "-C", APP_DIR, *args]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if check and res.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {(res.stderr or res.stdout).strip()[:300]}")
    return res.stdout.strip()


def _tag_key(tag):
    m = _TAG_RE.match(tag)
    if not m:
        return None
    major, minor, patch, pre = m.groups()
    # a release sorts after its own betas: 1.2.0-beta.1 < 1.2.0
    pre_key = (1,) if pre is None else (0, *[(0, int(p), "") if p.isdigit() else (1, 0, p) for p in pre.split(".")])
    return (int(major), int(minor), int(patch), pre_key)


def _version_tag(version):
    return version if version.startswith("v") else "v" + version


# ------------------------------------------------------------------ state
def _load(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _save(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f)
    os.replace(tmp, path)


def get_state():
    st = _load(STATE_FILE, {})
    st.setdefault("auto", False)
    st.setdefault("channel", "stable")
    return st


def set_settings(auto=None, channel=None):
    st = get_state()
    if auto is not None:
        st["auto"] = bool(auto)
    if channel in ("stable", "beta"):
        st["channel"] = channel
    _save(STATE_FILE, st)
    return st


def get_status():
    return _load(STATUS_FILE, {"state": "idle"})


def _set_status(state, message="", **extra):
    data = {"state": state, "message": message, "time": time.time(), **extra}
    _save(STATUS_FILE, data)
    return data


# ------------------------------------------------------------------ check
def has_origin():
    try:
        return bool(_git("remote", "get-url", "origin", check=False))
    except Exception:  # noqa: BLE001
        return False


def latest_tag(channel="stable"):
    out = _git("ls-remote", "--tags", "--refs", "origin")
    tags = []
    for line in out.splitlines():
        ref = line.split("\t")[-1]
        tag = ref.replace("refs/tags/", "")
        key = _tag_key(tag)
        if key is None:
            continue
        if channel == "stable" and "-" in tag:
            continue
        tags.append((key, tag))
    return max(tags)[1] if tags else None


def _changelog_between(tag, current):
    """Sections of CHANGELOG.md (at `tag`) newer than `current`."""
    try:
        text = _git("show", f"{tag}:CHANGELOG.md", check=False)
    except Exception:  # noqa: BLE001
        return ""
    if not text:
        return ""
    cur_key = _tag_key(_version_tag(current))
    keep, include = [], False
    for line in text.splitlines():
        m = re.match(r"^##\s+\[?v?(\d+\.\d+\.\d+(?:-[0-9A-Za-z.]+)?)\]?", line)
        if m:
            k = _tag_key("v" + m.group(1))
            include = k is not None and (cur_key is None or k > cur_key)
        if include:
            keep.append(line)
    return "\n".join(keep).strip()


def check(force=True):
    """Ask GitHub for the newest release; remember the answer."""
    st = get_state()
    result = {"checked_at": time.time(), "error": None}
    try:
        if not has_origin():
            raise RuntimeError("This install isn't linked to the update repository yet.")
        tag = latest_tag(st["channel"])
        current = installed_version()
        cur_key = _tag_key(_version_tag(current))
        new_key = _tag_key(tag) if tag else None
        available = bool(tag and new_key and (cur_key is None or new_key > cur_key))
        notes = ""
        if available:
            _git("fetch", "--tags", "--force", "origin", timeout=180)
            notes = _changelog_between(tag, current)
        result.update(latest=tag, available=available, notes=notes)
    except Exception as exc:  # noqa: BLE001
        result["error"] = str(exc)
    st.update(result)
    _save(STATE_FILE, st)
    return st


# ------------------------------------------------------------------ apply
def _healthy(expected_version):
    try:
        with urllib.request.urlopen(HEALTH_URL, timeout=3) as r:
            data = json.load(r)
        return bool(data.get("ok")) and data.get("version") == expected_version
    except Exception:  # noqa: BLE001
        return False


def _restart_and_wait(expected_version):
    subprocess.run(RESTART_CMD, shell=True, check=False, timeout=60)
    deadline = time.time() + HEALTH_TIMEOUT
    time.sleep(3)
    while time.time() < deadline:
        if _healthy(expected_version):
            return True
        time.sleep(2)
    return False


def _requirements_changed(a, b):
    out = _git("diff", "--name-only", a, b, "--", "requirements.txt", check=False)
    return "requirements.txt" in out


def _pip_install():
    res = subprocess.run([_venv_python(), "-m", "pip", "install", "-q", "-r",
                          os.path.join(APP_DIR, "requirements.txt")],
                         capture_output=True, text=True, timeout=900)
    if res.returncode != 0:
        raise RuntimeError("installing packages failed: " + (res.stderr or res.stdout)[-300:])


def _import_check():
    res = subprocess.run([_venv_python(), "check_install.py"], cwd=APP_DIR,
                         capture_output=True, text=True, timeout=180)
    if res.returncode != 0:
        problems = [l.strip() for l in res.stdout.splitlines() if "PROBLEM" in l]
        raise RuntimeError("self-check failed: " + "; ".join(problems)[:300])


def _rollback(prev_commit, prev_version, reason, reqs_changed):
    _set_status("rolling_back", f"Going back to {prev_version}: {reason}")
    try:
        _git("checkout", "-f", "--detach", prev_commit)
        if reqs_changed:
            try:
                _pip_install()
            except Exception:  # noqa: BLE001
                pass
        ok = _restart_and_wait(prev_version)
    except Exception as exc:  # noqa: BLE001
        _set_status("failed", f"Update failed ({reason}) and going back also failed: {exc}. "
                              "Run: sudo systemctl status scoreboard")
        return False
    _set_status("rolled_back" if ok else "failed",
                f"The update to the new version didn't work ({reason}). "
                + (f"Went back to {prev_version}." if ok else
                   f"Restored {prev_version}'s files but the board isn't answering - check the service."),
                version=prev_version)
    st = get_state()
    st["available"] = False if ok else st.get("available")
    st["last_failed_tag"] = st.get("latest")
    _save(STATE_FILE, st)
    return ok


def apply(tag=None):
    """Install `tag` (default: the newest in the chosen channel)."""
    st = get_state()
    try:
        _set_status("working", "Looking for the update...")
        if not has_origin():
            raise RuntimeError("This install isn't linked to the update repository yet.")
        tag = tag or latest_tag(st["channel"])
        if not tag or _tag_key(tag) is None:
            raise RuntimeError("No release found.")
        prev_commit = _git("rev-parse", "HEAD") if _git("rev-parse", "--verify", "HEAD", check=False) else None
        prev_version = installed_version()
        _set_status("working", f"Downloading {tag}...")
        _git("fetch", "--tags", "--force", "origin", timeout=240)
        _git("rev-parse", "--verify", f"refs/tags/{tag}")

        if prev_commit is None:
            raise RuntimeError("This folder has no saved version to go back to; run the migration first.")

        # keep any hand edits to program files, rather than silently losing them
        dirty = _git("status", "--porcelain", "--untracked-files=no", check=False)
        if dirty:
            patch = os.path.join(STATE_DIR, f"scoreboard_local_changes_{datetime.now():%Y%m%d_%H%M%S}.patch")
            with open(patch, "w") as f:
                f.write(_git("diff", "HEAD", check=False) + "\n")

        _set_status("working", f"Installing {tag}...")
        _git("checkout", "-f", "--detach", f"refs/tags/{tag}")
        new_version = installed_version()
        reqs = _requirements_changed(prev_commit, "HEAD")
        try:
            if reqs:
                _set_status("working", "Installing new Python packages (can take a few minutes)...")
                _pip_install()
            _set_status("working", "Checking the new version...")
            _import_check()
            _set_status("working", "Restarting the scoreboard...")
            if not _restart_and_wait(new_version):
                raise RuntimeError("the control page didn't come back")
        except Exception as exc:  # noqa: BLE001
            _rollback(prev_commit, prev_version, str(exc), reqs)
            return False

        _set_status("done", f"Updated to {new_version}.", version=new_version, previous=prev_version)
        st = get_state()
        st.update(available=False, latest=tag, installed_at=time.time())
        st.pop("last_failed_tag", None)
        _save(STATE_FILE, st)
        return True
    except Exception as exc:  # noqa: BLE001
        _set_status("failed", str(exc))
        return False


def start_apply(tag=None):
    """Run apply() detached, so it outlives the restart of the scoreboard service."""
    status = get_status()
    if status.get("state") in ("working", "rolling_back") and time.time() - status.get("time", 0) < 1200:
        return False
    _set_status("working", "Starting...")
    args = [_venv_python(), "-m", "updater.updater", "apply"] + ([tag] if tag else [])
    if shutil.which("systemd-run") and os.geteuid() == 0:
        subprocess.run(["systemctl", "reset-failed", "scoreboard-update.service"], capture_output=True)
        cmd = ["systemd-run", "--unit=scoreboard-update", "--collect",
               f"--working-directory={APP_DIR}", *args]
        if subprocess.run(cmd, capture_output=True).returncode == 0:
            return True
    subprocess.Popen(args, cwd=APP_DIR, start_new_session=True,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return True


# ------------------------------------------------------------------ background
def background_loop(stop=None):
    """Checks once a day; installs by itself only if the user turned auto-update on."""
    time.sleep(120)   # let the board finish starting first
    while not (stop and stop.is_set()):
        try:
            st = get_state()
            if time.time() - st.get("checked_at", 0) > CHECK_EVERY_SECONDS:
                st = check()
            hour = datetime.now().hour
            if (st.get("auto") and st.get("available") and not st.get("error")
                    and AUTO_HOURS[0] <= hour < AUTO_HOURS[1]
                    and st.get("latest") != st.get("last_failed_tag")):
                start_apply(st.get("latest"))
        except Exception as exc:  # noqa: BLE001 - must never take the board down
            print(f"[updater] {exc}")
        time.sleep(900)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "check"
    if cmd == "check":
        print(json.dumps(check(), indent=2))
    elif cmd == "apply":
        sys.exit(0 if apply(sys.argv[2] if len(sys.argv) > 2 else None) else 1)
    elif cmd == "status":
        print(json.dumps(get_status(), indent=2))
    else:
        print(__doc__)
