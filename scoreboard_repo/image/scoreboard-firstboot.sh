#!/bin/bash
# Runs once, on the very first boot of each card made from the master image:
# gives the board its own name and its own SSH identity.
set -u
MARK=/var/lib/scoreboard/firstboot_done
mkdir -p /var/lib/scoreboard

# unique, readable name from the Wi-Fi hardware address: scoreboard-a1b2
MAC=""
for n in /sys/class/net/wlan0/address /sys/class/net/eth0/address; do
    [ -r "$n" ] && MAC=$(tr -d ':' < "$n") && break
done
SUFFIX=${MAC: -4}
[ -n "$SUFFIX" ] || SUFFIX=$(tr -dc 'a-f0-9' < /dev/urandom | head -c4)
NAME="scoreboard-$SUFFIX"
hostnamectl set-hostname "$NAME" 2>/dev/null || echo "$NAME" > /etc/hostname
if grep -q "^127.0.1.1" /etc/hosts; then
    sed -i "s/^127.0.1.1.*/127.0.1.1\t$NAME/" /etc/hosts
else
    printf "127.0.1.1\t%s\n" "$NAME" >> /etc/hosts
fi

# SSH host keys were removed from the image so no two boards share one
ssh-keygen -A >/dev/null 2>&1

touch "$MARK"
exit 0
