"""
Pulls live matchup scores from an ESPN Fantasy Football league using espn-api.
"""

from espn_api.football import League

from config import ESPN_LEAGUE

_league_cache = None


def _get_league():
    global _league_cache
    if _league_cache is None:
        _league_cache = League(
            league_id=ESPN_LEAGUE["league_id"],
            year=ESPN_LEAGUE["year"],
            espn_s2=ESPN_LEAGUE["espn_s2"] or None,
            swid=ESPN_LEAGUE["swid"] or None,
        )
    return _league_cache


def get_espn_scores():
    """
    Returns a single league dict, same shape as the Yahoo source:
    {
        "name": "League C",
        "matchups": [
            {"home": "Team1", "home_score": 84.2, "away": "Team2", "away_score": 79.5},
            ...
        ]
    }
    """
    try:
        league = _get_league()
        box_scores = league.box_scores()  # current week by default

        matchups = []
        for box in box_scores:
            if not box.home_team or not box.away_team:
                continue  # bye week
            matchups.append({
                "home": box.home_team.team_name,
                "home_score": float(box.home_score),
                "home_logo": getattr(box.home_team, "logo_url", None),
                "away": box.away_team.team_name,
                "away_score": float(box.away_score),
                "away_logo": getattr(box.away_team, "logo_url", None),
            })

        return {"name": ESPN_LEAGUE["name"], "matchups": matchups}
    except Exception as exc:  # noqa: BLE001
        print(f"[espn] failed to fetch {ESPN_LEAGUE['name']}: {exc}")
        return {"name": ESPN_LEAGUE["name"], "matchups": [], "error": True}
