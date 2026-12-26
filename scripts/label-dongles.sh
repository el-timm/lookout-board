#!/bin/bash
# Give an RTL-SDR dongle a unique USB serial, so the board can tell the
# dongles apart and assign each one a job by serial in config.yaml.
#
# Dongles usually ship with the same serial, 00000001, and readsb, the
# board and every other tool pick a device by that string. Run this with
# ONE dongle plugged in, repeat for each. It backs up the EEPROM first.
#
#   scripts/label-dongles.sh            next free label (LKOUT001, LKOUT002, ...)
#   scripts/label-dongles.sh LKOUT002   a label of your choice (up to 8 characters)
set -euo pipefail
cd "$(dirname "$0")/.."

for tool in rtl_test rtl_eeprom; do
  if ! command -v "$tool" >/dev/null; then
    echo "$tool not found. Mac: brew install librtlsdr. Pi: sudo apt install rtl-sdr" >&2
    exit 1
  fi
done

out="$(rtl_test -t 2>&1 || true)"
count="$(printf '%s\n' "$out" | sed -n 's/^Found \([0-9]*\) device(s).*/\1/p' | head -n 1)"
count="${count:-0}"
if [ "$count" -ne 1 ]; then
  echo "$out" | head -n 8
  echo
  echo "Exactly one dongle must be plugged in (found $count). Unplug the others and run again." >&2
  exit 1
fi
current="$(printf '%s\n' "$out" | sed -n 's/^ *0: *.*SN: *\([^ ]*\).*/\1/p' | head -n 1)"
current="${current:-unknown}"
echo "Dongle found, current serial: $current"

mkdir -p .cache/eeprom
used="$(cat .cache/eeprom/labels.txt 2>/dev/null || true)"
if [ -n "${1:-}" ]; then
  label="$1"
else
  n=1
  while printf '%s\n' "$used" | grep -qx "LKOUT$(printf '%03d' "$n")"; do n=$((n + 1)); done
  label="LKOUT$(printf '%03d' "$n")"
fi
case "$label" in
  00000000|00000001) echo "Not $label: every tool treats that as 'any dongle'." >&2; exit 1 ;;
esac
if [ "${#label}" -gt 8 ] || ! printf '%s' "$label" | grep -Eq '^[A-Za-z0-9]+$'; then
  echo "Label must be 1 to 8 letters or digits." >&2
  exit 1
fi
if [ "$current" = "$label" ]; then
  echo "Already labelled $label. Nothing to do."
  exit 0
fi

backup=".cache/eeprom/eeprom-$current-$(date +%Y%m%d-%H%M%S).bin"
echo "Backing up the EEPROM to $backup"
rtl_eeprom -r "$backup" >/dev/null 2>&1 || { echo "EEPROM read failed; not writing." >&2; exit 1; }

echo
echo "About to write serial $label to this dongle (rtl_eeprom -s $label)."
printf 'Type y to continue: '
read -r ok
[ "$ok" = "y" ] || { echo "Cancelled."; exit 1; }
# rtl_eeprom asks its own confirmation; answer it.
printf 'y\n' | rtl_eeprom -s "$label"
printf '%s\n' "$label" >> .cache/eeprom/labels.txt
echo
echo "Done. Unplug the dongle and plug it back in; rtl_test -t should then show SN: $label."
echo "Put a sticker with $label on it, then give it a job on the board's /admin page."
