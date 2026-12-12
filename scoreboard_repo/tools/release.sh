#!/bin/bash
# Publish a new version:   tools/release.sh 1.1.0        (stable)
#                          tools/release.sh 1.2.0-beta.1 (beta channel)
# Before running: describe the change under a "## 1.1.0" heading at the top of CHANGELOG.md.
set -e
cd "$(dirname "$0")/.."
V="$1"
[[ "$V" =~ ^[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.]+)?$ ]] || { echo "usage: tools/release.sh 1.2.3 (or 1.2.3-beta.1)"; exit 1; }
grep -q "^## \[\?$V\]\?" CHANGELOG.md || { echo "Add a '## $V' section to CHANGELOG.md first - it is what boards show as 'what's new'."; exit 1; }
git rev-parse "v$V" >/dev/null 2>&1 && { echo "v$V already exists."; exit 1; }

echo "== scanning for secrets (this repository is public)"
if git ls-files -z | xargs -0 grep -nIE "(swid|espn_s2|secret|token|password|consumer_key)[\"']?\s*[=:]\s*[\"'][^\"']{8,}" | grep -v "environ.get\|config_local.py.example\|release.sh"; then
    echo "Possible secret above - fix it before releasing."; exit 1
fi
git ls-files | grep -E "(^|/)config_local\.py$|\.env$" && { echo "A settings file is tracked - remove it."; exit 1; }

echo "$V" > VERSION
git add -A
git commit -m "Release v$V"
git tag "v$V"
git push origin HEAD "v$V"
echo "Released v$V. Boards will offer it within a day (or right away via Software -> Check for updates)."
