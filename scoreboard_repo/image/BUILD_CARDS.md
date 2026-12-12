# Making ready-to-go scoreboard cards

One time: build a **master** card. After that, every new board is just *flash the image, plug it in*.

## What you need
- A **16 GB** (or smaller) microSD for the master. The image is as big as the master card, so don't use the 128 GB one.
  Cards you flash it to must be the same size or larger.
- Preferably build the master on a **Pi 3** (it runs the image on both Pi 3 and Pi 4; building on the older chip is the safe direction).
- A Mac/PC with Raspberry Pi Imager. Your SSH public key: `cat ~/.ssh/id_ed25519.pub` (no key yet: `ssh-keygen -t ed25519`).
- The repo URL from PUBLISHING.md.

## 1. Flash the master
Raspberry Pi Imager -> **Raspberry Pi OS Lite (64-bit)**, then Edit Settings:
- Hostname `scoreboard-master`, username **scoreboard**
- Wi-Fi: your network (only for building)
- Services -> Enable SSH -> **Allow public-key authentication only** and paste your public key
- Set your locale/time zone

## 2. Install everything (about 20-40 minutes on a Pi 3)
```
ssh scoreboard@scoreboard-master.local
sudo apt-get install -y git
git clone https://github.com/Bstinson87/BriBoard_Scoreboard.git ~/Scoreboard
cd ~/Scoreboard && bash install.sh && sudo reboot
```
After the reboot:
```
cd ~/Scoreboard && sudo bash image/make_master.sh      # WIFI_COUNTRY=GB sudo -E bash ... for outside the US
```

## 3. Test it like a customer would
Connect a panel, then `sudo reboot`. The panel should scroll the welcome message. Open the control page
(`http://scoreboard-master.local:5000`), go through the setup page, and tap a league. Fix anything now.
To test the Wi-Fi hotspot, see `wifi_setup/` (it needs a screen or Ethernet attached).

## 4. Scrub and power off
```
cd ~/Scoreboard && sudo bash image/scrub_for_imaging.sh
```
Type SCRUB. It removes Wi-Fi networks, logins, tokens, settings and SSH keys, shrinks the junk, and powers off.
Your SSH session will end by itself. Wait until the green activity light stops (a few minutes), then take the card out.

## 5. Make the image (Mac)
```
diskutil list                      # find the card, e.g. /dev/disk4 - be certain
diskutil unmountDisk /dev/disk4
sudo dd if=/dev/rdisk4 bs=4m | xz -T0 -6 > scoreboard-v1.img.xz
```
(`brew install pv`, then `sudo dd ... | pv | xz ...` shows progress.) Keep this file; it is your master.

## 6. Make a card for a board
Raspberry Pi Imager -> Choose OS -> **Use custom** -> `scoreboard-v1.img.xz` -> choose the card -> Write.
(Skip the customization prompts: the image is already set up.)

## What happens on the board
1. First boot (about a minute): it names itself `scoreboard-xxxx` and makes its own SSH keys.
2. No Wi-Fi known, so it starts **Scoreboard-Setup** (password `scoreboard`) and the panel scrolls the instructions.
3. On a phone: join Scoreboard-Setup, pick the home Wi-Fi, enter its password.
4. The panel then shows `http://<address>:5000`. Open it, answer the three setup questions (panels, brightness, time zone). Done.
5. Yahoo/ESPN fantasy, favorites, etc. are set from the web page or later over SSH.

## Later
- You don't need a new image for each release: boards update themselves from the Software page.
- Make a new master only when the operating system or the matrix driver needs to change.
- Getting into a board: `ssh scoreboard@scoreboard-xxxx.local` (your key only).

## Check before you hand one out
Yahoo/ESPN logins, favorites and Wi-Fi from the master must NOT be on the image. Scrub removes them; to be sure,
flash one card from the image and check it shows the setup flow, not your Wi-Fi.
