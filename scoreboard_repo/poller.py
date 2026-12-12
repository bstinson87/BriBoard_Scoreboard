"""
Background poller: runs on its own thread, refreshes score data on an
interval, detects score changes (for alerts), and decides whether we're
in "fantasy season" or "offseason ticker" mode.
"""

import threading
import time
from datetime import date

from config import (
    POLL_INTERVAL_SECONDS,
    FANTASY_SEASON_START_MONTH_DAY,
    FANTASY_SEASON_END_MONTH_DAY,
)
import config as _config_early
ALERT_ALL_GAMES_LEAGUES = getattr(_config_early, "ALERT_ALL_GAMES_LEAGUES", [])
from sources.yahoo import get_yahoo_scores
try:
    from sources.espn import get_espn_scores
except ImportError:  # espn_api not installed / no ESPN fantasy on this board
    def get_espn_scores():
        return {"name": "ESPN", "matchups": [], "error": True}
from sources.live_scores import get_live_scores, get_racing_leaderboard, get_rankings
from control.state import read_mode, write_mode, LEAGUE_KEYS, RACING_KEYS, RANKINGS_KEYS, FANTASY_LEAGUE_KEYS

# How long a favorite team's score has to stay unchanged before its alert
# actually fires - lets a touchdown's PAT/2-point attempt (usually
# resolved within well under a minute) land in the SAME alert instead of
# firing two separate scrolling alerts seconds apart for the same score.
SCORE_ALERT_DEBOUNCE_SECONDS = 45

# Single-game mode: poll much faster (you're watching one game, and it's one
# request) and use a shorter debounce so a score doesn't show up 45s late.
# Both can be overridden from config.py without touching this file.
import config as _config
GAME_POLL_SECONDS = getattr(_config, "SINGLE_GAME_POLL_SECONDS", 5)
GAME_IDLE_POLL_SECONDS = 30   # pregame / final: nothing is changing second by second
GAME_ALERT_DEBOUNCE_SECONDS = getattr(_config, "SINGLE_GAME_ALERT_DEBOUNCE_SECONDS", 20)
# How long the final score stays up before the board returns to that game's league.
# Sports whose single-game screen already shows scoring itself (green score +
# "+3" pop-up), so the full-screen scrolling score alert is skipped there.
GAME_NO_SCROLL_SPORTS = tuple(getattr(_config, "SINGLE_GAME_NO_SCROLL_SPORTS", ("basketball", "volleyball")))
GAME_RETURN_SECONDS = getattr(_config, "SINGLE_GAME_RETURN_SECONDS", 120)


def _in_fantasy_season(today: date) -> bool:
    start_m, start_d = FANTASY_SEASON_START_MONTH_DAY
    end_m, end_d = FANTASY_SEASON_END_MONTH_DAY
    start = date(today.year, start_m, start_d)
    # season wraps across new year (Sep -> Jan), handle that
    end = date(today.year if end_m >= start_m else today.year + 1, end_m, end_d)
    if start <= today:
        return today <= end or today <= date(today.year + 1, end_m, end_d)
    return False


def _resolve_mode():
    """
    Manual override from the touch control panel wins when set; otherwise
    fall back to the automatic season-based switch. Returns
    (mode, league_filter) - league_filter is None unless a single specific
    league was picked on the touch panel.
    """
    override = read_mode()
    if override == "fantasy":
        return "fantasy", None  # all fantasy leagues, rotating
    if override in FANTASY_LEAGUE_KEYS:
        return "fantasy", override  # just this one fantasy league
    if override == "off":
        return "off", None
    if override == "custom":
        # league_filter doubles as a "content version" here, so the renderer
        # notices new custom content immediately even though the mode is
        # unchanged.
        from control.custom import version
        return "custom", version()
    if override == "game":
        # Like custom: league_filter is a version string (which game), so
        # picking a different game is seen as a change.
        from control.single_game import version as game_version
        return "game", game_version()
    if override == "sports":
        return "offseason", None  # all configured leagues
    if override == "favorites":
        return "offseason", "favorites"  # only games with a favorite team
    if override in LEAGUE_KEYS:
        return "offseason", override  # just this one league
    if override in RACING_KEYS:
        return "offseason", override  # just this one racing series
    if override in RANKINGS_KEYS:
        return "offseason", override  # just this one rankings poll
    auto_mode = "fantasy" if _in_fantasy_season(date.today()) else "offseason"
    return auto_mode, None


