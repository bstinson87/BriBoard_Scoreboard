# Changelog

## 1.0.2
- Support for the Adafruit Triple Matrix Bonnet (three chains in parallel, e.g. 6 panels as 3 chains of 2). Off by default; turn on with `PARALLEL_AS_STRIP = True` in `config_local.py` (see `config_local.py.example`).

## 1.0.1
- The panel scrolls the control-panel address (http://IP:5000) once each time the board starts.
- Service now always restarts itself if it stops.

## 1.0.0
First release delivered through the built-in updater.
- Settings now live in `config_local.py`, so updates never overwrite them.
- Software section in the web app: check for updates, update with one tap, automatic rollback if a new version doesn't start.
- Redesigned, less crowded control panel.
- WNBA, NCAA women's basketball and NCAA women's volleyball.
- My Teams Only mode with continuous scrolling.
- Wider NBA layout (live clock, lead, crunch time, pregame countdown), fouls and bonus.
- Emoji in team names, all NCAAF games (FBS + FCS), D-I college basketball.
- Wi-Fi page, watchdog and setup hotspot.
- First-run setup page (panels, brightness, time zone) and a time zone setting; ready-to-flash card image tooling in `image/`.
