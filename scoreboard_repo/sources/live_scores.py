"""
Offseason mode: pulls real, live scores for popular leagues (NFL, NBA, MLB,
NHL, NCAAF, etc.) from ESPN's public, no-auth scoreboard endpoints. This is
the same data ESPN.com uses and requires no API key.
"""

import requests
from datetime import datetime
from zoneinfo import ZoneInfo

import config as _cfg
from config import LIVE_TICKER_LEAGUES, RACING_LEAGUES, RANKINGS_LEAGUES

FAVORITE_TEAMS = getattr(_cfg, "FAVORITE_TEAMS", {})
CONFERENCE_LOGOS = getattr(_cfg, "CONFERENCE_LOGOS", {})
from control.favorites import get_favorites as get_dynamic_favorites
from sources.team_logos import get_team_logo, get_team_color, get_team_secondary_color
from sources.team_ranks import get_team_rank
from sources.espn_urls import fetch_scoreboard

DISPLAY_TIMEZONE = ZoneInfo(getattr(__import__("config"), "TIMEZONE", "America/Chicago"))

BASE_URL = "https://site.api.espn.com/apis/site/v2/sports/{sport}/{league}/scoreboard"


def get_live_scores(league_filter=None, favorites_only=False):
    """
    Returns a list of league dicts:
    {
        "name": "NFL",
        "league_logo": "https://a.espncdn.com/.../nfl.png",  # league's own logo
        "games": [
            {"home": "Team1", "home_score": 21, "away": "Team2", "away_score": 17,
             "status": "Q3 4:12", "favorite": True},
            ...
        ]
    }
    Games involving a team listed in config.FAVORITE_TEAMS are sorted to
    the front of each league's list and flagged with "favorite": True so
    the renderer can highlight them.

    If `league_filter` is given (a league key like "nfl" or
    "college-football", matching config.LIVE_TICKER_LEAGUES), only that
    one league is fetched - avoids needless requests to the others when
    the touch panel has a specific league selected.

    If `favorites_only` is True, only games involving a favorite team are
    kept (leagues with none are dropped), and a game that appears in more
    than one view (e.g. NCAAF and its Big Ten view) is listed once.
    """
    leagues_to_fetch = LIVE_TICKER_LEAGUES
    if league_filter:
        leagues_to_fetch = [cfg for cfg in LIVE_TICKER_LEAGUES if cfg["league"] == league_filter]

    results = []
    seen_favorite_games = set()
    for cfg in leagues_to_fetch:
        # url_league lets a config entry (e.g. a conference-filtered view)
        # use a different ESPN slug than its own internal "league" key -
        # falls back to "league" itself for normal entries.
        espn_league = cfg.get("url_league", cfg["league"])
        # Favorites picked through the touch control panel (per-Pi, so
        # each friend's board can have its own) take priority; fall back
        # to config.py's static list for a league nobody's touched yet
        # via the picker.
        dynamic = get_dynamic_favorites(espn_league)
        favorites = {t.upper() for t in (dynamic or FAVORITE_TEAMS.get(espn_league, []))}
        try:
            payload = fetch_scoreboard(requests, cfg["sport"], espn_league, cfg.get("group_id"))

            # The league's own logo (e.g. the NFL shield), separate from
            # any team's logo - lives in the top-level "leagues" metadata
            # ESPN includes alongside the events. For a conference-
            # filtered view (Big Ten, SEC, etc.), ESPN's public API
            # doesn't expose the conference's own logo anywhere (checked
            # the scoreboard's "groups" field, the "leagues" metadata,
            # and the dedicated /groups endpoint - none have it) - so
            # those use a small hardcoded lookup instead.
            league_meta = (payload.get("leagues") or [{}])[0]
            league_logo = (league_meta.get("logos") or [{}])[0].get("href")
            league_logo = CONFERENCE_LOGOS.get(cfg["league"], league_logo)

            games = []
            for event in payload.get("events", []):
                competition = event["competitions"][0]
                competitors = competition["competitors"]
                home = next(c for c in competitors if c["homeAway"] == "home")
                away = next(c for c in competitors if c["homeAway"] == "away")
                status_type = competition["status"]["type"]
                status = status_type["shortDetail"]
                completed = bool(status_type.get("completed", False))
                is_pregame = status_type.get("state") == "pre"

                # ESPN's shortDetail formats scheduled game times in
                # Eastern ("7:00 PM ET") - for a not-yet-started game,
                # convert the raw kickoff time ourselves to Central
                # instead. Live/in-progress status (clock/quarter) and
                # "Final" aren't clock times, so those are left as-is.
                if is_pregame:
                    try:
                        game_dt_utc = datetime.fromisoformat(event["date"].replace("Z", "+00:00"))
                        game_dt_local = game_dt_utc.astimezone(DISPLAY_TIMEZONE)
                        status = game_dt_local.strftime("%-I:%M %p ") + game_dt_local.tzname()
                    except Exception:  # noqa: BLE001 - fall back to ESPN's original (Eastern) string
                        pass

                # Betting spread, when ESPN has odds posted for this game
                # (usually only available before/near kickoff).
                odds = competition.get("odds") or []
                spread = odds[0].get("details") if odds else None

                # Win-loss record, shown in place of the (meaningless,
                # still 0-0) score for a game that hasn't started yet.
                def _record(competitor):
                    records = competitor.get("records") or []
                    return records[0].get("summary") if records else None

                home_record = _record(home)
                away_record = _record(away)

                # Only present for some sports (notably football) while a
                # game is in progress - ESPN's most recently processed
                # play. Not guaranteed to be exactly the scoring play, but
                # in practice lines up well since scores only change
                # because of a play.
                last_play = (competition.get("situation") or {}).get("lastPlay", {}).get("text")

                # Which team currently has the ball, if any (only present
                # for in-progress football games) - compared against each
                # competitor's own team ID to know which side to mark.
                possession_team_id = (competition.get("situation") or {}).get("possession")
                home_has_ball = possession_team_id is not None and possession_team_id == home["team"].get("id")
                away_has_ball = possession_team_id is not None and possession_team_id == away["team"].get("id")

                def _logo(competitor):
                    # Primary source: the general per-league lookup table,
                    # built from each league's full team list rather than
                    # this game's embedded data (which is inconsistent -
                    # sometimes missing entirely, sometimes missing the
                    # dark-background variant specifically).
                    abbr = competitor["team"].get("abbreviation")
                    from_lookup = get_team_logo(cfg["sport"], espn_league, abbr)
                    if from_lookup:
                        return from_lookup

                    # Fallback: whatever's embedded in this game's own
                    # data (covers teams the main list might be missing,
                    # e.g. a small FCS opponent in an NCAAF game).
                    logos = competitor["team"].get("logos") or competitor["team"].get("logo")
                    if isinstance(logos, str):
                        return logos
                    if not isinstance(logos, list) or not logos:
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

                    best = min(logos, key=_score)
                    return best.get("href")

                home_abbr = home["team"]["abbreviation"]
                away_abbr = away["team"]["abbreviation"]
                home_is_favorite = home_abbr.upper() in favorites
                away_is_favorite = away_abbr.upper() in favorites
                is_favorite = home_is_favorite or away_is_favorite

                # AP Top 25 rank, if any - used to annotate the team name
                # and to sort ranked games ahead of unranked ones.
                home_rank = get_team_rank(cfg["sport"], espn_league, home_abbr)
                away_rank = get_team_rank(cfg["sport"], espn_league, away_abbr)

                # Brand colors, used as the row background in the
                # box-score table for completed games.
                home_color = get_team_color(cfg["sport"], espn_league, home_abbr)
                away_color = get_team_color(cfg["sport"], espn_league, away_abbr)
                home_secondary_color = get_team_secondary_color(cfg["sport"], espn_league, home_abbr)
                away_secondary_color = get_team_secondary_color(cfg["sport"], espn_league, away_abbr)

                # Quarter/period-by-quarter scoring, when ESPN provides it -
                # used to show a box-score breakdown for completed games.
                def _linescores(competitor):
                    return [
                        int(ls["value"]) for ls in competitor.get("linescores", [])
                        if "value" in ls and ls["value"] is not None
                    ]

                games.append({
                    "game_id": event.get("id"),
                    "home": home_abbr,
                    "home_score": int(home.get("score", 0) or 0),
                    "home_logo": _logo(home),
                    "home_rank": home_rank,
                    "home_color": home_color,
                    "home_secondary_color": home_secondary_color,
                    "home_linescores": _linescores(home),
                    "away": away_abbr,
                    "away_score": int(away.get("score", 0) or 0),
                    "away_logo": _logo(away),
                    "away_rank": away_rank,
                    "away_color": away_color,
                    "away_secondary_color": away_secondary_color,
                    "away_linescores": _linescores(away),
                    "status": status,
                    "spread": spread,
                    "is_pregame": is_pregame,
                    "home_record": home_record,
                    "away_record": away_record,
                    "completed": completed,
                    "last_play": last_play,
                    "home_has_ball": home_has_ball,
                    "away_has_ball": away_has_ball,
                    "favorite": is_favorite,
                    "home_favorite": home_is_favorite,
                    "away_favorite": away_is_favorite,
                })

            # Favorites first, then other ranked (Top 25) teams - best rank
            # first - then everyone else. Preserves original relative
            # order within each of those three groups.
            def _sort_key(g):
                if g["favorite"]:
                    return (0, 0)
                ranks = [r for r in (g.get("home_rank"), g.get("away_rank")) if r]
                if ranks:
                    return (1, min(ranks))
                return (2, 0)

            games.sort(key=_sort_key)

            if favorites_only:
                kept = []
                for g in games:
                    if not g["favorite"]:
                        continue
                    ident = (cfg["sport"], espn_league, g.get("game_id"))
                    if ident in seen_favorite_games:
                        continue
                    seen_favorite_games.add(ident)
                    kept.append(g)
                games = kept
                if not games:
                    continue

            results.append({
                "name": cfg["name"], "league_key": cfg["league"],
                "league_logo": league_logo, "games": games,
            })
        except Exception as exc:  # noqa: BLE001
            print(f"[live_scores] failed to fetch {cfg['name']}: {exc}")
            results.append({
                "name": cfg["name"], "league_key": cfg["league"],
                "league_logo": None, "games": [], "error": True,
            })

    return results


