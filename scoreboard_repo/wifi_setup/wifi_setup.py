#!/usr/bin/env python3
"""
Wi-Fi setup mode for the scoreboard Pi (Raspberry Pi OS Bookworm/Trixie,
NetworkManager).

If the board has no network connection for a couple of minutes it:
  1. starts its own Wi-Fi hotspot  "Scoreboard-Setup"  (password: scoreboard)
  2. shows instructions on the LED panel
  3. serves a small setup page at  http://10.42.0.1  - pick the home Wi-Fi,
     type its password, done. The network is saved, so the board joins it by
     itself from then on (and still remembers every network it knew before).

It also re-tries the networks it already knows every few minutes while in
setup mode, so a router that was simply slow to come back after a power cut
doesn't leave the board stuck in setup.

Run by systemd (wifi-setup.service). Standard library only.
Test it on purpose with:   sudo python3 wifi_setup.py --force
(Careful: that drops the board's normal Wi-Fi, which ends an SSH session over
Wi-Fi. Use a keyboard/monitor or an Ethernet cable.)
"""

import html
import json
import os
import subprocess
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

AP_SSID = os.environ.get("WIFI_SETUP_AP_SSID", "Scoreboard-Setup")
AP_PASS = os.environ.get("WIFI_SETUP_AP_PASS", "scoreboard")   # WPA2 needs 8+ characters
AP_IP = "10.42.0.1"                                            # NetworkManager's hotspot address
AP_CON = "ScoreboardSetup"
PORT = int(os.environ.get("WIFI_SETUP_PORT", "80"))

BOOT_GRACE = int(os.environ.get("WIFI_SETUP_BOOT_GRACE", "60"))              # let the normal connection come up first
OFFLINE_BEFORE_SETUP = int(os.environ.get("WIFI_SETUP_OFFLINE", "120"))      # seconds with no network before setup mode
RETRY_EVERY = int(os.environ.get("WIFI_SETUP_RETRY", "300"))                 # while in setup: try known networks again

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))        # the Scoreboard folder
IFACE_OVERRIDE = os.environ.get("WIFI_SETUP_IFACE")

state = {"status": "idle", "message": "", "networks": [], "lock": threading.Lock()}
saved_mode = {"mode": None}


def log(msg):
    print(f"[wifi-setup] {msg}", flush=True)


def run(args, timeout=30):
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except Exception as exc:  # noqa: BLE001
        return 1, str(exc)


def nm(*args, timeout=30):
    return run(["nmcli", *args], timeout=timeout)


def has_route():
    """True when the Pi has a default route, i.e. real network access.
    (The setup hotspot never has one.)"""
    rc, out = run(["ip", "route", "show", "default"], timeout=5)
    return rc == 0 and bool(out.strip())


def wifi_iface():
    if IFACE_OVERRIDE:
        return IFACE_OVERRIDE
    rc, out = nm("-t", "-f", "DEVICE,TYPE", "device")
    for line in out.splitlines():
        parts = line.split(":")
        if len(parts) >= 2 and parts[1] == "wifi":
            return parts[0]
    return "wlan0"


IFACE = wifi_iface()


def _split_terse(line):
    """nmcli -t output: fields separated by ':' with '\\:' for a literal colon."""
    fields, cur, i = [], "", 0
    while i < len(line):
        ch = line[i]
        if ch == "\\" and i + 1 < len(line):
            cur += line[i + 1]
            i += 2
            continue
        if ch == ":":
            fields.append(cur)
            cur = ""
        else:
            cur += ch
        i += 1
    fields.append(cur)
    return fields


def scan_networks():
    rc, out = nm("-t", "-f", "SSID,SIGNAL,SECURITY", "device", "wifi", "list",
                 "ifname", IFACE, "--rescan", "yes", timeout=40)
    best = {}
    for line in out.splitlines():
        f = _split_terse(line)
        if len(f) < 3 or not f[0].strip():
            continue
        ssid, signal, sec = f[0], int(f[1] or 0) if f[1].isdigit() else 0, f[2]
        if ssid not in best or signal > best[ssid][0]:
            best[ssid] = (signal, sec)
    nets = [{"ssid": s, "signal": v[0], "secure": bool(v[1].strip())} for s, v in best.items() if s != AP_SSID]
    nets.sort(key=lambda n: -n["signal"])
    return nets


# ---------------------------------------------------------------- hotspot
def start_ap():
    nm("connection", "delete", AP_CON)
    rc, out = nm("device", "wifi", "hotspot", "ifname", IFACE, "con-name", AP_CON,
                 "ssid", AP_SSID, "password", AP_PASS, timeout=40)
    if rc != 0:
        log(f"could not start hotspot: {out.strip()}")
        return False
    nm("connection", "modify", AP_CON, "connection.autoconnect", "no")   # never hijack a normal boot
    log(f"hotspot '{AP_SSID}' is up")
    return True


