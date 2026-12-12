"""
Wi-Fi management for the control panel (NetworkManager / nmcli).

Lets you see which network the board is on, add a new one, make one the
preferred network, or forget one - from the same web page you already use to
switch modes. Passwords are only ever sent TO nmcli; they are never shown
back or stored by this program (NetworkManager keeps them).

The scoreboard service runs as root, so nmcli works without sudo here.
"""

import subprocess
import threading
import time

SETUP_CON = "ScoreboardSetup"      # the hotspot made by wifi_setup/ - hidden from the list
_state = {"message": "", "ok": None, "busy": False}
_lock = threading.Lock()


def _run(args, timeout=30):
    try:
        p = subprocess.run(["nmcli", *args], capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except FileNotFoundError:
        return 127, "nmcli is not installed (this feature needs NetworkManager)."
    except Exception as exc:  # noqa: BLE001
        return 1, str(exc)


def _split(line):
    """Split an `nmcli -t` line on ':' (a literal colon is written '\\:')."""
    out, cur, i = [], "", 0
    while i < len(line):
        c = line[i]
        if c == "\\" and i + 1 < len(line):
            cur += line[i + 1]
            i += 2
            continue
        if c == ":":
            out.append(cur)
            cur = ""
        else:
            cur += c
        i += 1
    out.append(cur)
    return out


def available():
    rc, _ = _run(["-v"], timeout=5)
    return rc == 0


def iface():
    rc, out = _run(["-t", "-f", "DEVICE,TYPE", "device"], timeout=10)
    for line in out.splitlines():
        f = _split(line)
        if len(f) >= 2 and f[1] == "wifi":
            return f[0]
    return "wlan0"


def current():
    """{'ssid','signal','ip'} for the Wi-Fi the board is on right now, or None."""
    rc, out = _run(["-t", "-f", "ACTIVE,SSID,SIGNAL", "device", "wifi", "list", "--rescan", "no"], timeout=10)
    ssid = signal = None
    for line in out.splitlines():
        f = _split(line)
        if len(f) >= 3 and f[0] == "yes":
            ssid, signal = f[1], f[2]
            break
    rc, out = _run(["-t", "-g", "IP4.ADDRESS", "device", "show", iface()], timeout=10)
    ip = (out.splitlines()[0].split("/")[0] if rc == 0 and out.strip() else None)
    return {"ssid": ssid, "signal": signal, "ip": ip} if (ssid or ip) else None


def saved():
    """Saved Wi-Fi networks: [{'name','active','priority'}], busiest/preferred first."""
    rc, out = _run(["-t", "-f", "NAME,TYPE,ACTIVE,AUTOCONNECT-PRIORITY", "connection", "show"], timeout=10)
    rows = []
    for line in out.splitlines():
        f = _split(line)
        if len(f) < 4 or f[1] not in ("802-11-wireless", "wifi") or f[0] == SETUP_CON:
            continue
        try:
            pri = int(f[3])
        except ValueError:
            pri = 0
        rows.append({"name": f[0], "active": f[2] == "yes", "priority": pri})
    rows.sort(key=lambda r: (-r["priority"], r["name"].lower()))
    return rows


def scan(rescan=False):
    """Networks in range, strongest first: [{'ssid','signal','secure'}]."""
    rc, out = _run(["-t", "-f", "SSID,SIGNAL,SECURITY", "device", "wifi", "list",
                    "--rescan", "yes" if rescan else "no"], timeout=40)
    best = {}
    for line in out.splitlines():
        f = _split(line)
        if len(f) < 3 or not f[0].strip():
            continue
        sig = int(f[1]) if f[1].isdigit() else 0
        if f[0] not in best or sig > best[f[0]][0]:
            best[f[0]] = (sig, f[2])
    nets = [{"ssid": s, "signal": v[0], "secure": bool(v[1].strip())} for s, v in best.items() if s != "Scoreboard-Setup"]
    nets.sort(key=lambda n: -n["signal"])
    return nets


def last_result():
    with _lock:
        return dict(_state)


def _set(message, ok, busy=False):
    with _lock:
        _state.update(message=message, ok=ok, busy=busy)


def check_inputs(ssid, password):
    """Returns an error string, or None if the inputs are fine."""
    if not ssid or len(ssid.encode("utf-8")) > 32:
        return "Choose or type a network name (up to 32 characters)."
    if password and not (8 <= len(password) <= 63):
        return "Wi-Fi passwords are 8 to 63 characters."
    return None


def add_network(ssid, password, hidden=False):
    """Start joining a new network in the background. Returns False if one is
    already in progress. Switching networks drops the page you're looking at,
    so the result is kept and shown the next time the page loads; if the new
    network can't be joined it is removed and the previous one is restored."""
    with _lock:
        if _state["busy"]:
            return False
        _state.update(message=f"Connecting to {ssid}...", ok=None, busy=True)
    threading.Thread(target=_join, args=(ssid, password, hidden), daemon=True).start()
    return True


def _join(ssid, password, hidden):
    previous = next((r["name"] for r in saved() if r["active"]), None)
    _run(["connection", "delete", ssid])
    args = ["connection", "add", "type", "wifi", "ifname", iface(), "con-name", ssid, "ssid", ssid,
            "connection.autoconnect", "yes", "connection.autoconnect-priority", "5"]
    if hidden:
        args += ["wifi.hidden", "yes"]
    if password:
        args += ["wifi-sec.key-mgmt", "wpa-psk", "wifi-sec.psk", password]
    rc, out = _run(args)
    if rc != 0:
        _set(f"Couldn't save {ssid}: {out.strip()}", False)
        return
    rc, out = _run(["connection", "up", ssid], timeout=60)
    online = False
    if rc == 0:
        for _ in range(20):
            r, o = _run(["-t", "-g", "CONNECTIVITY", "general"], timeout=10)
            if r == 0 and o.strip() in ("full", "limited", "portal"):
                online = True
                break
            time.sleep(1)
    if online:
        _set(f"Connected to {ssid}.", True)
        return
    _run(["connection", "delete", ssid])
    if previous and previous != ssid:
        _run(["connection", "up", previous], timeout=60)
    _set(f"Couldn't join {ssid} - check the password. "
         + (f"Back on {previous}." if previous and previous != ssid else ""), False)


def forget(name):
    """Remove a saved network. The network currently in use can't be removed."""
    row = next((r for r in saved() if r["name"] == name), None)
    if row is None:
        return False, "That network isn't saved."
    if row["active"]:
        return False, "That's the network the board is using right now. Connect to another one first."
    rc, out = _run(["connection", "delete", name])
    return (rc == 0), ("Forgot " + name + "." if rc == 0 else out.strip())


def prefer(name):
    """Make a saved network the one the board tries first."""
    rows = saved()
    if not any(r["name"] == name for r in rows):
        return False, "That network isn't saved."
    top = max([r["priority"] for r in rows] + [0]) + 5
    rc, out = _run(["connection", "modify", name, "connection.autoconnect-priority", str(top)])
    return (rc == 0), (name + " will be tried first." if rc == 0 else out.strip())
