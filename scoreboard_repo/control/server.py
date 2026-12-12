"""
Lightweight, touch-friendly web control panel for picking the scoreboard's
display mode, and for picking favorite teams per league. Runs alongside
main.py (started automatically) and is meant to be opened from any phone,
tablet, or dedicated touchscreen's browser on the same network - no
screen wired to the Pi itself required.

Find the Pi's address with `hostname -I` on the Pi, then visit:
    http://<that-address>:5000
from any device on the same WiFi.
"""

from flask import Flask, jsonify, make_response, redirect, render_template_string, request

import time
import config as _cfg

LIVE_TICKER_LEAGUES = getattr(_cfg, "LIVE_TICKER_LEAGUES", [])
RACING_LEAGUES = getattr(_cfg, "RACING_LEAGUES", [])
RANKINGS_LEAGUES = getattr(_cfg, "RANKINGS_LEAGUES", [])
from control.state import read_mode, write_mode, FANTASY_LEAGUES
from control import custom
from control import single_game
from control import wifi
from sources import single_game as single_game_source
from sources.yahoo import is_authorized as yahoo_is_authorized
from control.favorites import get_favorites, add_favorite, remove_favorite
from sources.team_logos import get_team_choices

from control import ui
from updater import updater as upd
from control import setup as board_setup
from control.ui import SETUP_PAGE, SETUP_DONE_PAGE, PAGE, CUSTOM_PAGE, FAVORITES_PAGE, GAME_PAGE, WIFI_PAGE, UPDATE_PAGE

app = Flask(__name__)
ui.install(app)
app.config["MAX_CONTENT_LENGTH"] = custom.MAX_UPLOAD_BYTES + 64 * 1024  # uploads capped (+ form overhead)

# One selectable button per configured league (NFL, NBA, MLB, NCAAF, etc.),
# built straight from config.LIVE_TICKER_LEAGUES so this stays in sync
# automatically if you add/remove leagues there.
LEAGUE_BUTTONS = [
    {"key": cfg["league"], "label": cfg["name"]} for cfg in LIVE_TICKER_LEAGUES
]
RACING_BUTTONS = [
    {"key": cfg["league"], "label": cfg["name"]} for cfg in RACING_LEAGUES
]
RANKINGS_BUTTONS = [
    {"key": cfg["league"], "label": cfg["name"]} for cfg in RANKINGS_LEAGUES
]

# Favorites are stored per REAL ESPN league (sport + league slug), not per
# button - several buttons (e.g. NCAAF and each conference-filtered view)
# share the same underlying team data and should share the same
# favorites list rather than each keeping a separate one. Deduped by
# (sport, real ESPN league slug); config.py's ordering puts each
# league's plain/main entry before its conference-filtered variants, so
# the first entry seen naturally gets used as that league's display
# label here.
FAVORITES_LEAGUES = []
_seen_leagues = set()
for cfg in LIVE_TICKER_LEAGUES:
    espn_league = cfg.get("url_league", cfg["league"])
    dedup_key = (cfg["sport"], espn_league)
    if dedup_key in _seen_leagues:
        continue
    _seen_leagues.add(dedup_key)
    FAVORITES_LEAGUES.append({"sport": cfg["sport"], "league": espn_league, "label": cfg["name"]})

def _fantasy_buttons():
    """One button per configured fantasy league; Yahoo ones are flagged
    until the league has a saved token (so a board waiting on Yahoo's
    app approval still shows ESPN normally and explains why Yahoo is blank)."""
    buttons = []
    for lg in FANTASY_LEAGUES:
        connected = yahoo_is_authorized(lg["cfg"]) if lg["source"] == "yahoo" else True
        buttons.append({"key": lg["key"], "label": lg["label"], "connected": connected})
    return buttons







def _mode_label(mode):
    fixed = {"auto": "Auto", "favorites": "My teams only", "sports": "All sports",
             "fantasy": "Fantasy football", "off": "Off", "custom": "Your message", "game": "One game"}
    if mode in fixed:
        return fixed[mode]
    for group in (LEAGUE_BUTTONS, RACING_BUTTONS, RANKINGS_BUTTONS, _fantasy_buttons()):
        for b in group:
            if b["key"] == mode:
                return b["label"]
    return str(mode)


@app.route("/setup", methods=["GET", "POST"])
def setup_page():
    first = not board_setup.is_done()
    msg = None
    if request.method == "POST":
        try:
            board_setup.apply(request.form.get("panels", 1), request.form.get("brightness", "normal"),
                              request.form.get("timezone", "America/Chicago"))
            board_setup.restart_service_soon()
            return _no_cache(make_response(render_template_string(SETUP_DONE_PAGE)))
        except Exception as exc:  # noqa: BLE001
            msg = f"Couldn't save that: {exc}"
    return _no_cache(make_response(render_template_string(
        SETUP_PAGE, first=first, msg=msg, cur=board_setup.current_settings(), zones=board_setup.TIMEZONES)))


