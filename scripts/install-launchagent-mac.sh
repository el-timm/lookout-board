#!/bin/bash
# Run the board as a launchd agent on this Mac, so it starts at login and is
# restarted if it ever dies, the way systemd runs it on the Pi. The agent runs
# scripts/run-mac.sh (caffeinate keeps the Mac awake while the board runs) and
# writes stdout and stderr to .cache/board-launchd.log; the board's own log is
# .cache/board.log as before.
#
#   scripts/install-launchagent-mac.sh            install (or reinstall) and start
#   scripts/install-launchagent-mac.sh remove     stop and remove
#   launchctl kickstart -k gui/$(id -u)/net.lookout.board    restart after a code change
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$(pwd)"
LABEL=net.lookout.board
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
TARGET="gui/$(id -u)/$LABEL"

if [ "${1:-}" = remove ]; then
  launchctl bootout "$TARGET" 2>/dev/null || true
  rm -f "$PLIST"
  echo "removed $LABEL"
  exit 0
fi

mkdir -p "$HOME/Library/LaunchAgents" "$ROOT/.cache"
cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array><string>$ROOT/scripts/run-mac.sh</string></array>
  <key>WorkingDirectory</key><string>$ROOT</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ThrottleInterval</key><integer>10</integer>
  <key>StandardOutPath</key><string>$ROOT/.cache/board-launchd.log</string>
  <key>StandardErrorPath</key><string>$ROOT/.cache/board-launchd.log</string>
  <key>EnvironmentVariables</key>
  <dict><key>PATH</key><string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string></dict>
</dict>
</plist>
EOF

# A board started by hand holds the ports; stop it before launchd starts its own.
pkill -f "[-]m board[.]main" 2>/dev/null || true
sleep 2
launchctl bootout "$TARGET" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
launchctl kickstart "$TARGET"
sleep 3
launchctl print "$TARGET" 2>/dev/null | grep -E "state|pid" | head -3
echo "installed $LABEL; the board runs at login and restarts if it dies."
echo "logs: $ROOT/.cache/board.log (the board) and $ROOT/.cache/board-launchd.log (launchd)"
