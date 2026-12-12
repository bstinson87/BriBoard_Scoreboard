#!/bin/bash
# Removes everything personal and per-board from the master, then powers it off
# so the card can be copied. It runs detached, because it removes Wi-Fi (which ends
# your SSH session). Wait until the green activity light stops, then pull the card.
#   sudo bash image/scrub_for_imaging.sh        (SKIP_ZERO=1 to skip the free-space wipe)
[ "$(id -u)" = 0 ] || { echo "Run with sudo"; exit 1; }
if [ "$1" != "--run" ]; then
    echo "This wipes Wi-Fi networks, tokens and settings from THIS card and powers it off."
    read -r -p "Type SCRUB to continue: " ok; [ "$ok" = "SCRUB" ] || exit 1
    HERE="$(cd "$(dirname "$0")" && pwd)"
    systemd-run --unit=scoreboard-scrub --collect bash "$HERE/scrub_for_imaging.sh" --run
    echo "Running in the background. This session will drop. When the board's activity light"
    echo "stops (a few minutes), it is safe to remove the card. Log: /var/log/scoreboard-scrub.log"
    exit 0
fi
exec >> /var/log/scoreboard-scrub.log 2>&1
set -x
HERE="$(cd "$(dirname "$0")/.." && pwd)"
USER_NAME="$(stat -c %U "$HERE")"; USER_HOME="/home/$USER_NAME"

systemctl stop scoreboard wifi-setup 2>/dev/null
systemctl disable scoreboard-scrub 2>/dev/null

# personal data - both the user's home and root's (the service runs as root)
for H in "$USER_HOME" /root; do
    rm -f "$H"/.scoreboard_* "$H"/.yahoo* "$H"/scoreboard_*.patch "$H"/scoreboard_backup_* "$H"/rgb_build.log
    rm -rf "$H"/.yahoo_scoreboard_tokens "$H"/rpi-rgb-led-matrix "$H"/.cache "$H"/.bash_history "$H"/.python_history "$H"/.viminfo
done
# per-board settings back to a clean slate
cp "$HERE/config_local.py.example" "$HERE/config_local.py"
chown "$USER_NAME": "$HERE/config_local.py"
rm -rf /var/lib/scoreboard/*

# a clean git state so the first update starts from a known tag
git -c safe.directory="$HERE" -C "$HERE" gc --prune=now -q 2>/dev/null

# network identity
for c in $(nmcli -t -f NAME,TYPE connection show | awk -F: '$2=="802-11-wireless"{print $1}'); do nmcli connection delete "$c"; done
rm -f /etc/NetworkManager/system-connections/* /var/lib/NetworkManager/*.lease /var/lib/dhcp/* 2>/dev/null
# SSH host keys and machine id are regenerated on each card's first boot
rm -f /etc/ssh/ssh_host_*
: > /etc/machine-id; rm -f /var/lib/dbus/machine-id

# build leftovers
swapoff /swapfile 2>/dev/null; rm -f /swapfile; sed -i '\|^/swapfile|d' /etc/fstab
apt-get clean; rm -rf /var/lib/apt/lists/*
journalctl --rotate; journalctl --vacuum-time=1s
find /var/log -type f \( -name '*.gz' -o -name '*.1' \) -delete
find /var/log -type f -exec truncate -s 0 {} \; 2>/dev/null

if [ -z "$SKIP_ZERO" ]; then
    # zero the free space so the image compresses to a fraction of the card size
    dd if=/dev/zero of=/zerofill bs=1M 2>/dev/null; sync; rm -f /zerofill
fi
sync
systemctl poweroff
