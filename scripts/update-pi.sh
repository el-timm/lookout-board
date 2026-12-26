#!/bin/bash
# Bring this board up to date by hand, the way the board does it itself
# (board/updater.py): fetch, fast-forward only, requirements if they changed,
# prove the code imports, then restart the service. For a Pi whose updates are
# set to off, or when the board is down.
set -euo pipefail
cd "$(dirname "$0")/.."
if ! git rev-parse --is-inside-work-tree >/dev/null 2>&1 || ! git remote get-url origin >/dev/null 2>&1; then
  echo "Not a clone with a remote: copy the new files here, then restart the service by hand." >&2
  exit 1
fi
branch="$(git rev-parse --abbrev-ref --symbolic-full-name '@{u}' 2>/dev/null | sed 's|^origin/||')"
branch="${branch:-main}"
if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  echo "This checkout has local changes; commit or discard them first." >&2
  git status --short --untracked-files=no >&2
  exit 1
fi
prev="$(git rev-parse HEAD)"
git fetch --quiet origin "$branch"
behind="$(git rev-list --count "HEAD..origin/$branch")"
if [ "$behind" = 0 ]; then
  echo "Up to date at $(git rev-parse --short HEAD)."
else
  echo "$behind change(s) on origin/$branch:"
  git log --format='  %h %s' "HEAD..origin/$branch"
  git merge --ff-only "origin/$branch"
  if git diff --name-only "$prev" HEAD | grep -qx requirements.txt; then
    .venv/bin/pip install -q -r requirements.txt
  fi
  if ! .venv/bin/python -m compileall -q board || ! .venv/bin/python -c "import board.main, board.render.web, board.render.admin"; then
    echo "The new code does not import; going back to $prev" >&2
    git reset --hard "$prev"
    exit 1
  fi
  if git diff --name-only "$prev" HEAD | grep -qE '^(deploy/|scripts/install-pi\.sh)'; then
    echo "The install script changed: run scripts/install-pi.sh once after this."
  fi
fi
if command -v systemctl >/dev/null && systemctl list-unit-files lookout-board.service >/dev/null 2>&1; then
  sudo systemctl restart lookout-board
elif [ "$(uname -s)" = Darwin ]; then
  launchctl kickstart -k "gui/$(id -u)/net.lookout.board"
fi
sleep 4
code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 http://localhost:8080/admin || true)"
echo "running $(git rev-parse --short HEAD); settings page answers: ${code:-no}"
