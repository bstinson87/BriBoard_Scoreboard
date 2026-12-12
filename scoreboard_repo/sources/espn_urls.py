"""
ESPN scoreboard URLs/fetching shared by the ticker and single-game mode.

For college leagues, ESPN's plain scoreboard lists only its "featured" games,
so most teams never appear. Asking for group 50 (all of Division I) returns
every game. If a league doesn't accept that group (an empty answer), we fall
back to the plain URL so a wrong guess can never blank a league.
"""

BASE_URL = "https://site.api.espn.com/apis/site/v2/sports/{sport}/{league}/scoreboard"

ALL_D1_GROUP = {
    "mens-college-basketball": "50",
    "womens-college-basketball": "50",
    "womens-college-volleyball": "50",
}

# College football has no single "everything" group: 80 = FBS, 81 = FCS.
# Both are fetched and merged so every game shows up, not just featured ones.
MERGED_GROUPS = {"college-football": ["80", "81"]}


def scoreboard_urls(sport, league, group_id=None):
    base = BASE_URL.format(sport=sport, league=league)
    if group_id and not (league in MERGED_GROUPS and group_id == MERGED_GROUPS[league][0]):
        return [f"{base}?groups={group_id}&limit=400"]
    if league in MERGED_GROUPS:
        return [f"{base}?groups={g}&limit=400" for g in MERGED_GROUPS[league]] + [base]
    group = ALL_D1_GROUP.get(league)
    if group:
        return [f"{base}?groups={group}&limit=400", base]
    return [base]


def fetch_scoreboard(http, sport, league, group_id=None, timeout=8):
    """Returns ESPN's scoreboard JSON (a dict). `http` is `requests` or a Session.
    Raises on network errors; returns the last payload (maybe with no events)."""
    merged = MERGED_GROUPS.get(league)
    if merged and group_id in (None, "", merged[0]):
        base = BASE_URL.format(sport=sport, league=league)
        out, seen = None, set()
        for g in merged:
            try:
                resp = http.get(f"{base}?groups={g}&limit=400", timeout=timeout)
                resp.raise_for_status()
                data = resp.json()
            except Exception:
                continue
            events = list(data.get("events") or [])
            if out is None:
                out = data
                out["events"] = []
            for ev in events:
                if ev.get("id") not in seen:
                    seen.add(ev.get("id"))
                    out["events"].append(ev)
        if out and out["events"]:
            return out
        # fall through to the plain URL so a wrong guess can never blank the league
    payload = {}
    for url in scoreboard_urls(sport, league, group_id):
        resp = http.get(url, timeout=timeout)
        resp.raise_for_status()
        payload = resp.json()
        if payload.get("events"):
            return payload
    return payload