class ScorePoller:
    """
    Thread-safe holder of the latest scores, plus a queue of "alert" events
    generated when a matchup's score changes between polls.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self.mode, self.league_filter = _resolve_mode()
        self.leagues = []          # fantasy mode: list of league dicts
        self.live_leagues = []     # offseason mode: list of league dicts
        self.racing_leagues = []   # offseason mode: list of racing-series leaderboard dicts
        self.rankings_leagues = [] # offseason mode: list of Top 25 ranking-poll dicts
        self.game = None           # game mode: latest state of the one followed game
        self.loaded_identity = None  # (mode, league_filter) of the last completed poll
        self.favorites_note = None # favorites mode: None, "nogames" or "nofavorites" when there's nothing to show
        self._game_done_at = {}    # game_id -> when we first saw it final (for auto-return)
        self.alerts = []           # queue of pending alert events for the renderer
        self._prev_scores = {}     # key -> last known score, for diffing
        self._prev_completed = {}  # game_id -> last known completed bool, for final-score alerts
        self._pending_score_alerts = {}  # key -> {alert dict, "last_change_time"} - debounced
        self._stop_event = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop_event.set()
        self._thread.join(timeout=5)

    def get_snapshot(self):
        with self._lock:
            return {
                "mode": self.mode,
                "league_filter": self.league_filter,
                "leagues": list(self.leagues),
                "live_leagues": list(self.live_leagues),
                "racing_leagues": list(self.racing_leagues),
                "rankings_leagues": list(self.rankings_leagues),
                "game": self.game,
                "favorites_note": self.favorites_note,
                "loaded": self.loaded_identity == (self.mode, self.league_filter),
            }

    def pop_alerts(self):
        with self._lock:
            alerts, self.alerts = self.alerts, []
            return alerts

    def _run(self):
        seconds_until_next_poll = 0
        last_mode = None
        last_filter = None
        while not self._stop_event.is_set():
            self.mode, self.league_filter = _resolve_mode()
            mode_just_changed = (self.mode, self.league_filter) != (last_mode, last_filter)
            last_mode, last_filter = self.mode, self.league_filter

            if mode_just_changed:
                # Clear out whatever the previous selection was showing
                # immediately, rather than leaving stale data on screen
                # while the fresh fetch for the new selection is still in
                # flight - otherwise the renderer keeps showing the old
                # league/mode's content until the new poll completes,
                # which looks like taps are lagging a step behind.
                with self._lock:
                    self.leagues = []
                    self.live_leagues = []
                    self.racing_leagues = []
                    self.rankings_leagues = []
                    self.game = None
                    self._game_done_at.clear()
                    # Drop any alerts still queued from the previous
                    # selection - otherwise switching leagues replays a
                    # backlog of old score updates before the new league
                    # ever shows.
                    self.alerts = []
                # Forget the old score baselines too. Without this, the
                # first poll of a league you haven't looked at in a while
                # compares against stale scores and fires an "alert" for
                # every game that changed in the meantime. With no
                # baseline, that first poll just records the current
                # scores and alerts resume from the next change.
                self._pending_score_alerts.clear()
                self._prev_scores.clear()
                self._prev_completed.clear()

            if seconds_until_next_poll <= 0 or mode_just_changed:
                if self.mode in ("off", "custom"):
                    pass  # nothing to poll while the display is off or showing custom content
                else:
                    try:
                        if self.mode == "fantasy":
                            self._poll_fantasy()
                        elif self.mode == "game":
                            self._poll_game()
                        else:
                            self._poll_offseason()
                    except Exception as exc:  # noqa: BLE001 - poller must never die
                        print(f"[poller] error: {exc}")
                    self.loaded_identity = (self.mode, self.league_filter)
                if self.mode == "game":
                    live = bool(self.game and self.game.get("state") == "in")
                    seconds_until_next_poll = GAME_POLL_SECONDS if live or self.game is None else GAME_IDLE_POLL_SECONDS
                else:
                    seconds_until_next_poll = POLL_INTERVAL_SECONDS

            # Flush any debounced score alerts that have gone quiet long
            # enough - checked every second, independent of the poll
            # cycle, so an alert doesn't sit around any longer than
            # necessary after its debounce window actually elapses.
            self._flush_settled_score_alerts()

            # Check the mode override every second (cheap - a local file
            # read) so a tap on the touch panel takes effect almost
            # immediately, without hitting the Yahoo/ESPN/live-scores APIs
            # any more often than POLL_INTERVAL_SECONDS.
            self._stop_event.wait(1)
            seconds_until_next_poll -= 1

    def _flush_settled_score_alerts(self):
        now = time.time()
        settled_keys = [
            key for key, entry in self._pending_score_alerts.items()
            if now - entry["last_change_time"] >= entry.get("debounce", SCORE_ALERT_DEBOUNCE_SECONDS)
        ]
        if not settled_keys:
            return
        with self._lock:
            for key in settled_keys:
                self.alerts.append(self._pending_score_alerts.pop(key)["alert"])

    def _poll_game(self):
        """Single-game mode: refresh the one followed game and raise the
        same score / final alerts the ticker uses."""
        from control.single_game import get_selection
        from sources.single_game import get_game

        sel = get_selection()
        if sel is None:
            with self._lock:
                self.game = None
            return

        game = get_game(sel)
        if game is None:
            return  # network blip or game dropped off the feed - keep the last good state on screen

        now = time.time()
        gid = game["event_id"]
        for side, opp in (("home", "away"), ("away", "home")):
            key = f"game:{gid}:{side}"
            new_score = game[side]["score"]
            old_score = self._prev_scores.get(key)
            if (old_score is not None and new_score != old_score
                    and game.get("sport") not in GAME_NO_SCROLL_SPORTS):
                pending = self._pending_score_alerts.get(key)
                original_old = pending["alert"]["old_score"] if pending else old_score
                self._pending_score_alerts[key] = {
                    "alert": {
                        "league": game["league_label"],
                        "team": game[side]["abbr"],
                        "logo": game[side]["logo"],
                        "old_score": original_old,
                        "new_score": new_score,
                        "delta": round(new_score - original_old, 2),
                        "opponent": game[opp]["abbr"],
                        "opponent_score": game[opp]["score"],
                        "opponent_logo": game[opp]["logo"],
                        "is_live": True,
                        "last_play": game.get("last_play"),
                    },
                    "last_change_time": now,
                    "debounce": GAME_ALERT_DEBOUNCE_SECONDS,
                }
            self._prev_scores[key] = new_score

        was_completed = self._prev_completed.get(gid)
        if was_completed is False and game["completed"]:
            with self._lock:
                self.alerts.append({
                    "type": "final",
                    "league": game["league_label"],
                    "home": game["home"]["abbr"],
                    "home_score": game["home"]["score"],
                    "home_logo": game["home"]["logo"],
                    "away": game["away"]["abbr"],
                    "away_score": game["away"]["score"],
                    "away_logo": game["away"]["logo"],
                })
        self._prev_completed[gid] = game["completed"]

        with self._lock:
            self.game = game

        # Once the game is over, leave the final score up for a bit (the
        # final alert plays first), then hand the board back to the league
        # the game was picked from - or auto mode if that's unknown.
        if game["completed"]:
            done_at = self._game_done_at.setdefault(gid, now)
            if now - done_at >= GAME_RETURN_SECONDS:
                self._return_from_game(sel)
        else:
            self._game_done_at.pop(gid, None)

    def _return_from_game(self, sel):
        target = sel.get("mode_key")
        if target not in LEAGUE_KEYS:
            # Older selection / unknown button: match on the ESPN league slug
            # (prefer the plain league over a conference-filtered view).
            from config import LIVE_TICKER_LEAGUES
            matches = [c for c in LIVE_TICKER_LEAGUES
                       if c.get("url_league", c["league"]) == sel.get("league")]
            matches.sort(key=lambda c: bool(c.get("group_id")))
            target = matches[0]["league"] if matches else "auto"
        print(f"[game] final - returning to {target}")
        write_mode(target)

    def _poll_fantasy(self):
        # league_filter is a fantasy league key when one specific league
        # was picked on the touch panel, otherwise None (show all).
        fantasy_filter = self.league_filter if self.league_filter in FANTASY_LEAGUE_KEYS else None
        leagues = []
        if fantasy_filter is None or fantasy_filter.startswith("fantasy:yahoo:"):
            leagues.extend(get_yahoo_scores(league_key=fantasy_filter))
        if fantasy_filter is None or fantasy_filter == "fantasy:espn":
            leagues.append(get_espn_scores())

        new_alerts = []
        for league in leagues:
            for m in league.get("matchups", []):
                for side, opp in (("home", "away"), ("away", "home")):
                    key = f"{league['name']}:{m[side]}"
                    new_score = m[f"{side}_score"]
                    old_score = self._prev_scores.get(key)
                    if old_score is not None and new_score != old_score:
                        new_alerts.append({
                            "league": league["name"],
                            "team": m[side],
                            "logo": m.get(f"{side}_logo"),
                            "old_score": old_score,
                            "new_score": new_score,
                            "delta": round(new_score - old_score, 2),
                            "opponent": m[opp],
                            "opponent_score": m[f"{opp}_score"],
                            "opponent_logo": m.get(f"{opp}_logo"),
                        })
                    self._prev_scores[key] = new_score

        with self._lock:
            self.leagues = leagues
            self.alerts.extend(new_alerts)

    def _poll_offseason(self):
        # A league_filter matching a regular (two-team) league or a racing
        # series are mutually exclusive selections; None means "show
        # everything configured" for both.
        favorites_only = self.league_filter == "favorites"
        want_regular = self.league_filter is None or self.league_filter in LEAGUE_KEYS or favorites_only
        want_racing = self.league_filter is None or self.league_filter in RACING_KEYS
        want_rankings = self.league_filter is None or self.league_filter in RANKINGS_KEYS

        live_leagues = []
        if want_regular:
            regular_filter = self.league_filter if self.league_filter in LEAGUE_KEYS else None
            live_leagues = get_live_scores(league_filter=regular_filter, favorites_only=favorites_only)

        racing_leagues = []
        if want_racing:
            racing_filter = self.league_filter if self.league_filter in RACING_KEYS else None
            racing_leagues = get_racing_leaderboard(league_filter=racing_filter)

        rankings_leagues = []
        if want_rankings:
            rankings_filter = self.league_filter if self.league_filter in RANKINGS_KEYS else None
            rankings_leagues = get_rankings(league_filter=rankings_filter)

        now = time.time()
        for league in live_leagues:
            alert_all = league.get("league_key") in ALERT_ALL_GAMES_LEAGUES
            for g in league.get("games", []):
                if not (g.get("favorite") or alert_all):
                    continue  # only alert on favorites, unless this league alerts on every game
                for side, opp in (("home", "away"), ("away", "home")):
                    key = f"live:{league['name']}:{g[side]}"
                    new_score = g[f"{side}_score"]
                    old_score = self._prev_scores.get(key)
                    if old_score is not None and new_score != old_score:
                        pending = self._pending_score_alerts.get(key)
                        # Keep the ORIGINAL pre-change score (e.g. before
                        # the touchdown) as old_score even across repeated
                        # updates during the debounce window, so the
                        # eventual alert shows the full jump (touchdown +
                        # PAT/2pt together), not just the last increment.
                        original_old_score = pending["alert"]["old_score"] if pending else old_score
                        alert = {
                            "league": league["name"],
                            "team": g[side],
                            "logo": g.get(f"{side}_logo"),
                            "old_score": original_old_score,
                            "new_score": new_score,
                            "delta": round(new_score - original_old_score, 2),
                            "opponent": g[opp],
                            "opponent_score": g[f"{opp}_score"],
                            "opponent_logo": g.get(f"{opp}_logo"),
                            "is_live": True,
                            "last_play": g.get("last_play"),
                        }
                        self._pending_score_alerts[key] = {"alert": alert, "last_change_time": now}
                    self._prev_scores[key] = new_score

                # Final-score alert: fires once, the moment a game flips
                # from in-progress to completed.
                game_id = g.get("game_id")
                if game_id:
                    was_completed = self._prev_completed.get(game_id)
                    now_completed = g.get("completed", False)
                    if was_completed is False and now_completed:
                        with self._lock:
                            self.alerts.append({
                                "type": "final",
                                "league": league["name"],
                                "home": g["home"],
                                "home_score": g["home_score"],
                                "home_logo": g.get("home_logo"),
                                "away": g["away"],
                                "away_score": g["away_score"],
                                "away_logo": g.get("away_logo"),
                            })
                    self._prev_completed[game_id] = now_completed

        note = None
        if favorites_only and not any(lg.get("games") for lg in live_leagues):
            from control.favorites import get_all_favorites
            picked = any(get_all_favorites().values()) or any(getattr(_config, "FAVORITE_TEAMS", {}).values())
            note = "nogames" if picked else "nofavorites"

        with self._lock:
            self.favorites_note = note
            self.live_leagues = live_leagues
            self.racing_leagues = racing_leagues
            self.rankings_leagues = rankings_leagues
