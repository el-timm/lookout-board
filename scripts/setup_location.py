"""Turn a street address into the location, airports and rail sections of config.yaml.

    python scripts/setup_location.py "123 Main St, Anytown, NC"
    python scripts/setup_location.py "123 Main St, Anytown, NC" --write config.yaml

The discovery lives in board/locate.py, which the settings page also uses.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from board import locate  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("address")
    ap.add_argument("--airport-nm", type=float, default=15)
    ap.add_argument("--heliport-nm", type=float, default=6)
    ap.add_argument("--rail-m", type=int, default=5000)
    ap.add_argument("--write", metavar="CONFIG", help="update location, airports and rail.lines in this config file")
    args = ap.parse_args()
    found = locate.discover(args.address, args.airport_nm, args.heliport_nm, args.rail_m)
    print(f"{found['display_name']}\n  lat={found['lat']} lon={found['lon']}  timezone={found['timezone'] or '(unknown)'}")
    print("airports:")
    for a in found["airports"]:
        print(f"  {a['icao']:<7} {a['name']}  ({a['kind'].replace('_', ' ')})" + (f"  runways {', '.join(r['le'] + '/' + r['he'] for r in a['runways'])}" if a.get("runways") else ""))
    print("rail lines:")
    for l in found["rail_lines"] or []:
        print(f"  {l['nearest_m']:6d} m  {l['name']}  {l['operator']}")
    for n in found["notes"]:
        print("note:", n)
    if args.write:
        p = Path(args.write)
        if not p.exists():
            p.write_text(Path("config.example.yaml").read_text())
        locate.apply(p, found, remember=False)      # a first setup: the example's place is nobody's
        print(f"wrote {p}")


if __name__ == "__main__":
    main()
