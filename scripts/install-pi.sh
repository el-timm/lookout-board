#!/bin/bash
# Install the Lookout board on a Raspberry Pi (Raspberry Pi OS 64-bit,
# Bookworm or Trixie), from a checkout of this repository.
#
#   scripts/install-pi.sh                         the board: packages, venv, config, systemd service
#   scripts/install-pi.sh --radios                also the radio tools: librtlsdr, readsb, traintap, AIS-catcher
#   scripts/install-pi.sh --wifi SSID PASSWORD    also remember a Wi-Fi network the board will meet later (a lake house)
#   scripts/install-pi.sh --hotspot NAME PASSWORD also the fallback hotspot: with no known Wi-Fi, the board raises
#                                                 its own network NAME and lives at http://10.42.0.1/ (docs/PI-SETUP.md 5)
#
# Safe to run again: every step checks what is already there. The service
# runs as the user who ran this script (root is only needed for LED panels;
# edit the unit's User= if and when those are wired).
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$(pwd)"
RUN_AS="${SUDO_USER:-$USER}"
RADIOS=0; WIFI_SSID=""; WIFI_PSK=""; HOTSPOT_SSID=""; HOTSPOT_PSK=""
while [ $# -gt 0 ]; do
  case "$1" in
    --radios) RADIOS=1; shift ;;
    --wifi) WIFI_SSID="${2:?--wifi needs SSID PASSWORD}"; WIFI_PSK="${3:?--wifi needs SSID PASSWORD}"; shift 3 ;;
    --hotspot) HOTSPOT_SSID="${2:?--hotspot needs NAME PASSWORD}"; HOTSPOT_PSK="${3:?--hotspot needs NAME PASSWORD}"; shift 3 ;;
    *) echo "unknown option $1" >&2; exit 2 ;;
  esac
done
say() { printf '\n== %s\n' "$*"; }

if [ "$(uname -s)" != Linux ]; then
  echo "This installs on a Raspberry Pi. On a Mac use scripts/install-launchagent-mac.sh." >&2
  exit 1
fi

say "Packages the board needs"
sudo apt-get update -qq
sudo apt-get install -y -qq git python3-venv python3-dev libjpeg-dev zlib1g-dev libopenjp2-7 curl

say "Python environment"
[ -x .venv/bin/python ] || python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r requirements.txt
.venv/bin/python --version

say "Configuration"
if [ -f config.yaml ]; then
  echo "config.yaml is present; keeping it."
else
  cp config.example.yaml config.yaml
  echo "config.yaml made from the example. Copy the tuned one from the Mac instead if you have it:"
  echo "  scp <your computer>:~/lookout-board/config.yaml $ROOT/config.yaml"
  echo "then set the location on http://$(hostname).local:8080/admin/location."
fi
mkdir -p .cache

say "A journal that survives a reboot"
# Raspberry Pi OS keeps the system journal in memory, so a crash or a power cut
# leaves no record; a directory under /var/log makes journald keep it on the card.
if [ ! -f /etc/systemd/journald.conf.d/lookout.conf ]; then
  # The directory alone (Storage=auto) did not make Trixie's journald keep the
  # log across reboots on our Pi; say persistent outright, then flush /run into it.
  sudo mkdir -p /var/log/journal /etc/systemd/journald.conf.d
  printf '[Journal]\nStorage=persistent\nSystemMaxUse=200M\n' | sudo tee /etc/systemd/journald.conf.d/lookout.conf >/dev/null
  sudo systemctl restart systemd-journald && sudo journalctl --flush
  echo "journal is now kept on disk (journalctl -b -1 shows the previous boot)."
fi

say "Shared memory the receivers write to survives ssh logouts"
# The board runs as an ordinary user with no login session. logind's default
# RemoveIPC=yes deletes every shared-memory file that user owns whenever the
# user's last session ends, so an ssh login and logout as $RUN_AS wiped the
# ADS-B receiver's /dev/shm directory and left readsb unable to write. Keep
# the user's IPC, and keep a user manager alive for it (lingering).
if [ ! -f /etc/systemd/logind.conf.d/lookout.conf ]; then
  sudo mkdir -p /etc/systemd/logind.conf.d
  printf '[Login]\nRemoveIPC=no\n' | sudo tee /etc/systemd/logind.conf.d/lookout.conf >/dev/null
  sudo systemctl restart systemd-logind
fi
sudo loginctl enable-linger "$RUN_AS"

say "systemd service (lookout-board)"
sed -e "s|@ROOT@|$ROOT|g" -e "s|@USER@|$RUN_AS|g" deploy/lookout-board.service.in | sudo tee /etc/systemd/system/lookout-board.service >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable --now lookout-board
sleep 3
systemctl --no-pager --lines=0 status lookout-board | sed -n '1,4p' || true