def stop_ap():
    nm("connection", "down", AP_CON)


def stations_connected():
    rc, out = run(["iw", "dev", IFACE, "station", "dump"], timeout=5)
    return rc == 0 and "Station" in out


# ---------------------------------------------------------------- LED panel message
def _panel(show):
    """Show / clear the setup instructions on the LED panel using the
    scoreboard's own custom-message mode. Best effort: never blocks setup."""
    try:
        sys.path.insert(0, APP_DIR)
        from control import custom, state as mode_state
        if show:
            if saved_mode["mode"] is None:
                current = mode_state.read_mode()
                saved_mode["mode"] = current if current != "custom" else "auto"
            custom.set_text(f"WiFi setup: join {AP_SSID} (password {AP_PASS}) then open {AP_IP}",
                            "#ffd700", "medium", None, saved_mode["mode"])
            mode_state.write_mode("custom")
        else:
            if saved_mode["mode"] is not None:
                mode_state.write_mode(saved_mode["mode"])
                saved_mode["mode"] = None
    except Exception as exc:  # noqa: BLE001
        log(f"could not update the LED panel: {exc}")


# ---------------------------------------------------------------- connecting
def try_join(ssid, password):
    """Save the network and connect. Returns True on success. On failure the
    half-made profile is removed."""
    stop_ap()
    time.sleep(2)
    nm("connection", "delete", ssid)       # replace an older profile with the same name
    args = ["connection", "add", "type", "wifi", "ifname", IFACE, "con-name", ssid, "ssid", ssid,
            "connection.autoconnect", "yes", "connection.autoconnect-priority", "5"]
    if password:
        args += ["wifi-sec.key-mgmt", "wpa-psk", "wifi-sec.psk", password]
    rc, out = nm(*args)
    if rc != 0:
        log(f"could not save network: {out.strip()}")
        return False
    rc, out = nm("connection", "up", ssid, "ifname", IFACE, timeout=60)
    if rc == 0:
        for _ in range(20):
            if has_route():
                return True
            time.sleep(1)
    log(f"could not join '{ssid}': {out.strip()}")
    nm("connection", "delete", ssid)
    return False


def join_in_background(ssid, password):
    with state["lock"]:
        state.update(status="connecting", message=f"Connecting to {ssid}...")
    if try_join(ssid, password):
        with state["lock"]:
            state.update(status="connected", message=f"Connected to {ssid}.")
        log(f"joined '{ssid}'")
    else:
        start_ap()
        with state["lock"]:
            state.update(status="failed",
                         message=f"Couldn't join “{ssid}”. Check the password and try again.")


# ---------------------------------------------------------------- web page
PAGE = """<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Scoreboard Wi-Fi setup</title>
<style>
body{{font-family:-apple-system,Segoe UI,Roboto,sans-serif;background:#10141c;color:#eef;margin:0;padding:20px;max-width:440px;margin:auto}}
h1{{font-size:22px;margin:8px 0 4px}} p{{color:#aab;line-height:1.4}}
label{{display:block;margin:16px 0 6px;font-weight:600}}
select,input[type=text],input[type=password]{{width:100%;box-sizing:border-box;padding:12px;font-size:17px;border-radius:8px;border:1px solid #445;background:#1b2230;color:#fff}}
button{{width:100%;margin-top:22px;padding:14px;font-size:18px;font-weight:700;border:0;border-radius:10px;background:#ffd700;color:#111}}
.msg{{padding:12px;border-radius:8px;margin:14px 0}} .err{{background:#4a1d1d;color:#ffb4b4}} .ok{{background:#173a22;color:#a8f0bd}} .info{{background:#1b2a44;color:#bcd}}
.small{{font-size:14px;color:#889}}
</style></head><body>
<h1>Scoreboard Wi-Fi setup</h1>
<p>Choose the Wi-Fi network this scoreboard should use.</p>
{notice}
<form method="post" action="/connect">
<label>Network</label>
<select name="ssid" id="ssid" onchange="document.getElementById('other').style.display=this.value==='__other__'?'block':'none'">
{options}<option value="__other__">Other (type the name)...</option></select>
<input type="text" name="other" id="other" placeholder="Network name" style="display:{other_display};margin-top:10px" autocapitalize="none" autocorrect="off">
<label>Password</label>
<input type="password" name="password" id="pw" autocomplete="off" autocapitalize="none" autocorrect="off">
<label class="small"><input type="checkbox" onclick="document.getElementById('pw').type=this.checked?'text':'password'"> Show password</label>
<button type="submit">Connect</button>
</form>
<p class="small">After you press Connect, your phone will disconnect from {ap} while the scoreboard joins your network. If it can't, join {ap} again and you'll see what went wrong.</p>
</body></html>"""

