"""
A per-league team lookup table - best logo URL and brand color, keyed by
abbreviation - built from ESPN's full team list rather than each game's
embedded team data - the scoreboard endpoint's embedded "logos" list is
inconsistent (sometimes empty, sometimes missing the dark-background
variant), while the full /teams endpoint reliably has the complete set
for every team, plus each team's primary color.

Fetched once per league and cached in memory for CACHE_TTL_SECONDS, so
normal polling doesn't re-fetch this on every cycle - only the game
scores themselves need to be that fresh, not the logo/color data.
"""

import time
import requests

CACHE_TTL_SECONDS = 24 * 60 * 60  # rebuild once a day - logos/colors rarely change

_cache = {}  # league_slug -> {"fetched_at": ts, "logos": {ABBR: url}, "colors": {ABBR: (r,g,b)}}


def _best_logo_url(logos):
    """
    Same preference order used elsewhere: a dark/black-background variant
    first (several naming schemes exist across sports), then "default",
    then "full", falling back to whatever's first if none of those match.
    """
    if not logos:
        return None

    def _score(entry):
        rel = [str(r).lower() for r in (entry.get("rel") or [])]
        if "dark" in rel or any("black" in r for r in rel):
            return 0
        if "default" in rel:
            return 1
        if "full" in rel:
            return 2
        return 3

    return min(logos, key=_score).get("href")


def _parse_hex_color(hex_str):
    """
    ESPN reports colors as a 6-character hex string with no leading "#"
    (e.g. "BB0000"). Returns an (r, g, b) tuple, or None if missing/blank/
    unparseable (a few teams have an empty or all-white "000000"/"ffffff"
    placeholder rather than a real brand color).
    """
    if not hex_str or len(hex_str) != 6:
        return None
    try:
        return tuple(int(hex_str[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return None


def _fetch_league_data(sport, league_slug):
    """
    Pulls the full team list for a league and builds
    {ABBREVIATION: best_logo_url}, {ABBREVIATION: (r,g,b)} primary color,
    and {ABBREVIATION: (r,g,b)} secondary/alternate color mappings in one
    request. Abbreviations are unique within a given league's own data,
    so this is a safe cache key.
    """
    url = f"https://site.api.espn.com/apis/site/v2/sports/{sport}/{league_slug}/teams?limit=1000"
    logos, colors, secondary_colors, names = {}, {}, {}, {}
    try:
        resp = requests.get(url, timeout=10)
        resp.raise_for_status()
        payload = resp.json()
        teams = payload["sports"][0]["leagues"][0]["teams"]
        for entry in teams:
            team = entry["team"]
            abbr = team.get("abbreviation")
            if not abbr:
                continue
            abbr = abbr.upper()

            best_logo = _best_logo_url(team.get("logos", []))
            if best_logo:
                logos[abbr] = best_logo

            color = _parse_hex_color(team.get("color"))
            if color:
                colors[abbr] = color

            alt_color = _parse_hex_color(team.get("alternateColor"))
            if alt_color:
                secondary_colors[abbr] = alt_color

            display_name = team.get("displayName") or team.get("name")
            if display_name:
                names[abbr] = display_name
    except Exception as exc:  # noqa: BLE001 - a failed refresh just leaves the old/empty cache
        print(f"[team_logos] failed to fetch team list for {league_slug}: {exc}")
    return logos, colors, secondary_colors, names


def _get_cache_entry(sport, league_slug):
    entry = _cache.get(league_slug)
    stale = entry is None or (time.time() - entry["fetched_at"]) > CACHE_TTL_SECONDS
    if stale:
        logos, colors, secondary_colors, names = _fetch_league_data(sport, league_slug)
        if logos or colors or entry is None:
            # Only overwrite a previously-good cache with an empty result
            # if we had nothing cached yet - a failed refresh shouldn't
            # wipe out a working cache from earlier.
            _cache[league_slug] = {
                "fetched_at": time.time(), "logos": logos,
                "colors": colors, "secondary_colors": secondary_colors,
                "names": names,
            }
        entry = _cache[league_slug]
    return entry


def get_team_logo(sport, league_slug, abbreviation):
    """
    Returns the best logo URL for `abbreviation` within `league_slug`
    (e.g. sport="football", league_slug="college-football", abbreviation="IOWA"),
    refreshing the league's cached lookup table if it's missing or stale.
    Returns None if the team isn't found (e.g. an FCS opponent not in the
    main team list) - callers should fall back to embedded per-game data
    in that case.
    """
    if not abbreviation:
        return None
    entry = _get_cache_entry(sport, league_slug)
    return entry["logos"].get(abbreviation.upper())


def get_team_color(sport, league_slug, abbreviation):
    """
    Returns `abbreviation`'s primary brand color as an (r, g, b) tuple,
    or None if unavailable.
    """
    if not abbreviation:
        return None
    entry = _get_cache_entry(sport, league_slug)
    return entry["colors"].get(abbreviation.upper())


def get_team_secondary_color(sport, league_slug, abbreviation):
    """
    Returns `abbreviation`'s secondary/alternate brand color as an
    (r, g, b) tuple, or None if unavailable.
    """
    if not abbreviation:
        return None
    entry = _get_cache_entry(sport, league_slug)
    return entry["secondary_colors"].get(abbreviation.upper())


def get_team_choices(sport, league_slug):
    """
    Returns a sorted [(abbreviation, display_name), ...] list for every
    team in this league - used to populate the favorite-team picker on
    the touch control panel, so people select from real team names
    rather than needing to know ESPN's abbreviation codes.
    """
    entry = _get_cache_entry(sport, league_slug)
    return sorted(entry["names"].items(), key=lambda pair: pair[1])
