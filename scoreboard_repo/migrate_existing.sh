#!/bin/bash
# One-time switch of an EXISTING install to the update system.
# Your settings are carried over into config_local.py; a full backup is made first.
#
#   git clone https://github.com/Bstinson87/BriBoard_Scoreboard.git ~/scoreboard_src
#   bash ~/scoreboard_src/migrate_existing.sh ~/Scoreboard https://github.com/Bstinson87/BriBoard_Scoreboard.git
set -e
SRC="$(cd "$(dirname "$0")" && pwd)"
TARGET="${1:-$HOME/Scoreboard}"
REPO="${2:-$(git -C "$SRC" remote get-url origin 2>/dev/null)}"
[ -f "$TARGET/main.py" ] || { echo "No scoreboard install at $TARGET (pass its folder as the first argument)."; exit 1; }
[ -n "$REPO" ] || { echo "Pass the repository URL as the second argument."; exit 1; }
[ -d "$TARGET/.git" ] && { echo "$TARGET is already set up for updates."; exit 0; }
PY="$TARGET/venv/bin/python3"; [ -x "$PY" ] || PY=python3
STAMP=$(date +%Y%m%d_%H%M)
BACKUP="$HOME/scoreboard_backup_$STAMP.tar.gz"

echo "== 1/5 Backup -> $BACKUP"
sudo tar czf "$BACKUP" -C "$(dirname "$TARGET")" --exclude=venv --exclude=__pycache__ "$(basename "$TARGET")"
sudo chown "$USER" "$BACKUP"
cp "$TARGET/config.py" "$HOME/scoreboard_old_config_$STAMP.py"

echo "== 2/5 Linking to $REPO"
sudo chown -R "$USER":"$(id -gn)" "$TARGET"      # the service (root) left some files behind
cd "$TARGET"
git init -q
git remote add origin "$REPO"
git fetch -q --tags origin
TAG=$(git ls-remote --tags --refs origin | sed 's|.*refs/tags/||' | grep -E '^v[0-9]+\.[0-9]+\.[0-9]+$' | sort -V | tail -1)
[ -n "$TAG" ] || { echo "No release found in the repository."; exit 1; }
echo "   latest release: $TAG"

echo "== 3/5 Installing $TAG (program files only)"
git checkout -q -f --detach "refs/tags/$TAG"

echo "== 4/5 Carrying your settings into config_local.py"
if [ ! -f config_local.py ]; then
    "$PY" tools/make_local_config.py "$HOME/scoreboard_old_config_$STAMP.py" config.py > config_local.py
fi
"$PY" -m pip install -q -r requirements.txt || true

echo "== 5/5 Checking"
sudo "$PY" check_install.py || {
    echo
    echo "The check found a problem, so the service was NOT restarted (it is still running the old code in memory)."
    echo "To undo everything:  sudo tar xzf $BACKUP -C $(dirname "$TARGET")"
    exit 1
}
sudo mkdir -p /var/lib/scoreboard && sudo touch /var/lib/scoreboard/setup_done   # this board is already set up
sudo systemctl restart scoreboard
echo
echo "Done. Your old config is saved as ~/scoreboard_old_config_$STAMP.py and your settings are in $TARGET/config_local.py."
echo "From now on, update from the web page: Software -> Update now."
