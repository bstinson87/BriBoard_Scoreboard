"""
Remembers which single game the board is following in "game" mode.

Stored in a small JSON file next to the mode override so the control panel
(control/server.py) and the poller (poller.py) agree without sharing a
process. The selection holds just enough to find the game again on ESPN:
sport + league slug + event id (+ the scoreboard group filter that was
used to list it, which some college games need to be found).
"""

import json
import os
import threading

GAME_FILE = os.path.expanduser("~/.scoreboard_game.json")
_lock = threading.Lock()


def get_selection():
    """Returns the saved selection dict, or None if nothing is selected."""
    with _lock:
        try:
            with open(GAME_FILE) as f:
                sel = json.load(f)
        except Exception:  # noqa: BLE001 - missing/corrupt file means "no game picked"
            return None
    if not isinstance(sel, dict) or not sel.get("event_id"):
        return None
    return sel


def set_selection(sport, league, event_id, group_id=None, label="", matchup="", mode_key=""):
    sel = {
        "sport": str(sport),
        "league": str(league),
        "event_id": str(event_id),
        "group_id": str(group_id) if group_id else None,
        "label": str(label)[:80],
        "matchup": str(matchup)[:40],   # "SEA @ DEN", just for the control panel
        "mode_key": str(mode_key)[:60],  # control-panel league button to return to when the game ends
    }
    with _lock:
        with open(GAME_FILE, "w") as f:
            json.dump(sel, f)
    return sel


def version():
    """A short string that changes whenever a different game is picked, so
    the renderer (which watches the poller's league_filter) notices."""
    sel = get_selection()
    return f"{sel['league']}:{sel['event_id']}" if sel else "none"
