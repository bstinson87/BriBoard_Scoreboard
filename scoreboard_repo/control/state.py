"""
Tiny shared state file so the touch control panel (control/server.py) and
the background poller (poller.py) agree on the current mode override
without needing a shared process or socket.

Values: "auto" (default - season-based switching), "fantasy", "sports"
(all configured leagues), "off" (blanks the display and pauses polling),
a specific league key from config.LIVE_TICKER_LEAGUES (e.g. "nfl",
"college-football") to show just that one league, or a racing series key
from config.RACING_LEAGUES (e.g. "nascar-premier"), or "fantasy:yahoo:<league_id>" / "fantasy:espn" to show
just one fantasy league, or "custom" to show the message/image set from
the control panel (control/custom.py), or "game" to follow one live game
in detail (control/single_game.py holds which game), or "favorites" to show
only games involving the favorite teams picked on the touch panel.
"""

import json
import os
import threading

import config as _cfg

# getattr so a board whose config.py predates one of these sections (e.g. no
# fantasy leagues, or no racing/rankings) still starts.
LIVE_TICKER_LEAGUES = getattr(_cfg, "LIVE_TICKER_LEAGUES", [])
RACING_LEAGUES = getattr(_cfg, "RACING_LEAGUES", [])
RANKINGS_LEAGUES = getattr(_cfg, "RANKINGS_LEAGUES", [])
YAHOO_LEAGUES = getattr(_cfg, "YAHOO_LEAGUES", [])
ESPN_LEAGUE = getattr(_cfg, "ESPN_LEAGUE", None)

MODE_FILE = os.path.expanduser("~/.scoreboard_mode_override.json")
_BASE_MODES = ("auto", "fantasy", "sports", "off", "custom", "game", "favorites")
LEAGUE_KEYS = tuple(cfg["league"] for cfg in LIVE_TICKER_LEAGUES)
RACING_KEYS = tuple(cfg["league"] for cfg in RACING_LEAGUES)
RANKINGS_KEYS = tuple(cfg["league"] for cfg in RANKINGS_LEAGUES)

# One selectable entry per configured fantasy league, so a board can show a
# single league instead of rotating through all of them. Keys are stable
# ("fantasy:yahoo:<league_id>", "fantasy:espn") and don't depend on the
# league's display name.
FANTASY_LEAGUES = [
    {"key": f"fantasy:yahoo:{cfg['league_id']}", "label": cfg["name"], "source": "yahoo", "cfg": cfg}
    for cfg in YAHOO_LEAGUES
] + (
    [{"key": "fantasy:espn", "label": ESPN_LEAGUE["name"], "source": "espn", "cfg": ESPN_LEAGUE}]
    if ESPN_LEAGUE else []
)
FANTASY_LEAGUE_KEYS = tuple(lg["key"] for lg in FANTASY_LEAGUES)

VALID_MODES = _BASE_MODES + LEAGUE_KEYS + RACING_KEYS + RANKINGS_KEYS + FANTASY_LEAGUE_KEYS

_lock = threading.Lock()


def read_mode() -> str:
    with _lock:
        if not os.path.exists(MODE_FILE):
            return "auto"
        try:
            with open(MODE_FILE) as f:
                mode = json.load(f).get("mode", "auto")
        except Exception:  # noqa: BLE001 - corrupt/missing file just falls back to auto
            return "auto"
    mode = mode if mode in VALID_MODES else "auto"

    # A timed custom message/image hands the board back to whatever it was
    # showing before, once its time is up. Checked here (outside the lock)
    # because the poller already calls read_mode() every second.
    if mode == "custom":
        from control import custom  # local import: keeps state.py import-light
        if custom.is_expired():
            back = custom.get_return_mode()
            mode = write_mode(back if back in VALID_MODES and back != "custom" else "auto")
            custom.clear_expiry()
    return mode


def write_mode(mode: str) -> str:
    if mode not in VALID_MODES:
        mode = "auto"
    with _lock:
        with open(MODE_FILE, "w") as f:
            json.dump({"mode": mode}, f)
    return mode
