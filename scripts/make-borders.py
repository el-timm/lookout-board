#!/usr/bin/env python3
"""Make board/static/borders.json: the coastlines, country borders and US
state lines the route map of a followed flight draws behind the great
circle, so the picture has some reference.

From Natural Earth's 1:110m data (public domain, naturalearthdata.com):

    curl -sLO https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_110m_admin_0_countries.geojson
    curl -sLO https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_110m_admin_1_states_provinces.geojson
    python3 scripts/make-borders.py ne_110m_admin_0_countries.geojson ne_110m_admin_1_states_provinces.geojson

Every polygon ring becomes a polyline of [lat, lon] pairs in hundredths of
a degree (integers, to keep the file small); a border two countries share
is in the file twice, which draws the same. About 150 KB.
"""

import json
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "board" / "static" / "borders.json"
SCALE = 100


def rings(geom: dict):
    if geom["type"] == "Polygon":
        yield from geom["coordinates"]
    elif geom["type"] == "MultiPolygon":
        for poly in geom["coordinates"]:
            yield from poly


def main(paths: list[str]) -> None:
    lines = []
    for path in paths:
        data = json.loads(Path(path).read_text())
        for ft in data["features"]:
            for ring in rings(ft["geometry"]):
                pts = []
                for lon, lat in ring:
                    p = [round(lat * SCALE), round(lon * SCALE)]
                    if not pts or p != pts[-1]:
                        pts.append(p)
                if len(pts) >= 2:
                    lines.append(pts)
    OUT.write_text(json.dumps({"source": "Natural Earth 1:110m, public domain (naturalearthdata.com)", "scale": SCALE, "lines": lines},
                              separators=(",", ":")))
    print(f"{OUT}: {len(lines)} lines, {sum(len(l) for l in lines)} points, {OUT.stat().st_size // 1024} KB")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    main(sys.argv[1:])
