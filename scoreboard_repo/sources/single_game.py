"""
Single-game ("Gamecast") mode data. Uses the same public ESPN scoreboard
feed the rest of the board uses - it carries the live clock, period, score,
possession, down & distance and the most recent play for the game, which is
what ESPN's Gamecast header is built from. Polled every few seconds while a
single game is on screen.
"""

import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import requests

from config import LIVE_TICKER_LEAGUES
from sources.espn_urls import fetch_scoreboard
from zoneinfo import ZoneInfo

from sources.team_logos import get_team_logo

try:  # brand colours / AP ranks exist on newer builds; degrade gracefully on older ones
    from sources.team_logos import get_team_color
except ImportError:  # pragma: no cover
    def get_team_color(*_a, **_k):
        return None
try:
    from sources.team_ranks import get_team_rank
except ImportError:  # pragma: no cover
    def get_team_rank(*_a, **_k):
        return None

DISPLAY_TIMEZONE = ZoneInfo(getattr(__import__("config"), "TIMEZONE", "America/Chicago"))
BASE_URL = "https://site.api.espn.com/apis/site/v2/sports/{sport}/{league}/scoreboard"

# One reused HTTPS connection for the every-few-seconds game poll. Without
# it each poll does a fresh TLS handshake, a noticeable CPU spike on a Pi.
_game_session = requests.Session()

_LIST_CACHE = {"time": 0.0, "games": []}
_LIST_CACHE_SECONDS = 30


def _fetch_events(cfg):
    espn_league = cfg.get("url_league", cfg["league"])
    try:
        events = fetch_scoreboard(requests, cfg["sport"], espn_league, cfg.get("group_id")).get("events", [])
    except Exception as exc:  # noqa: BLE001
        print(f"[game] could not list {cfg['name']}: {exc}")
        return []

    out = []
    for event in events:
        try:
            comp = event["competitions"][0]
            home = next(c for c in comp["competitors"] if c["homeAway"] == "home")
            away = next(c for c in comp["competitors"] if c["homeAway"] == "away")
            st = comp["status"]["type"]
            out.append({
                "sport": cfg["sport"],
                "league": espn_league,
                "group_id": cfg.get("group_id"),
                "league_label": cfg["name"],
                "mode_key": cfg["league"],
                "event_id": event["id"],
                "away": away["team"]["abbreviation"],
                "home": home["team"]["abbreviation"],
                "state": st.get("state"),
                "status": _status_text(event, st),
            })
        except Exception:  # noqa: BLE001 - skip a malformed event, keep the rest
            continue
    return out


def _status_text(event, status_type):
    """Short status for the picker list: kickoff time (Central) if the game
    hasn't started, otherwise ESPN's own short status ("3rd 1:40", "Final")."""
    if status_type.get("state") == "pre":
        try:
            dt = datetime.fromisoformat(event["date"].replace("Z", "+00:00")).astimezone(DISPLAY_TIMEZONE)
            return dt.strftime("%a %-I:%M %p")
        except Exception:  # noqa: BLE001
            pass
    return status_type.get("shortDetail", "")


def list_games():
    """Every game on the configured leagues' current scoreboards, for the
    control panel's game picker. Live games first. Cached briefly so
    reloading the picker doesn't hammer ESPN."""
    now = time.time()
    if now - _LIST_CACHE["time"] < _LIST_CACHE_SECONDS and _LIST_CACHE["games"]:
        return _LIST_CACHE["games"]

    with ThreadPoolExecutor(max_workers=6) as pool:
        batches = list(pool.map(_fetch_events, LIVE_TICKER_LEAGUES))

    seen = set()
    games = []
    for batch in batches:
        for g in batch:
            key = (g["sport"], g["league"], g["event_id"])
            if key in seen:
                continue  # same game listed under e.g. a conference-filtered view
            seen.add(key)
            games.append(g)

    order = {"in": 0, "pre": 1, "post": 2}
    games.sort(key=lambda g: order.get(g["state"], 3))
    _LIST_CACHE.update(time=now, games=games)
    return games


