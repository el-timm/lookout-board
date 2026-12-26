#!/bin/bash
# Fetch the tar1090 aircraft database (registration, type, operator and
# the military flag by ICAO address) that readsb reads with --db-file.
# The board does this weekly by itself; this is for a first fetch or cron.
set -euo pipefail
cd "$(dirname "$0")/.."
url="https://raw.githubusercontent.com/wiedehopf/tar1090-db/csv/aircraft.csv.gz"
dest=".cache/aircraft.csv.gz"
mkdir -p .cache
tmp="$(mktemp "$dest.XXXXXX")"
trap 'rm -f "$tmp"' EXIT
curl -fsSL --retry 3 -o "$tmp" "$url"
size="$(stat -f %z "$tmp" 2>/dev/null || stat -c %s "$tmp")"
if [ "$size" -lt 100000 ]; then
  echo "Download looks wrong ($size bytes); keeping the old file." >&2
  exit 1
fi
mv "$tmp" "$dest"
trap - EXIT
echo "aircraft database: $dest ($size bytes)"
