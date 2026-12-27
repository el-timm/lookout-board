#!/bin/bash
# Install the Lookout board on a Raspberry Pi (Raspberry Pi OS 64-bit,
# Bookworm or Trixie), from a checkout of this repository.
#
#   scripts/install-pi.sh             the board: packages, venv, config, systemd service
#   scripts/install-pi.sh --radios    also the radio tools: librtlsdr, readsb, traintap, AIS-catcher
#
# Safe to run again: every step checks what is already there. The service
# runs as the user who ran this script (root is only needed for LED panels;
# edit the unit's User= if and when those are wired).
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$(pwd)"
RUN_AS="${SUDO_USER:-$USER}"
RADIOS=0
for a in "$@"; do [ "$a" = "--radios" ] && RADIOS=1; done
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
if [ ! -d /var/log/journal ]; then
  sudo mkdir -p /var/log/journal && sudo systemctl restart systemd-journald
  echo "journal is now kept on disk (journalctl -b -1 shows the previous boot)."
fi

say "systemd service (lookout-board)"
sed -e "s|@ROOT@|$ROOT|g" -e "s|@USER@|$RUN_AS|g" deploy/lookout-board.service.in | sudo tee /etc/systemd/system/lookout-board.service >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable --now lookout-board
sleep 3
systemctl --no-pager --lines=0 status lookout-board | sed -n '1,4p' || true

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
echo "Screen:   http://$(hostname).local:8080/kiosk"
echo "Settings: http://$(hostname).local:8080/admin"
echo "Logs:     journalctl -u lookout-board -f   and   $ROOT/.cache/board.log"
echo "Update:   scripts/update-pi.sh"