def _live_status(sport, league, status):
    """Compact clock text that fits the middle of the panel ("Q3 4:12")."""
    st = status.get("type", {})
    state = st.get("state")
    name = st.get("name", "")
    if state == "post":
        return st.get("shortDetail", "Final")
    if state != "in":
        return st.get("shortDetail", "")
    if name == "STATUS_HALFTIME":
        return "HALF"
    period = status.get("period") or 0
    clock = status.get("displayClock", "")
    if sport == "football" or (sport == "basketball" and league != "mens-college-basketball"):
        # NFL/NBA/WNBA/women's college basketball all play quarters
        label = f"Q{period}" if period <= 4 else "OT"
        return f"{label} {clock}".strip()
    if sport == "basketball":  # men's college basketball plays halves
        label = f"{period}H" if period <= 2 else "OT"
        return f"{label} {clock}".strip()
    if sport == "hockey":
        label = f"P{period}" if period <= 3 else "OT"
        return f"{label} {clock}".strip()
    return st.get("shortDetail", "")  # baseball ("Top 5th"), soccer, etc.


_FOUL_CACHE = {}          # event_id -> (time, result)
_FOUL_CACHE_SECONDS = 12
SUMMARY_URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/summary?event={event}"


def _foul_counts(plays, box_fouls, period):
    """Per-team fouls in the current quarter from the play-by-play, checked
    against ESPN's own game-total foul counts so a wrong guess about how
    ESPN labels plays can never put a wrong number on the board.

    plays: ESPN play list; box_fouls: {team_id: season-of-game total};
    returns {team_id: fouls this quarter} or None if it can't be verified.
    """
    bucket = min(period, 4)   # overtime fouls carry on from the 4th quarter
    techs = {}
    base = []
    for p in plays:
        text = str((p.get("type") or {}).get("text", "")).lower()
        tid = str((p.get("team") or {}).get("id", ""))
        if "foul" not in text or not tid:
            continue
        if "technical" in text:
            techs[tid] = techs.get(tid, 0) + 1
            continue
        base.append((text, tid, (p.get("period") or {}).get("number") or 0))

    for drop_turnover in (False, True):         # does ESPN list an offensive foul twice?
        for box_has_techs in (False, True):     # does ESPN's "fouls" total include technicals?
            rows = [r for r in base if not (drop_turnover and "turnover" in r[0])]
            totals = {}
            for _t, tid, _per in rows:
                totals[tid] = totals.get(tid, 0) + 1
            if all(totals.get(tid, 0) + (techs.get(tid, 0) if box_has_techs else 0) == n
                   for tid, n in box_fouls.items()):
                out = {tid: 0 for tid in box_fouls}
                for _t, tid, per in rows:
                    if min(per, 4) == bucket and tid in out:
                        out[tid] += 1
                return out
    return None


def get_fouls(event_id, home_id, away_id, period, clock_secs):
    """{"home": n, "away": n, "bonus_home": bool, "bonus_away": bool} for the
    current quarter, or None when unavailable/unverifiable. Cached briefly
    (the summary feed is large)."""
    now = time.time()
    hit = _FOUL_CACHE.get(event_id)
    if hit and now - hit[0] < _FOUL_CACHE_SECONDS and hit[2] == period:
        return hit[1]
    result = None
    try:
        summ = _game_session.get(SUMMARY_URL.format(event=event_id), timeout=8).json()
        box = {}
        for t in (summ.get("boxscore") or {}).get("teams", []):
            for st in t.get("statistics") or []:
                if st.get("name") == "fouls":
                    box[str((t.get("team") or {}).get("id"))] = int(float(st.get("displayValue")))
        counts = _foul_counts(summ.get("plays") or [], box, period) if box else None
        if counts is not None and str(home_id) in counts and str(away_id) in counts:
            h, a = counts[str(home_id)], counts[str(away_id)]
            # In the last 2 minutes of a regulation quarter a team with fewer
            # than 4 fouls is treated as having 4 (NBA rule).
            eff = lambda n: max(n, 4) if period <= 4 and clock_secs is not None and clock_secs <= 120 else n
            result = {"home": h, "away": a,
                      "bonus_home": eff(a) >= 4,    # home shoots when AWAY has 4+
                      "bonus_away": eff(h) >= 4}
    except Exception as exc:  # noqa: BLE001
        print(f"[game] fouls unavailable: {exc}")
    _FOUL_CACHE[event_id] = (now, result, period)
    return result