WAIT_PAGE = """<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Connecting</title>
<style>body{{font-family:-apple-system,Segoe UI,Roboto,sans-serif;background:#10141c;color:#eef;padding:24px;max-width:440px;margin:auto;line-height:1.45}}</style>
</head><body><h1>Connecting to {ssid}...</h1>
<p>The scoreboard is joining your network. Your phone will disconnect from <b>{ap}</b> in a moment - that's expected.</p>
<p>Give it about a minute. If the LED panel goes back to normal scores, it worked and you can close this page.</p>
<p>If it can't connect, <b>{ap}</b> will come back. Join it again (password <b>{pw}</b>) and this page will tell you what went wrong.</p>
</body></html>"""


def render_page():
    with state["lock"]:
        nets = list(state["networks"])
        status, msg = state["status"], state["message"]
    opts = "".join(
        f'<option value="{html.escape(n["ssid"], quote=True)}">{html.escape(n["ssid"])}'
        f'{" (open)" if not n["secure"] else ""}</option>' for n in nets)
    notice = ""
    if status == "failed":
        notice = f'<div class="msg err">{html.escape(msg)}</div>'
    elif status == "connecting":
        notice = f'<div class="msg info">{html.escape(msg)}</div>'
    return PAGE.format(options=opts, notice=notice, ap=html.escape(AP_SSID),
                       other_display="none" if nets else "block")


class Handler(BaseHTTPRequestHandler):
    server_version = "ScoreboardSetup"

    def log_message(self, *_a):
        pass

    def _send(self, code, body, ctype="text/html; charset=utf-8", extra=None):
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            self._send(200, render_page())
        elif path == "/status":
            with state["lock"]:
                self._send(200, json.dumps({"status": state["status"], "message": state["message"]}),
                           "application/json")
        else:
            # Phones probe addresses like /generate_204 or /hotspot-detect.html to
            # find out whether they're behind a captive portal; redirecting
            # everything else to the page makes the setup screen pop up by itself.
            self._send(302, "", extra={"Location": f"http://{AP_IP}/"})

    def do_POST(self):
        if self.path != "/connect":
            self._send(404, "Not found", "text/plain")
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length <= 0 or length > 4096:
            self._send(400, "Bad request", "text/plain")
            return
        form = urllib.parse.parse_qs(self.rfile.read(length).decode("utf-8", "replace"))
        ssid = (form.get("ssid", [""])[0] or "").strip()
        if ssid == "__other__":
            ssid = (form.get("other", [""])[0] or "").strip()
        password = form.get("password", [""])[0]
        error = None
        if not ssid or len(ssid.encode("utf-8")) > 32:
            error = "Choose or type a network name (up to 32 characters)."
        elif password and not (8 <= len(password) <= 63):
            error = "Wi-Fi passwords are 8 to 63 characters."
        with state["lock"]:
            busy = state["status"] == "connecting"
        if busy:
            error = "Already connecting - give it a minute."
        if error:
            with state["lock"]:
                if state["status"] != "connecting":
                    state.update(status="failed", message=error)
            self._send(303, "", extra={"Location": "/"})
            return
        self._send(200, WAIT_PAGE.format(ssid=html.escape(ssid), ap=html.escape(AP_SSID),
                                         pw=html.escape(AP_PASS)))
        threading.Thread(target=join_in_background, args=(ssid, password), daemon=True).start()


# ---------------------------------------------------------------- setup mode / main loop
def run_setup():
    log("no network - entering setup mode")
    with state["lock"]:
        state.update(status="idle", message="", networks=[])
    nets = scan_networks()            # must happen BEFORE the hotspot starts (it blocks scanning)
    with state["lock"]:
        state["networks"] = nets
    if not start_ap():
        return
    _panel(True)
    try:
        server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    except OSError as exc:
        log(f"could not open port {PORT}: {exc}")
        stop_ap()
        _panel(False)
        return
    threading.Thread(target=server.serve_forever, daemon=True).start()

    last_retry = time.time()
    while True:
        time.sleep(3)
        with state["lock"]:
            status = state["status"]
        if status == "connected":
            break
        if status != "connecting" and time.time() - last_retry >= RETRY_EVERY:
            last_retry = time.time()
            if stations_connected():
                continue              # someone is using the setup page right now
            log("trying the saved networks again")
            stop_ap()
            nm("device", "connect", IFACE, timeout=45)
            for _ in range(20):
                if has_route():
                    break
                time.sleep(1)
            if has_route():
                log("a saved network is back")
                break
            start_ap()
    time.sleep(3)                      # let the "connecting" page finish loading
    server.shutdown()
    stop_ap()
    _panel(False)
    log("setup mode finished")


def main():
    force = "--force" in sys.argv
    if not force:
        time.sleep(BOOT_GRACE)
    offline_since = None
    while True:
        if has_route() and not force:
            offline_since = None
        else:
            offline_since = offline_since or time.time()
            if force or time.time() - offline_since >= OFFLINE_BEFORE_SETUP:
                run_setup()
                offline_since = None
                if force:
                    return
        time.sleep(10)


if __name__ == "__main__":
    main()
