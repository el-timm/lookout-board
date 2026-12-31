#!/bin/bash
# The board's fallback hotspot, for a board that travels.
#
# When the Pi boots somewhere with no Wi-Fi it knows, it has no screen and no
# keyboard, and nothing can reach it. This script, run by lookout-hotspot.timer
# every two minutes from 90 seconds after boot, raises the board's own network
# instead (the NetworkManager profile "lookout-hotspot", created by
# scripts/install-pi.sh --hotspot NAME PASSWORD). Join it from the tablet and
# the board is at http://10.42.0.1/ (and http://board.local/).
#
# While anyone is on the hotspot it is left alone. Once it has been empty for
# ten minutes the known networks are tried again for 45 seconds, so a board
# that was switched on before the house Wi-Fi came up still joins it, and a
# board brought home joins home at the next boot without any help.
#
#   lookout-hotspot.sh check    what the timer runs
#   lookout-hotspot.sh up       raise the hotspot now
#   lookout-hotspot.sh down     drop it and try the known networks
#   lookout-hotspot.sh status   one line: what wlan0 is doing
set -u
HOTSPOT="${HOTSPOT_CON:-lookout-hotspot}"
IFACE="${WLAN:-wlan0}"
RETRY_AFTER="${RETRY_AFTER:-600}"             # seconds the hotspot stays up with nobody on it
WINDOW="${WINDOW:-45}"                        # seconds the known networks get to connect
STAMP=/run/lookout-hotspot.started

log() { logger -t lookout-hotspot "$*"; echo "$*"; }
active_con() { nmcli -t -f NAME,DEVICE con show --active | awk -F: -v d="$IFACE" '$2 == d {print $1}'; }
dev_state() { nmcli -t -f DEVICE,STATE dev | awk -F: -v d="$IFACE" '$1 == d {print $2}'; }
stations() { iw dev "$IFACE" station dump 2>/dev/null | grep -c '^Station'; }

hotspot_up() {
  log "no known Wi-Fi on $IFACE: raising hotspot $HOTSPOT"
  if nmcli con up "$HOTSPOT" >/dev/null; then date +%s > "$STAMP"; else log "hotspot failed to start"; fi
}

try_known() {
  # Drop the hotspot and give NetworkManager a window to join a network it knows.
  nmcli con down "$HOTSPOT" >/dev/null 2>&1
  rm -f "$STAMP"
  nmcli dev wifi rescan >/dev/null 2>&1 || true
  for _ in $(seq 1 $((WINDOW / 3))); do
    sleep 3
    c=$(active_con)
    if [ -n "$c" ] && [ "$c" != "$HOTSPOT" ]; then log "joined $c"; return 0; fi
  done
  return 1
}

case "${1:-check}" in
  check)
    c=$(active_con)
    # Another link (the Ethernet jack, a USB modem) carrying the default route
    # means the board is reachable already: no hotspot needed, and one that is
    # up with nobody on it comes down so the radio is free to join a network.
    if ip route show default 2>/dev/null | grep -qv "dev $IFACE"; then
      if [ "$c" = "$HOTSPOT" ] && [ "$(stations)" -eq 0 ]; then log "wired link up and nobody on the hotspot: dropping it"; nmcli con down "$HOTSPOT" >/dev/null 2>&1; rm -f "$STAMP"; fi
      exit 0
    fi
    if [ -z "$c" ]; then
      case "$(dev_state)" in
        connecting*|prepare*|config*|"ip-config"*|"need-auth"*) exit 0 ;;   # still trying a known network
      esac
      hotspot_up
    elif [ "$c" = "$HOTSPOT" ]; then
      [ "$(stations)" -gt 0 ] && exit 0                                     # someone is on it: leave it be
      started=$(cat "$STAMP" 2>/dev/null || echo 0)
      if [ $(( $(date +%s) - started )) -ge "$RETRY_AFTER" ]; then
        try_known || hotspot_up
      fi
    fi
    ;;
  up) hotspot_up ;;
  down) try_known || log "no known network answered; the hotspot stays down until the next check" ;;
  status)
    c=$(active_con)
    if [ "$c" = "$HOTSPOT" ]; then echo "hotspot $HOTSPOT up, $(stations) device(s) on it, since $(date -d "@$(cat "$STAMP" 2>/dev/null || echo 0)" +%H:%M)"
    elif [ -n "$c" ]; then echo "on $c, $(nmcli -t -f IP4.ADDRESS dev show "$IFACE" | head -1 | cut -d: -f2)"
    else echo "$IFACE: $(dev_state)"; fi
    ;;
  *) echo "usage: $0 check|up|down|status" >&2; exit 2 ;;
esac
