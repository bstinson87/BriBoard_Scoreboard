# Fantasy Football LED Scoreboard

## Install on a new board

```bash
sudo apt-get install -y git
git clone https://github.com/Bstinson87/BriBoard_Scoreboard.git ~/Scoreboard
cd ~/Scoreboard && bash install.sh
```
Then put your own settings (panel count, Yahoo/ESPN leagues, favourite teams) in
`config_local.py` - **not** `config.py`. Updates replace `config.py`; they never touch
`config_local.py`. See `config_local.py.example`.

## Making cards (for friends' boards)

See `image/BUILD_CARDS.md`: build one master card, copy it to an image, flash that to every new card.
A new board starts its own Wi-Fi, you pick the home network on your phone, answer three setup questions, done.

## Updating

Open the control page -> **Software**. It checks once a day and shows "Update available" with
what's new. Tap **Update now**: the board downloads the release, installs anything new,
checks it, restarts, and goes back to the old version by itself if the new one doesn't start.
Options: install automatically overnight (3-4 AM), and Stable or Beta releases.

Boards installed before the update system existed: run `migrate_existing.sh` once
(see the header of that file). Your settings are carried over automatically.

Publishing a release (maintainer): add a section to `CHANGELOG.md`, then `tools/release.sh 1.2.0`.

---

Raspberry Pi 4 + chained 64x32 (4mm) RGB LED matrix panels. Shows live
Yahoo/ESPN fantasy football scores in-season, with flash-alert graphics on
score changes, and automatically switches to a live pro/college sports
ticker in the offseason.

## Hardware

- Raspberry Pi 4 (2GB+ is plenty)
- Adafruit RGB Matrix Bonnet or HAT
- 64x32 P4 panels, chained (start with 3 in a row = 192x32 canvas; adjust
  `chain_length`/`parallel` in `config.py` for your layout)
- 5V power injected directly into each panel (don't rely on the HAT alone
  past 2 panels) — this is the #1 cause of dim/flickering chains
- Separate 5V supply sized for panel count (~4-5A per 64x32 P4 panel at
  full white brightness; less in practice for score text)

## Software setup

```bash
sudo apt-get update
sudo apt-get install -y python3-dev python3-pip git libcairo2

# Build the matrix driver from source (not on pip)
git clone https://github.com/hzeller/rpi-rgb-led-matrix.git
cd rpi-rgb-led-matrix/bindings/python
sudo apt-get install -y python3-dev cython3
pip install . --break-system-packages
cd ../../..

pip3 install -r requirements.txt --break-system-packages
```

Disable the onboard sound module (conflicts with the matrix driver's use of
PWM/timers) — add to `/boot/firmware/config.txt`:
```
dtparam=audio=off
```

Isolate a CPU core for smoother rendering — add to `/boot/firmware/cmdline.txt`:
```
isolcpus=3
```

## Credentials

### Yahoo (2 leagues)
1. Create an app at https://developer.yahoo.com/apps/create/ — Fantasy
   Sports API, **Read** permission.
2. Export the consumer key/secret as environment variables:
   ```bash
   export YAHOO_CONSUMER_KEY="..."
   export YAHOO_CONSUMER_SECRET="..."
   ```