def get_racing_leaderboard(league_filter=None, top_n=10):
    """
    Returns a list of racing-series dicts:
    {
        "name": "NASCAR",
        "league_key": "nascar-premier",
        "type": "race",
        "race_name": "Coca-Cola 600",
        "race_status": "Lap 234/400" or "Final",
        "leaderboard": [
            {"position": 1, "driver": "Kyle Larson", "favorite": False},
            ...
        ]
    }

    ESPN's racing schema is less consistently documented than the
    team-sport endpoints, so this uses several fallback field names per
    driver and skips anything it can't parse rather than crashing the
    whole poll - if positions or names look wrong once you see this live,
    that's the place to adjust.

    If `league_filter` is given, only that one racing series is fetched.
    """
    leagues_to_fetch = RACING_LEAGUES
    if league_filter:
        leagues_to_fetch = [cfg for cfg in RACING_LEAGUES if cfg["league"] == league_filter]

    results = []
    for cfg in leagues_to_fetch:
        url = BASE_URL.format(sport=cfg["sport"], league=cfg["league"])
        try:
            resp = requests.get(url, timeout=8)
            resp.raise_for_status()
            payload = resp.json()

            events = payload.get("events", [])
            if not events:
                results.append({
                    "name": cfg["name"], "league_key": cfg["league"], "type": "race",
                    "race_name": None, "race_status": "No race scheduled", "leaderboard": [],
                })
                continue

            # Most recent/current race - ESPN typically lists the active
            # or most recent event first.
            event = events[0]
            competition = event["competitions"][0]
            status = competition["status"]["type"].get("shortDetail", "")
            competitors = competition.get("competitors", [])

            drivers = []
            for c in competitors:
                # Field name varies: some racing responses nest the driver
                # under "athlete", others under "team" (car/driver combo).
                name = (
                    (c.get("athlete") or {}).get("displayName")
                    or (c.get("team") or {}).get("displayName")
                    or c.get("displayName")
                )
                if not name:
                    continue
                position = c.get("order") or c.get("rank")
                drivers.append({
                    "position": position,
                    "driver": name,
                })

            drivers = [d for d in drivers if d["position"] is not None]
            drivers.sort(key=lambda d: d["position"])
            drivers = drivers[:top_n]

            results.append({
                "name": cfg["name"],
                "league_key": cfg["league"],
                "type": "race",
                "race_name": event.get("name"),
                "race_status": status,
                "leaderboard": drivers,
            })
        except Exception as exc:  # noqa: BLE001
            print(f"[live_scores] failed to fetch {cfg['name']}: {exc}")
            results.append({
                "name": cfg["name"], "league_key": cfg["league"], "type": "race",
                "race_name": None, "race_status": "", "leaderboard": [], "error": True,
            })

    return results