_debug = {"time": 0.0}


def _dump_debug(event, comp):
    """Every 60s during a live basketball game, save the raw per-team stats
    and any extra blocks ESPN sent to ~/.scoreboard_nba_debug.json, so
    team fouls / bonus support can be built from what ESPN really sends."""
    now = time.time()
    if now - _debug["time"] < 60:
        return
    _debug["time"] = now
    try:
        import json, os
        out = {
            "event": event.get("id"),
            "competition_keys": sorted(comp.keys()),
            "situation": comp.get("situation"),
            "status": comp.get("status"),
            "teams": [{"abbr": c["team"]["abbreviation"], "keys": sorted(c.keys()),
                       "statistics": c.get("statistics"), "linescores": c.get("linescores"),
                       "leaders": c.get("leaders")} for c in comp["competitors"]],
        }
        # ESPN's per-game summary is where play-by-play (fouls) would live.
        try:
            url = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/summary?event=" + str(event.get("id"))
            summ = _game_session.get(url, timeout=8).json()
            plays = summ.get("plays") or []
            fouls = [p for p in plays if "foul" in str((p.get("type") or {}).get("text", "")).lower()]
            out["summary_keys"] = sorted(summ.keys())
            out["summary_play_count"] = len(plays)
            out["summary_play_sample"] = plays[-1] if plays else None
            out["summary_foul_count"] = len(fouls)
            out["summary_foul_sample"] = fouls[-1] if fouls else None
            out["summary_team_stats"] = [
                {"team": (t.get("team") or {}).get("abbreviation"),
                 "stats": [{"name": x.get("name"), "value": x.get("displayValue")} for x in (t.get("statistics") or [])]}
                for t in (summ.get("boxscore") or {}).get("teams", [])]
        except Exception as exc:  # noqa: BLE001
            out["summary_error"] = str(exc)
        with open(os.path.expanduser("~/.scoreboard_nba_debug.json"), "w") as f:
            json.dump(out, f, indent=1)
    except Exception:  # noqa: BLE001 - diagnostics only
        pass