@app.route("/")
def index():
    if not board_setup.is_done():
        return redirect("/setup")
    current = read_mode()
    resp = make_response(render_template_string(
        PAGE, current=current, current_label=_mode_label(current), league_buttons=LEAGUE_BUTTONS,
        racing_buttons=RACING_BUTTONS, rankings_buttons=RANKINGS_BUTTONS,
        fantasy_buttons=_fantasy_buttons(),
        sw_version=upd.installed_version(), sw_update=bool(upd.get_state().get("available")),
    ))
    # Prevent mobile browsers from serving a cached copy of this page,
    # which was causing the displayed selection to lag a tap behind.
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    return resp


def _ago(ts):
    secs = max(0, int(time.time() - ts))
    if secs < 90:
        return "just now"
    if secs < 5400:
        return f"{secs // 60} minutes ago"
    if secs < 172800:
        return f"{secs // 3600} hours ago"
    return f"{secs // 86400} days ago"


@app.route("/health")
def health():
    # Reports the version this PROCESS started with - the updater uses it to
    # tell that the restarted program really is the new one.
    return _no_cache(jsonify({"ok": True, "version": upd.RUNNING_VERSION}))


@app.route("/update")
def update_page():
    return _no_cache(make_response(render_template_string(
        UPDATE_PAGE, version=upd.installed_version(), st=upd.get_state(), status=upd.get_status(),
        linked=upd.has_origin(), now=time.time(), ago=_ago)))


@app.route("/update/check", methods=["POST"])
def update_check():
    upd.check()
    return redirect("/update")


@app.route("/update/apply", methods=["POST"])
def update_apply():
    st = upd.get_state()
    if st.get("available"):
        upd.start_apply(st.get("latest"))
    return redirect("/update")


@app.route("/update/settings", methods=["POST"])
def update_settings():
    upd.set_settings(auto=request.form.get("auto") == "1", channel=request.form.get("channel"))
    return redirect("/update")


@app.route("/update/status")
def update_status():
    return _no_cache(jsonify(upd.get_status()))


@app.route("/set_mode", methods=["POST"])
def set_mode():
    requested = (request.json or {}).get("mode", "auto")
    saved = write_mode(requested)
    resp = jsonify({"mode": saved})
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    return resp


def _no_cache(resp):
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    return resp


def _duration_from_form():
    try:
        secs = int(request.form.get("duration", "0"))
    except ValueError:
        secs = 0
    return secs if secs in {v for v in custom.DURATIONS.values() if v} else None


def _activate_custom():
    """Switch the board to custom mode, remembering what to return to."""
    previous = read_mode()
    return_mode = custom.get_return_mode() if previous == "custom" else previous
    return return_mode


@app.route("/custom")
def custom_page():
    from config import DISPLAY_WIDTH, DISPLAY_HEIGHT
    data = custom.get_custom()
    showing = None
    if read_mode() == "custom":
        showing = "picture" if data.get("kind") == "image" else "message"
    return _no_cache(make_response(render_template_string(
        CUSTOM_PAGE, msg=request.args.get("msg", "")[:120], showing=showing,
        last_text=data.get("text", "") if data.get("kind") == "text" else "",
        colors=custom.COLORS, durations=custom.DURATIONS, max_len=custom.MAX_TEXT_LEN,
        width=DISPLAY_WIDTH, height=DISPLAY_HEIGHT,
    )))


@app.route("/custom/text", methods=["POST"])
def custom_text():
    return_mode = _activate_custom()
    try:
        custom.set_text(request.form.get("text", ""), request.form.get("color", ""),
                        request.form.get("size", "medium"), _duration_from_form(), return_mode)
    except ValueError as exc:
        return redirect("/custom?msg=" + str(exc).replace(" ", "+"))
    write_mode("custom")
    return redirect("/custom")


@app.route("/custom/image", methods=["POST"])
def custom_image():
    upload = request.files.get("image")
    if not upload or not upload.filename:
        return redirect("/custom?msg=Choose+an+image+first.")
    return_mode = _activate_custom()
    try:
        custom.set_image(upload.read(custom.MAX_UPLOAD_BYTES + 1), request.form.get("fit", "fit"),
                         _duration_from_form(), return_mode)
    except ValueError as exc:
        return redirect("/custom?msg=" + str(exc).replace(" ", "+"))
    write_mode("custom")
    return redirect("/custom")


