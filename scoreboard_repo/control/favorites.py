"""
Per-Pi favorite-team storage, so anyone using this specific board (you or
a friend it was built for) can pick their own favorites through the touch
control panel, instead of a deployer hand-editing config.py on someone
else's behalf and potentially guessing wrong.

Stored as a simple local JSON file: {league_key: [ABBR, ABBR, ...]}.
Completely independent per Pi - each board keeps its own favorites file,
so friends' boards never affect each other or the one you built first.
"""

import json
import os
import threading

FAVORITES_FILE = os.path.expanduser("~/.scoreboard_favorites.json")

_lock = threading.Lock()


def _read_all_unlocked():
    if not os.path.exists(FAVORITES_FILE):
        return {}
    try:
        with open(FAVORITES_FILE) as f:
            return json.load(f)
    except Exception:  # noqa: BLE001 - corrupt/missing file just starts empty
        return {}


def _write_all_unlocked(data):
    with open(FAVORITES_FILE, "w") as f:
        json.dump(data, f)


def get_favorites(league_key):
    """Returns the list of favorite team abbreviations for one league."""
    with _lock:
        return _read_all_unlocked().get(league_key, [])


def get_all_favorites():
    """Returns the full {league_key: [abbreviations]} mapping."""
    with _lock:
        return _read_all_unlocked()


def add_favorite(league_key, abbreviation):
    """Adds a team (by abbreviation) to a league's favorites, if not already present."""
    abbreviation = abbreviation.upper()
    with _lock:
        data = _read_all_unlocked()
        current = data.get(league_key, [])
        if abbreviation not in current:
            current.append(abbreviation)
        data[league_key] = current
        _write_all_unlocked(data)
        return current


def remove_favorite(league_key, abbreviation):
    """Removes a team (by abbreviation) from a league's favorites."""
    abbreviation = abbreviation.upper()
    with _lock:
        data = _read_all_unlocked()
        current = [a for a in data.get(league_key, []) if a != abbreviation]
        data[league_key] = current
        _write_all_unlocked(data)
        return current
