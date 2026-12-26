#!/bin/bash
# Install the radio tools the board's receivers use, on a Mac with Homebrew.
#
#   scripts/install-radio-mac.sh        librtlsdr (rtl_test, rtl_eeprom) and readsb
#   scripts/install-radio-mac.sh ais    also build AIS-catcher from source
#
# traintap (end-of-train) has its own script, scripts/install-traintap.sh,
# because it is a Python package with pinned dependencies.
set -euo pipefail

if ! command -v brew >/dev/null; then
  echo "Homebrew is not installed: https://brew.sh" >&2
  exit 1
fi

echo "== librtlsdr and readsb"
brew list --formula librtlsdr >/dev/null 2>&1 || brew install librtlsdr
brew list --formula readsb >/dev/null 2>&1 || brew install readsb

if [ "${1:-}" = "ais" ]; then
  echo "== AIS-catcher (built from source, per its macOS guide)"
  brew list --formula cmake >/dev/null 2>&1 || brew install cmake
  brew list --formula pkg-config >/dev/null 2>&1 || brew install pkg-config
  brew list --formula sqlite >/dev/null 2>&1 || brew install sqlite
  brew list --formula openssl@3 >/dev/null 2>&1 || brew install openssl@3
  work="$(mktemp -d)"
  git clone --depth 1 https://github.com/jvde-github/AIS-catcher "$work/AIS-catcher"
  mkdir -p "$work/AIS-catcher/build"
  (cd "$work/AIS-catcher/build" && cmake .. -DCMAKE_BUILD_TYPE=Release && make -j4)
  prefix="$(brew --prefix)"
  install -m 755 "$work/AIS-catcher/build/AIS-catcher" "$prefix/bin/AIS-catcher"
  rm -rf "$work"
  "$prefix/bin/AIS-catcher" -h 2>&1 | head -n 1
fi

echo
echo "== Dongles seen right now (rtl_test -t)"
rtl_test -t 2>&1 | sed -n '1,12p' || true
echo
echo "Next: scripts/label-dongles.sh, one dongle plugged in at a time."