def get_game(sel):
    """
    Returns a dict describing the selected game's current state, or None if
    ESPN couldn't be reached or no longer lists the game.
    """
    try:
        events = fetch_scoreboard(_game_session, sel["sport"], sel["league"], sel.get("group_id")).get("events", [])
    except Exception as exc:  # noqa: BLE001
        print(f"[game] fetch failed: {exc}")
        return None

    event = next((e for e in events if str(e.get("id")) == str(sel["event_id"])), None)
    if event is None:
        return None

    comp = event["competitions"][0]
    home = next(c for c in comp["competitors"] if c["homeAway"] == "home")
    away = next(c for c in comp["competitors"] if c["homeAway"] == "away")
    status = comp["status"]
    st = status["type"]
    state = st.get("state")
    sport, league = sel["sport"], sel["league"]
    situation = comp.get("situation") or {}

    def _record(c):
        recs = c.get("records") or []
        return recs[0].get("summary") if recs else None

    def _side(c):
        abbr = c["team"]["abbreviation"]
        return {
            "abbr": abbr,
            "score": int(c.get("score", 0) or 0),
            "logo": get_team_logo(sport, league, abbr),
            "color": get_team_color(sport, league, abbr),
            "rank": get_team_rank(sport, league, abbr),
            "record": _record(c),
            "timeouts": situation.get(f"{c['homeAway']}Timeouts"),
            "has_ball": situation.get("possession") is not None
                        and str(situation.get("possession")) == str(c["team"].get("id")),
        }

    # Baseball's situation block has count/outs instead of down & distance.
    # Best effort - shown only if ESPN includes the fields.
    extra = None
    if situation.get("downDistanceText") or situation.get("shortDownDistanceText"):
        extra = situation.get("shortDownDistanceText") or situation.get("downDistanceText")
    elif situation.get("outs") is not None:
        extra = f"{situation.get('balls', 0)}-{situation.get('strikes', 0)}, {situation['outs']} out"

    home_side, away_side = _side(home), _side(away)
    field = _field_position(situation, home_side, away_side) if sport == "football" and state == "in" else None

    status_text = _live_status(sport, league, status)

    # Volleyball: "score" is sets won; each set's points come from linescores.
    set_scores = None
    if sport == "volleyball":
        def _points(c):
            return [int(x["value"]) for x in c.get("linescores", []) if x.get("value") is not None]
        a_pts, h_pts = _points(away), _points(home)
        n_sets = min(len(a_pts), len(h_pts))
        set_scores = list(zip(a_pts[:n_sets], h_pts[:n_sets]))   # [(away, home), ...]
        if state == "in" and n_sets:
            status_text = f"SET {n_sets}"
    if state == "pre":
        # Kickoff time in Central (ESPN's own text is Eastern), with the
        # date on the second line.
        try:
            dt = datetime.fromisoformat(event["date"].replace("Z", "+00:00")).astimezone(DISPLAY_TIMEZONE)
            status_text = dt.strftime("%-I:%M %p")
            extra = dt.strftime("%-m/%-d")
        except Exception:  # noqa: BLE001 - keep ESPN's text
            pass

    if state == "in" and sport == "basketball":
        _dump_debug(event, comp)

    fouls = None
    if state == "in" and sport == "basketball" and league == "nba":
        fouls = get_fouls(str(event["id"]), home["team"].get("id"), away["team"].get("id"),
                          status.get("period") or 1, (float(status["clock"]) if status.get("clock") is not None else None))

    odds = comp.get("odds") or []
    try:
        start_ts = datetime.fromisoformat(event["date"].replace("Z", "+00:00")).timestamp()
    except Exception:  # noqa: BLE001
        start_ts = None
    network = comp.get("broadcast")
    if not network:
        names = [n for b in (comp.get("broadcasts") or []) for n in (b.get("names") or [])]
        network = names[0] if names else None
    try:
        clock_secs = float(status.get("clock")) if status.get("clock") is not None else None
    except (TypeError, ValueError):
        clock_secs = None
    return {
        "sport": sport,
        "league": league,
        "fouls": fouls,
        "set_scores": set_scores,
        "period": status.get("period") or 0,
        "clock_secs": clock_secs,
        "start_ts": start_ts,
        "network": network,
        "over_under": odds[0].get("overUnder") if odds else None,
        "event_id": str(event["id"]),
        "league_label": sel.get("label") or league.upper(),
        "state": state,                       # "pre" / "in" / "post"
        "completed": bool(st.get("completed", False)),
        "status": status_text,
        "extra": extra,                       # "4th & 7" / "1-2, 2 out"
        "spot": situation.get("possessionText"),   # "DEN 13"
        "red_zone": bool(situation.get("isRedZone")),
        "last_play": (situation.get("lastPlay") or {}).get("text"),
        "spread": odds[0].get("details") if odds else None,
        "home": home_side,
        "away": away_side,
        "field": field,
    }


def _field_position(situation, home, away):
    """
    Where the ball is, as yards from the AWAY end zone (0) to the HOME end
    zone (100), plus where the first-down line is on the same scale and
    which way the offense is driving. Returns None unless we can place it.

    ESPN gives the spot as "DEN 13" (team side + yard line) or just "50".
    The spot's team names the half of the field it's in, which fixes the
    absolute position regardless of which way each team is driving.
    """
    spot = (situation.get("possessionText") or "").strip()
    parts = spot.split()
    try:
        yard = int(parts[-1])
    except (ValueError, IndexError):
        return None
    if not 0 <= yard <= 50:
        return None

    side_team = parts[0].upper() if len(parts) > 1 else None
    if side_team is None:
        pos = 50.0
    elif side_team == home["abbr"].upper():
        pos = 100.0 - yard          # in home territory: close to the home end zone
    elif side_team == away["abbr"].upper():
        pos = float(yard)
    else:
        return None

    drive = None   # +1 = toward the home end zone, -1 = toward the away end zone
    if home["has_ball"]:
        drive = -1
    elif away["has_ball"]:
        drive = 1

    first_down = None
    distance = situation.get("distance")
    if drive is not None and isinstance(distance, (int, float)) and distance > 0:
        first_down = max(0.0, min(100.0, pos + drive * distance))

    return {"pos": pos, "first_down": first_down, "drive": drive}
