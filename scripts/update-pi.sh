#!/bin/bash
# Bring the board on this Pi up to date: pull the repository, install any
# new Python requirements, restart the service, and show that it answers.
set -euo pipefail
cd "$(dirname "$0")/.."
if git rev-parse --is-inside-work-tree >/dev/null 2>&1 && git remote get-url origin >/dev/null 2>&1; then
  git pull --ff-only
else
  echo "Not a clone with a remote: copy the new files here (rsync from the Mac), then run this again to restart." >&2
fi
.venv/bin/pip install -q -r requirements.txt
sudo systemctl restart lookout-board
sleep 4
systemctl --no-pager --lines=0 status lookout-board | sed -n '1,4p' || true
code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 http://localhost:8080/admin || true)"
echo "settings page answers: ${code:-no}"
tail -n 3 .cache/board.log 2>/dev/null || true