3. Fill in your two league IDs in `config.py` under `YAHOO_LEAGUES` (the
   numeric ID from your league's Yahoo URL).
4. First run will prompt you to authorize once in a browser; after that
   `yfpy` caches a refresh token and it's silent.

### ESPN (1 league)
If the league is private, grab your `SWID` and `espn_s2` cookies (logged
into ESPN Fantasy → browser DevTools → Application/Storage → Cookies):
```bash
export ESPN_LEAGUE_ID="your_league_id"
export ESPN_SWID="{...}"
export ESPN_S2="..."
```
Fill in `year` in `config.py` under `ESPN_LEAGUE`.

## Running

```bash
sudo python3 main.py
```

`sudo` is required for direct GPIO access. Score data refreshes every
`POLL_INTERVAL_SECONDS` (default 20s) in a background thread so the display
never stutters while waiting on the network.

## Raspberry Pi 3A+ / RTC HAT notes

If you're running a Pi 3A+ instead of a Pi 4:

- `gpio_slowdown` in `config.py` should be `1` (already set) — Pi 4's `4`
  will just make things dimmer/slower than needed on a 3A+.
- No Ethernet on the 3A+, so you're WiFi-only — use 5GHz if your router
  supports it, since the whole display depends on staying connected.
- Only 512MB RAM — keep `POLL_INTERVAL_SECONDS` at 20s or higher rather
  than polling more aggressively.

If your HAT includes the onboard RTC (DS1307/PCF8523 depending on
revision — check silkscreen or the Adafruit product page), enable it so
the Pi keeps correct time through reboots/outages with no network. This
matters here because Yahoo's OAuth requests are time-signed, and the
offseason/fantasy-season switch in `config.py` depends on the system date:

```bash
sudo raspi-config   # Interface Options -> I2C -> Enable

# confirm the RTC is detected (look for a device at 0x68)
sudo apt-get install -y i2c-tools
i2cdetect -y 1

# add the overlay for your chip - edit /boot/firmware/config.txt:
#   dtoverlay=i2c-rtc,ds1307     (or ds3231 / pcf8523 - match your board)

sudo reboot

# after reboot, set the RTC from system time once (while you have network/NTP):
sudo hwclock -w

# then on every future boot, load time FROM the RTC before anything else runs:
sudo hwclock -s
```

Add that last `hwclock -s` command to a startup script (or a systemd unit
that runs before your scoreboard service) so it always executes before
`main.py`, not just once manually.

## Touch mode control (Fantasy / Sports / Auto)

A small web control panel runs automatically alongside the scoreboard -
no extra screen wired to the Pi required. From any phone, tablet, or
touchscreen device **on the same WiFi network**, open a browser to:

```
http://<pi-ip-address>:5000
```

Find the Pi's address by running `hostname -I` on the Pi itself. Three
buttons: **Fantasy Football**, **Live Sports Ticker**, and **Auto**
(falls back to the season-based switching described below). The
selection is saved instantly and picked up by the poller on its next
cycle (within `POLL_INTERVAL_SECONDS`).

If you want a dedicated physical touch device rather than reaching for
your phone each time, either works well with zero extra setup on the Pi
itself:
- An old Android/iOS phone or small tablet, mounted near the scoreboard,
  with its browser pointed at the control URL (add it to the home screen
  for a one-tap "app" feel)
- A cheap Android tablet running a kiosk-mode browser app pointed at the
  same URL, so it boots straight into the control panel

Since this is a Flask dev server, it's fine for personal/local use like
this but isn't intended to be exposed outside your home network.

## Offseason mode

`poller.py` automatically switches to `sources/live_scores.py` (NFL, NBA,
MLB, NHL, NCAAF via ESPN's public no-auth scoreboard API) outside the
fantasy season window defined in `config.py`
(`FANTASY_SEASON_START_MONTH_DAY` / `FANTASY_SEASON_END_MONTH_DAY`). No
setup needed — it just works once the calendar rolls over. Add more
leagues to `LIVE_TICKER_LEAGUES` freely (any league on ESPN's site works,
e.g. `"soccer"`/`"eng.1"` for the Premier League).

## Tuning

- **Flicker**: raise `gpio_slowdown` in `config.py` (try 3-4 on a Pi 4).
- **Colors look off**: change `led_rgb_sequence` (try `"RBG"`, `"GRB"`, etc.
  until colors match).
- **Scroll speed**: `SCROLL_SPEED_PX_PER_FRAME` and `FRAME_DELAY_SECONDS`.
- **Alert graphics**: tweak `build_alert_overlay()` in `matrix/render.py` —
  swap in team logo images with `Image.open()` + `paste()` instead of text
  if you want logos rather than plain arrows/colors.
