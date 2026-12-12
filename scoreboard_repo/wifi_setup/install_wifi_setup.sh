#!/bin/bash
# Installs Wi-Fi setup mode. Run from inside the Scoreboard/wifi_setup folder:
#   sudo bash install_wifi_setup.sh
set -e
[ "$(id -u)" = 0 ] || { echo "Run with sudo"; exit 1; }
cd "$(dirname "$0")"
HERE="$(pwd)"
PARENT="$(dirname "$HERE")"

if ! command -v nmcli >/dev/null 2>&1 || ! systemctl is-active --quiet NetworkManager; then
    echo "NetworkManager isn't running on this Pi, so this feature can't be installed."
    echo "(It's the default on Raspberry Pi OS Bookworm and Trixie.)"
    exit 1
fi

# Python: the scoreboard's own environment if it exists (it has Pillow, which the
# LED-panel message uses), otherwise the system Python.
PY="$PARENT/venv/bin/python3"
[ -x "$PY" ] || PY=/usr/bin/python3

# Make every web address on the setup hotspot resolve to the Pi, so phones open
# the setup page by themselves. Only affects NetworkManager's hotspot mode.
mkdir -p /etc/NetworkManager/dnsmasq-shared.d
echo "address=/#/10.42.0.1" > /etc/NetworkManager/dnsmasq-shared.d/scoreboard-captive.conf

cat > /etc/systemd/system/wifi-setup.service <<UNIT
[Unit]
Description=Scoreboard Wi-Fi setup mode
After=NetworkManager.service
Wants=NetworkManager.service

[Service]
Type=simple
User=root
WorkingDirectory=$HERE
ExecStart=$PY $HERE/wifi_setup.py
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
UNIT

systemctl daemon-reload
systemctl enable --now wifi-setup.service
echo
echo "Installed. If the board has no network for about 2 minutes it starts its own"
echo "Wi-Fi called 'Scoreboard-Setup' (password: scoreboard) and shows instructions on the panel."
echo "Logs:  journalctl -u wifi-setup -f"
