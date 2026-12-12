"""
One-time Yahoo authorization, run by hand (NOT by the service):

    sudo systemctl stop scoreboard
    cd ~/Scoreboard
    sudo venv/bin/python3 authorize_yahoo.py
    sudo systemctl start scoreboard

For each league in config.YAHOO_LEAGUES that doesn't have a saved token
yet, this prints the Yahoo approval link, asks for the verifier code, and
tests the connection. Leagues that already have a token are skipped, so
it's safe to re-run. Pass --force to redo every league.
"""

import sys

from config import YAHOO_CONSUMER_KEY, YAHOO_LEAGUES
from sources.yahoo import _query_for_league, is_authorized

LINK = ("https://api.login.yahoo.com/oauth2/request_auth?client_id={key}"
        "&redirect_uri=oob&response_type=code&language=en-us")


def main():
    force = "--force" in sys.argv
    if not YAHOO_CONSUMER_KEY:
        print("YAHOO_CONSUMER_KEY is empty in config.py - fill in the key and secret first.")
        return 1

    ok = True
    for cfg in YAHOO_LEAGUES:
        name = cfg["name"]
        if is_authorized(cfg) and not force:
            print(f"[{name}] already authorized - skipping (use --force to redo)")
            continue

        print(f"\n=== {name} (league {cfg['league_id']}) ===")
        print("1) Open this link, sign in, click Agree, and copy the code Yahoo shows:")
        print("   " + LINK.format(key=YAHOO_CONSUMER_KEY))
        print("2) Paste the code below.\n")
        try:
            query = _query_for_league(cfg)
            meta = query.get_league_metadata()
            print(f"[{name}] connected: {meta.name!r}, week {meta.current_week}")
        except Exception as exc:  # noqa: BLE001
            ok = False
            print(f"[{name}] FAILED: {exc}")
            print("   'not authorized' here means Yahoo hasn't approved the app for the "
                  "Fantasy Sports API yet - see the Yahoo app page.")

    print("\nDone." if ok else "\nFinished with errors - leagues that failed stay unauthorized and are skipped by the service.")
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())
