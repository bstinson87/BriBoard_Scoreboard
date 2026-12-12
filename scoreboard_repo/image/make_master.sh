#!/bin/bash
# Turns a Pi that has already run install.sh into the MASTER for card images.
# Run on the master Pi, from the Scoreboard folder:   sudo bash image/make_master.sh
set -e
[ "$(id -u)" = 0 ] || { echo "Run with sudo"; exit 1; }
HERE="$(cd "$(dirname "$0")/.." && pwd)"
USER_NAME="${SUDO_USER:-$(stat -c %U "$HERE")}"
COUNTRY="${WIFI_COUNTRY:-US}"
cd "$HERE"

echo "== 1/6 Checking the install"
[ -x venv/bin/python3 ] && venv/bin/python3 check_install.py >/dev/null || { echo "check_install.py reports a problem - run bash install.sh first and fix it."; exit 1; }

echo "== 2/6 SSH: your key only, no passwords"
AUTH="/home/$USER_NAME/.ssh/authorized_keys"
[ -s "$AUTH" ] || { echo "No SSH key in $AUTH. Make the master card with Raspberry Pi Imager's 'public key authentication' option, or this would lock you out."; exit 1; }
cat > /etc/ssh/sshd_config.d/10-scoreboard.conf <<CONF
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin no
CONF
echo "$USER_NAME ALL=(ALL) NOPASSWD: ALL" > /etc/sudoers.d/010-scoreboard-nopasswd
chmod 440 /etc/sudoers.d/010-scoreboard-nopasswd
systemctl enable ssh >/dev/null 2>&1 || true

echo "== 3/6 Wi-Fi country ($COUNTRY) - the radio stays off until one is set"
raspi-config nonint do_wifi_country "$COUNTRY" || true
rfkill unblock wifi || true

echo "== 4/6 Wi-Fi setup hotspot (the board creates 'Scoreboard-Setup' when it has no network)"
bash wifi_setup/install_wifi_setup.sh

echo "== 5/6 First-boot service (unique name + SSH keys per card)"
install -m 755 image/scoreboard-firstboot.sh /usr/local/sbin/scoreboard-firstboot.sh
install -m 644 image/scoreboard-firstboot.service /etc/systemd/system/scoreboard-firstboot.service
systemctl daemon-reload
systemctl enable scoreboard-firstboot.service scoreboard.service

echo "== 6/6 Updates"
git -C "$HERE" remote get-url origin >/dev/null 2>&1 || echo "WARNING: no git remote 'origin' - boards made from this image won't be able to update."

echo
echo "Master is ready. Test it end to end now (reboot, run the setup page, check the panel)."
echo "When you're happy:   sudo bash image/scrub_for_imaging.sh"
