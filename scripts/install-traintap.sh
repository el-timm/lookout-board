#!/bin/bash
# Install traintap, the end-of-train (EOT) telemetry decoder the board runs
# for the `eot` receiver preset, into its own virtual environment.
#
# traintap is GPL-3 and pins pyrtlsdr 0.2.93 and setuptools<81, so it lives in
# .venv-traintap (never the board's venv) and the board only ever runs it as a
# separate process. The clone goes to vendor/traintap; both are gitignored.
#
# Usage: scripts/install-traintap.sh [python]
#   default: the board's venv python, then python3.13, python3.12, python3,
#   whichever has numpy and scipy wheels.
set -euo pipefail
cd "$(dirname "$0")/.."
REPO=https://github.com/trickv/traintap
SRC=vendor/traintap
VENV=.venv-traintap

if [ -d "$SRC/.git" ]; then
  git -C "$SRC" pull --ff-only
else
  mkdir -p vendor
  git clone --depth 1 "$REPO" "$SRC"
fi

try_python() {
  local py="$1"
  if [ ! -x "$py" ] && ! command -v "$py" >/dev/null 2>&1; then
    return 1
  fi
  echo "trying $py"
  if [ "$(uname -s)" = Linux ]; then
    # On the Pi, numpy and scipy come from apt (python3-numpy python3-scipy)
    # so nothing compiles on the SD card; the venv sees them through the flag.
    "$py" -m venv --clear --system-site-packages "$VENV" || return 1
  else
    "$py" -m venv --clear "$VENV" || return 1
  fi
  "$VENV/bin/pip" install --quiet --upgrade pip >/dev/null
  "$VENV/bin/pip" install --quiet -e "$SRC" || return 1
  return 0
}

if [ $# -ge 1 ]; then
  try_python "$1"
else
  try_python .venv/bin/python || try_python python3.13 || try_python python3.12 || try_python python3 || {
    echo "no Python with numpy/scipy wheels found; on a Mac: brew install python@3.13" >&2
    exit 1
  }
fi

echo
echo "self-test (a synthetic packet decoded end to end, no hardware):"
"$VENV/bin/traintap" --selftest
echo
echo "installed: $VENV/bin/traintap   (the eot preset finds it there)"
