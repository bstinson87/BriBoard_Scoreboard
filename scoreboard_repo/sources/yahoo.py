"""
Pulls live matchup scores from Yahoo Fantasy Football using yfpy.

yfpy handles the OAuth2 dance for you: the first time you run this,
it will prompt you (via console + browser) to authorize the app once,
then it caches a refresh token in config.YAHOO_TOKEN_DIR so subsequent
runs are silent.
"""

import os
from pathlib import Path

import os as _os
import config as _cfg

YAHOO_CONSUMER_KEY = getattr(_cfg, "YAHOO_CONSUMER_KEY", "")
YAHOO_CONSUMER_SECRET = getattr(_cfg, "YAHOO_CONSUMER_SECRET", "")
YAHOO_TOKEN_DIR = getattr(_cfg, "YAHOO_TOKEN_DIR", _os.path.expanduser("~/.yahoo_scoreboard_tokens"))
YAHOO_LEAGUES = getattr(_cfg, "YAHOO_LEAGUES", [])


def _query_for_league(league_cfg):
    # Imported here so boards without Yahoo leagues (or without yfpy
    # installed) can still run the ticker and everything else.
    from yfpy.query import YahooFantasySportsQuery

    # A separate .env token file per league, so each keeps its own
    # cached refresh token and only needs the verifier prompt once ever.
    token_dir = Path(YAHOO_TOKEN_DIR) / league_cfg["league_id"]
    token_dir.mkdir(parents=True, exist_ok=True)

    return YahooFantasySportsQuery(
        league_id=league_cfg["league_id"],
        game_code=league_cfg["game_code"],
        game_id=None,
        yahoo_consumer_key=YAHOO_CONSUMER_KEY,
        yahoo_consumer_secret=YAHOO_CONSUMER_SECRET,
        env_file_location=token_dir,
        save_token_data_to_env_file=True,
        yahoo_access_token_json=None,
        offline=False,
    )


def _token_dir(league_cfg):
    return Path(YAHOO_TOKEN_DIR) / league_cfg["league_id"]


def is_authorized(league_cfg):
    """
    True once this league has a saved Yahoo token (i.e. authorize_yahoo.py
    has been run successfully for it). Checked before every fetch so the
    background service never sits waiting on an interactive "enter
    verifier" prompt that nobody can answer.
    """
    d = _token_dir(league_cfg)
    try:
        return d.is_dir() and any(f.is_file() and f.stat().st_size > 0 for f in d.iterdir())
    except OSError:
        return False


_warned_unauthorized = set()


def get_yahoo_scores(league_key=None):
    """
    league_key: optional "fantasy:yahoo:<league_id>" to fetch just one
    league; None fetches all configured leagues. Leagues without a saved
    token are skipped quietly (logged once) rather than failing every poll.

    Returns a list of league dicts:
    {
        "name": "League A",
        "matchups": [
            {"home": "Team1", "home_score": 84.2, "away": "Team2", "away_score": 79.5},
            ...
        ]
    }
    """
    results = []
    for league_cfg in YAHOO_LEAGUES:
        if league_key is not None and league_key != f"fantasy:yahoo:{league_cfg['league_id']}":
            continue
        if not is_authorized(league_cfg):
            if league_cfg["league_id"] not in _warned_unauthorized:
                _warned_unauthorized.add(league_cfg["league_id"])
                print(f"[yahoo] {league_cfg['name']}: not authorized yet - skipping "
                      f"(run: sudo venv/bin/python3 authorize_yahoo.py)")
            continue
        try:
            query = _query_for_league(league_cfg)
            current_week = query.get_league_metadata().current_week
            scoreboard = query.get_league_scoreboard_by_week(current_week)

            matchups = []
            for matchup in scoreboard.matchups:
                teams = matchup.teams
                if len(teams) != 2:
                    continue
                home, away = teams[0], teams[1]

                def _logo_url(team):
                    # yfpy team_logos is a list of TeamLogo objects with a .url
                    logos = getattr(team, "team_logos", None)
                    if logos:
                        return logos[0].url
                    return None

                matchups.append({
                    "home": home.name.decode() if isinstance(home.name, bytes) else home.name,
                    "home_score": float(home.team_points.total),
                    "home_logo": _logo_url(home),
                    "away": away.name.decode() if isinstance(away.name, bytes) else away.name,
                    "away_score": float(away.team_points.total),
                    "away_logo": _logo_url(away),
                })

            results.append({"name": league_cfg["name"], "matchups": matchups})
        except Exception as exc:  # noqa: BLE001 - keep the ticker alive on API hiccups
            print(f"[yahoo] failed to fetch {league_cfg['name']}: {exc}")
            results.append({"name": league_cfg["name"], "matchups": [], "error": True})

    return results
