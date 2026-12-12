"""
Entry point. Run with:
    sudo venv/bin/python3 main.py
(root is required for direct GPIO access on the Pi)

Also starts the touch control panel (control/server.py) in the background -
open http://<pi-ip>:5000 from any phone/tablet on the same network to
switch between Fantasy, Sports, and Auto modes.
"""

import threading

from matrix.display import create_matrix
from matrix.render import render_loop
from poller import ScorePoller
from control.server import run_server


def main():
    poller = ScorePoller()
    poller.start()

    threading.Thread(target=run_server, daemon=True).start()
    # Daily check for new releases (installs only if auto-update is switched on)
    from updater.updater import background_loop
    threading.Thread(target=background_loop, daemon=True).start()

    matrix = create_matrix()

    try:
        render_loop(matrix, poller)
    except KeyboardInterrupt:
        pass
    finally:
        poller.stop()


if __name__ == "__main__":
    main()