def get_rankings(league_filter=None, top_n=25):
    """
    Returns a list of ranking-poll dicts:
    {
        "name": "AP Top 25 (CFB)",
        "league_key": "college-football",
        "type": "rankings",
        "poll_name": "AP Top 25",
        "leaderboard": [
            {"position": 1, "driver": "Ohio State (12-0)"},
            ...
        ]
    }
    ESPN's rankings endpoint returns several polls (AP, Coaches, etc.) -
    this uses the first one returned, which is typically the AP poll.

    If `league_filter` is given, only that one poll is fetched.
    """
    leagues_to_fetch = RANKINGS_LEAGUES
    if league_filter:
        leagues_to_fetch = [cfg for cfg in RANKINGS_LEAGUES if cfg["league"] == league_filter]

    results = []
    for cfg in leagues_to_fetch:
        espn_league = cfg.get("url_league", cfg["league"])
        url = f"https://site.api.espn.com/apis/site/v2/sports/{cfg['sport']}/{espn_league}/rankings"
        try:
            resp = requests.get(url, timeout=8)
            resp.raise_for_status()
            payload = resp.json()

            polls = payload.get("rankings", [])
            if not polls:
                results.append({
                    "name": cfg["name"], "league_key": cfg["league"], "type": "rankings",
                    "poll_name": None, "leaderboard": [],
                })
                continue

            poll = polls[0]
            entries = []
            for rank_entry in poll.get("ranks", [])[:top_n]:
                team = rank_entry.get("team", {})
                name = team.get("displayName") or team.get("name")
                if not name:
                    continue
                record = rank_entry.get("recordSummary")
                label = f"{name} ({record})" if record else name
                entries.append({
                    "position": rank_entry.get("current"),
                    "driver": label,  # reusing build_race_strip's field name
                })

            results.append({
                "name": cfg["name"],
                "league_key": cfg["league"],
                "type": "rankings",
                "poll_name": poll.get("name"),
                "leaderboard": entries,
            })
        except Exception as exc:  # noqa: BLE001
            print(f"[live_scores] failed to fetch {cfg['name']}: {exc}")
            results.append({
                "name": cfg["name"], "league_key": cfg["league"], "type": "rankings",
                "poll_name": None, "leaderboard": [], "error": True,
            })

    return results