if [ -n "$WIFI_SSID" ]; then
  say "Wi-Fi network \"$WIFI_SSID\", for when the board is there"
  # A profile can be stored for a network that is not in range now. Autoconnect
  # on, so the board joins it by itself when it meets it.
  if nmcli -t -f NAME con show | grep -qx "wifi-$WIFI_SSID"; then
    sudo nmcli con modify "wifi-$WIFI_SSID" wifi-sec.psk "$WIFI_PSK"
  else
    sudo nmcli con add type wifi con-name "wifi-$WIFI_SSID" ifname wlan0 ssid "$WIFI_SSID" \
      wifi-sec.key-mgmt wpa-psk wifi-sec.psk "$WIFI_PSK" connection.autoconnect yes >/dev/null
  fi
  nmcli -t -f NAME,TYPE,AUTOCONNECT con show | grep ":802-11-wireless:" | sed 's/^/  known: /'
fi

if [ -n "$HOTSPOT_SSID" ]; then
  say "Fallback hotspot \"$HOTSPOT_SSID\""
  sudo apt-get install -y -qq dnsmasq-base iw
  # WPA2 only (iOS refuses a WPA1 or TKIP network), 2.4 GHz channel 6, and
  # NetworkManager's shared mode: the board is 10.42.0.1 and hands out leases.
  # Never autoconnect: deploy/lookout-hotspot.sh raises it only when no known
  # network can be joined, and drops it again when one can.
  if nmcli -t -f NAME con show | grep -qx lookout-hotspot; then
    sudo nmcli con modify lookout-hotspot 802-11-wireless.ssid "$HOTSPOT_SSID" wifi-sec.psk "$HOTSPOT_PSK"
  else
    sudo nmcli con add type wifi con-name lookout-hotspot ifname wlan0 ssid "$HOTSPOT_SSID" \
      802-11-wireless.mode ap 802-11-wireless.band bg 802-11-wireless.channel 6 \
      ipv4.method shared ipv6.method disabled \
      wifi-sec.key-mgmt wpa-psk wifi-sec.proto rsn wifi-sec.pairwise ccmp wifi-sec.group ccmp wifi-sec.psk "$HOTSPOT_PSK" \
      connection.autoconnect no >/dev/null
  fi
  chmod +x deploy/lookout-hotspot.sh
  sed -e "s|@ROOT@|$ROOT|g" deploy/lookout-hotspot.service.in | sudo tee /etc/systemd/system/lookout-hotspot.service >/dev/null
  sudo cp deploy/lookout-hotspot.timer /etc/systemd/system/lookout-hotspot.timer
  sudo systemctl daemon-reload
  sudo systemctl enable --now lookout-hotspot.timer
  echo "  With no known Wi-Fi the board will appear as \"$HOTSPOT_SSID\" about 90 seconds after boot; join it and open http://10.42.0.1/"
  echo "  Now: $(deploy/lookout-hotspot.sh status)"
fi

if [ "$RADIOS" = 1 ]; then
  say "Radios: the dongle library"
  sudo apt-get install -y -qq rtl-sdr librtlsdr0
  if ! id -nG "$RUN_AS" | grep -qw plugdev; then
    sudo usermod -aG plugdev "$RUN_AS"
    echo "$RUN_AS added to plugdev: log out and in (or reboot) before the dongles work without sudo."
  fi

  say "Radios: readsb for aircraft"
  if apt-cache policy readsb 2>/dev/null | grep -q Candidate: && ! apt-cache policy readsb | grep -q "Candidate: (none)"; then
    sudo apt-get install -y -qq readsb
  elif ! command -v readsb >/dev/null; then
    echo "No readsb package on this release; using the wiedehopf installer."
    sudo bash -c "$(wget -qO - https://github.com/wiedehopf/adsb-scripts/raw/master/readsb-install.sh)"
  fi
  sudo systemctl disable --now readsb 2>/dev/null || true     # the board runs its own, one per dongle
  # The readsb installer also sets up lighttpd with tar1090 on port 80; the board's
  # readsb writes to its own directory, so that map shows nothing. Off.
  sudo systemctl disable --now lighttpd 2>/dev/null || true
  # Trixie's rtl-sdr package ships no blacklist, so the kernel's TV driver claims
  # a dongle at boot and the decoders must wrestle it away; keep it off for good.
  printf '# The RTL2832U TV driver must not claim the RTL-SDR dongles (readsb, traintap, AIS-catcher open them raw).\nblacklist dvb_usb_rtl28xxu\n' \
    | sudo tee /etc/modprobe.d/lookout-rtlsdr.conf >/dev/null
  sudo modprobe -r dvb_usb_rtl28xxu 2>/dev/null || true       # in use by a decoder already: the next boot sorts it

  say "Radios: traintap for trains"
  sudo apt-get install -y -qq python3-numpy python3-scipy
  bash scripts/install-traintap.sh

  say "Radios: AIS-catcher for ships"
  if ! command -v AIS-catcher >/dev/null; then
    sudo bash -c "$(curl -fsSL https://raw.githubusercontent.com/jvde-github/AIS-catcher/main/scripts/aiscatcher-install) -p"
  fi
  for unit in ais-catcher aiscatcher; do sudo systemctl disable --now "$unit" 2>/dev/null || true; done

  say "Dongles seen now"
  rtl_test -t 2>&1 | sed -n '1,8p' || true
fi

say "Done"
echo "Screen:   http://$(hostname).local/kiosk"
echo "Settings: http://$(hostname).local/admin"
echo "Logs:     journalctl -u lookout-board -f   and   $ROOT/.cache/board.log"
echo "Update:   scripts/update-pi.sh"
