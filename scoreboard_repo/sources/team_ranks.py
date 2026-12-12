"""
A per-league AP Top 25 rank lookup (abbreviation -> current rank), built
from ESPN's rankings endpoint. Used to annotate and reorder games in the
regular scrolling ticker - favorites first, then other ranked teams
(best rank first), then everyone else.

Cached in memory and refreshed periodically, same pattern as
sources/team_logos.py - rankings only change weekly during the season,
so there's no need to re-fetch this on every poll cycle.
"""

import time
import requests

CACHE_TTL_SECONDS = 6 * 60 * 60  # refresh a few times a day

_cache = {}  # league_slug -> {"fetched_at": ts, "ranks": {ABBR: rank_int}}


def _fetch_league_ranks(sport, league_slug):
    url = f"https://site.api.espn.com/apis/site/v2/sports/{sport}/{league_slug}/rankings"
    ranks = {}
    try:
        resp = requests.get(url, timeout=10)
        resp.raise_for_status()
        payload = resp.json()

        polls = payload.get("rankings", [])
        if not polls:
            return ranks

        for rank_entry in polls[0].get("ranks", []):
            team = rank_entry.get("team", {})
            abbr = team.get("abbreviation")
            position = rank_entry.get("current")
            if abbr and position:
                ranks[abbr.upper()] = position
    except Exception as exc:  # noqa: BLE001 - a failed refresh just leaves the old/empty cache
        print(f"[team_ranks] failed to fetch rankings for {league_slug}: {exc}")
    return ranks


def get_team_rank(sport, league_slug, abbreviation):
    """
    Returns the current AP Top 25 rank (1-25) for `abbreviation` within
    `league_slug` (e.g. sport="football", league_slug="college-football"),
    or None if unranked or the league doesn't have a rankings poll.
    `league_slug` should be the real ESPN league slug, not a
    conference-filtered view's internal key.
    """
    if not abbreviation:
        return None

    entry = _cache.get(league_slug)
    stale = entry is None or (time.time() - entry["fetched_at"]) > CACHE_TTL_SECONDS
    if stale:
        ranks = _fetch_league_ranks(sport, league_slug)
        if ranks or entry is None:
            _cache[league_slug] = {"fetched_at": time.time(), "ranks": ranks}
        entry = _cache[league_slug]

    return entry["ranks"].get(abbreviation.upper())