@app.route("/custom/stop", methods=["POST"])
def custom_stop():
    back = custom.get_return_mode()
    write_mode(back if back != "custom" else "auto")
    custom.clear_expiry()
    return redirect("/")


@app.errorhandler(413)
def too_large(_err):
    return redirect("/custom?msg=That+file+is+too+big+%28limit+8+MB%29.")




@app.route("/game")
def game_page():
    games = single_game_source.list_games()
    grouped = {}
    for g in games:
        grouped.setdefault(g["league_label"], []).append(g)
    return _no_cache(make_response(render_template_string(
        GAME_PAGE, games=games, grouped=list(grouped.items()),
        selected=single_game.get_selection(),
    )))


@app.route("/game/select", methods=["POST"])
def game_select():
    event_id = (request.form.get("event_id") or "").strip()
    sport = (request.form.get("sport") or "").strip()
    league = (request.form.get("league") or "").strip()
    if not (event_id and sport and league):
        return redirect("/game")
    single_game.set_selection(
        sport, league, event_id,
        group_id=(request.form.get("group_id") or "").strip() or None,
        label=request.form.get("label", ""),
        matchup=request.form.get("matchup", ""),
        mode_key=request.form.get("mode_key", ""),
    )
    write_mode("game")
    return redirect("/")


@app.route("/game/stop", methods=["POST"])
def game_stop():
    write_mode("auto")
    return redirect("/")




@app.route("/wifi")
def wifi_page():
    nm = wifi.available()
    return _no_cache(make_response(render_template_string(
        WIFI_PAGE, nm=nm,
        now=wifi.current() if nm else None,
        saved=wifi.saved() if nm else [],
        nets=wifi.scan(rescan=request.args.get("rescan") == "1") if nm else [],
        result=wifi.last_result(), flash=request.args.get("flash", ""),
    )))


@app.route("/wifi/add", methods=["POST"])
def wifi_add():
    ssid = (request.form.get("ssid") or "").strip()
    if ssid == "__other__":
        ssid = (request.form.get("other") or "").strip()
    password = request.form.get("password") or ""
    error = wifi.check_inputs(ssid, password)
    if error:
        return redirect("/wifi?flash=" + error)
    if not wifi.add_network(ssid, password, hidden=bool(request.form.get("hidden"))):
        return redirect("/wifi?flash=Already connecting - give it a minute.")
    return make_response(
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        "<body style='font-family:sans-serif;background:#111;color:#eee;padding:24px;max-width:440px;margin:auto'>"
        "<h2>Connecting...</h2><p>The scoreboard is joining that network. This page will stop working "
        "for a moment - that is expected.</p><p>Give it about a minute, then reconnect your phone to the "
        "same Wi-Fi as the board. If it can't join, it goes back to the previous network and "
        "<b>Wi-Fi</b> will say what happened.</p></body>")


@app.route("/wifi/forget", methods=["POST"])
def wifi_forget():
    ok, msg = wifi.forget((request.form.get("name") or "").strip())
    return redirect("/wifi?flash=" + msg)


@app.route("/wifi/prefer", methods=["POST"])
def wifi_prefer():
    ok, msg = wifi.prefer((request.form.get("name") or "").strip())
    return redirect("/wifi?flash=" + msg)


@app.route("/favorites")
def favorites():
    leagues = []
    for lg in FAVORITES_LEAGUES:
        choices = get_team_choices(lg["sport"], lg["league"])
        names = dict(choices)
        current = get_favorites(lg["league"])
        leagues.append({
            "sport": lg["sport"], "league": lg["league"], "label": lg["label"],
            "choices": choices, "names": names, "current": current,
        })
    resp = make_response(render_template_string(FAVORITES_PAGE, leagues=leagues))
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    return resp


@app.route("/favorites/add", methods=["POST"])
def favorites_add():
    sport = request.form.get("sport", "")
    league = request.form.get("league", "")
    team_name = (request.form.get("team_name") or "").strip()

    # The form shows real team names (friendlier than ESPN abbreviation
    # codes) - look up the matching abbreviation server-side. Anything
    # that doesn't exactly match a real team in this league is ignored
    # rather than stored as garbage.
    choices = get_team_choices(sport, league)
    match = next((abbr for abbr, name in choices if name.lower() == team_name.lower()), None)
    if match:
        add_favorite(league, match)
    return redirect("/favorites")


@app.route("/favorites/remove", methods=["POST"])
def favorites_remove():
    league = request.form.get("league", "")
    abbreviation = request.form.get("abbreviation", "")
    if league and abbreviation:
        remove_favorite(league, abbreviation)
    return redirect("/favorites")


def run_server(host="0.0.0.0", port=5000):
    app.run(host=host, port=port, debug=False, use_reloader=False)


if __name__ == "__main__":
    run_server()
