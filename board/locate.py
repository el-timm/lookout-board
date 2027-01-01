"""Turn an address into everything the board needs to know about a place:
coordinates, time zone, nearby airports with their runways, and rail lines.

Used by scripts/setup_location.py at first setup and by the settings page's
"move the board" action, so the board can travel without editing files.
Nothing is sent anywhere except the address to OpenStreetMap's geocoder and
the coordinates to Overpass and Open-Meteo.
"""

from __future__ import annotations

import csv
import math
import re
import sys
import time
from pathlib import Path

import requests

from board.i18n import t

UA = "LookoutBoard-setup/0.1 (personal home display)"
NOMINATIM = "https://nominatim.openstreetmap.org/search"
OVERPASS_MIRRORS = [
    "https://overpass-api.de/api/interpreter",
    "https://lz4.overpass-api.de/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
]
OURAIRPORTS = "https://davidmegginson.github.io/ourairports-data/airports.csv"
OURRUNWAYS = "https://davidmegginson.github.io/ourairports-data/runways.csv"
CACHE = Path(".cache")


def _cached_csv(url: str, name: str) -> Path:
    CACHE.mkdir(exist_ok=True)
    p = CACHE / name
    if not p.exists() or time.time() - p.stat().st_mtime > 30 * 86400:
        r = requests.get(url, headers={"User-Agent": UA}, timeout=120)
        r.raise_for_status()
        p.write_bytes(r.content)
    return p


def runways(idents: set[str]) -> dict[str, list[dict]]:
    """Runway ends with coordinates for the given airport idents, open runways only."""
    out: dict[str, list[dict]] = {}
    with open(_cached_csv(OURRUNWAYS, "runways.csv"), encoding="utf-8") as fp:
        for row in csv.DictReader(fp):
            if row["airport_ident"] not in idents or row["closed"] == "1":
                continue
            try:
                rw = {"le": row["le_ident"], "he": row["he_ident"],
                      "le_lat": round(float(row["le_latitude_deg"]), 4), "le_lon": round(float(row["le_longitude_deg"]), 4),
                      "he_lat": round(float(row["he_latitude_deg"]), 4), "he_lon": round(float(row["he_longitude_deg"]), 4)}
            except ValueError:
                continue        # small strips often have no end coordinates
            out.setdefault(row["airport_ident"], []).append(rw)
    return out


COORDS = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$")


def geocode(address: str) -> tuple[float, float, str]:
    m = COORDS.match(address)
    if m:
        # Coordinates (typed, or sent by a phone's "use current location"): kept
        # exactly, but the label comes from a point rounded to about 100 m so the
        # precise spot is never sent out.
        lat, lon = float(m.group(1)), float(m.group(2))
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            sys.exit(f"coordinates out of range: {address}")
        return lat, lon, reverse_label(round(lat, 3), round(lon, 3))
    r = requests.get(NOMINATIM, params={"format": "json", "q": address, "limit": 1},
                     headers={"User-Agent": UA}, timeout=20)
    r.raise_for_status()
    hits = r.json()
    if not hits:
        sys.exit(f"no geocoding result for: {address}")
    h = hits[0]
    return float(h["lat"]), float(h["lon"]), h["display_name"]


def reverse_label(lat: float, lon: float) -> str:
    """A place name for coarse coordinates (neighborhood or town level), or the coordinates themselves."""
    try:
        r = requests.get(NOMINATIM.replace("/search", "/reverse"),
                         params={"format": "json", "lat": lat, "lon": lon, "zoom": 14},
                         headers={"User-Agent": UA}, timeout=20)
        r.raise_for_status()
        name = r.json().get("display_name") or ""
    except (requests.RequestException, ValueError):
        name = ""
    return name or f"{lat:.3f}, {lon:.3f}"


_PLACES: dict[str, str] = {}


def place_label(lat: float, lon: float) -> str:
    """"Springfield, Illinois": the town (or city, village) and the state or
    country for a point, for the settings pages. Remembered on disk."""
    import json
    key = f"label:{round(lat, 2)},{round(lon, 2)}"
    if not _PLACES:
        try:
            _PLACES.update(json.loads((CACHE / "places.json").read_text()))
        except (OSError, ValueError):
            pass
    if key in _PLACES:
        return _PLACES[key]
    label = ""
    try:
        r = requests.get(NOMINATIM.replace("/search", "/reverse"),
                         params={"format": "json", "lat": round(lat, 3), "lon": round(lon, 3), "zoom": 10, "addressdetails": 1},
                         headers={"User-Agent": UA}, timeout=20)
        r.raise_for_status()
        a = r.json().get("address") or {}
        town = next((a[k] for k in ("city", "town", "village", "municipality", "county") if a.get(k)), "")
        region = a.get("state") or a.get("country") or ""
        label = ", ".join(x for x in (town, region) if x)
    except (requests.RequestException, ValueError):
        return ""
    if label:
        _PLACES[key] = label
        try:
            CACHE.mkdir(parents=True, exist_ok=True)
            (CACHE / "places.json").write_text(json.dumps(_PLACES, indent=0, sort_keys=True))
        except OSError:
            pass
    return label


def place_name(lat: float, lon: float) -> str:
    """A neighborhood-level name for a point (a subdivision or district, a
    village or town as a last resort), remembered on disk per 100 m cell."""
    import json
    key = f"{round(lat, 3)},{round(lon, 3)}"
    if not _PLACES:
        try:
            _PLACES.update(json.loads((CACHE / "places.json").read_text()))
        except (OSError, ValueError):
            pass
    if _PLACES.get(key):                        # an empty answer is not remembered: it is asked again
        return _PLACES[key]

    def ask(zoom: int, keys: tuple[str, ...]) -> str:
        r = requests.get(NOMINATIM.replace("/search", "/reverse"),
                         params={"format": "json", "lat": round(lat, 3), "lon": round(lon, 3), "zoom": zoom, "addressdetails": 1},
                         headers={"User-Agent": UA}, timeout=20)
        r.raise_for_status()
        a = r.json().get("address") or {}
        return next((a[k] for k in keys if a.get(k)), "")

    try:
        # Neighbourhood grain first. Outside town limits the close look names
        # only a road and a county, so a wider look names the town the point
        # belongs to ("Apex"); the county is the last resort.
        name = ask(16, ("neighbourhood", "suburb", "quarter", "hamlet", "village", "town", "city", "municipality"))
        if not name:
            name = ask(14, ("town", "city", "village", "municipality", "county"))
    except (requests.RequestException, ValueError):
        return ""
    if not name:
        return ""
    _PLACES[key] = name
    try:
        CACHE.mkdir(parents=True, exist_ok=True)
        (CACHE / "places.json").write_text(json.dumps(_PLACES, indent=0, sort_keys=True))
    except OSError:
        pass
    return name


def timezone_for(lat: float, lon: float) -> str:
    """The IANA time zone at the coordinates, from Open-Meteo (free, no key)."""
    try:
        r = requests.get("https://api.open-meteo.com/v1/forecast",
                         params={"latitude": lat, "longitude": lon, "timezone": "auto", "forecast_days": 1},
                         headers={"User-Agent": UA}, timeout=20)
        r.raise_for_status()
        return r.json().get("timezone", "")
    except (requests.RequestException, ValueError):
        return ""


def airports(lat: float, lon: float, radius_nm: float, heliport_nm: float) -> list[dict]:
    out = []
    with open(_cached_csv(OURAIRPORTS, "airports.csv"), encoding="utf-8") as fp:
        for row in csv.DictReader(fp):
            try:
                alat, alon = float(row["latitude_deg"]), float(row["longitude_deg"])
            except ValueError:
                continue
            nm = _dist_m(lat, lon, alat, alon) / 1852
            kind = row["type"]
            if kind in ("large_airport", "medium_airport", "small_airport") and nm <= radius_nm \
                    or kind == "heliport" and nm <= heliport_nm:
                label = row["iata_code"] or row["ident"]
                out.append({"icao": row["ident"], "label": label, "name": row["name"],
                            "lat": round(alat, 4), "lon": round(alon, 4), "nm": round(nm, 1), "kind": kind})
    return sorted(out, key=lambda a: a["nm"])


def rail_lines(lat: float, lon: float, radius_m: int) -> list[dict]:
    q = (f'[out:json][timeout:60];(way["railway"~"^(rail|light_rail|narrow_gauge)$"]'
         f'(around:{radius_m},{lat},{lon}););out tags geom;')
    data = None
    for url in OVERPASS_MIRRORS:
        try:
            r = requests.post(url, data={"data": q}, headers={"User-Agent": UA}, timeout=90)
            r.raise_for_status()
            data = r.json()
            break
        except (requests.RequestException, ValueError) as e:
            print(f"  overpass {url} failed ({e}), trying next mirror", file=sys.stderr)
    if data is None:
        sys.exit("all Overpass mirrors failed; retry in a few minutes")
    lines: dict[tuple, dict] = {}
    for way in data.get("elements", []):
        t = way.get("tags", {})
        # Sidings, spurs and yard tracks of a named line fold into that line.
        key = (t.get("name") or "(unnamed)", t.get("operator") or "")
        nearest = min(_dist_m(lat, lon, p["lat"], p["lon"]) for p in way.get("geometry", []))
        cur = lines.setdefault(key, {"name": key[0], "operator": key[1], "nearest_m": nearest,
                                     "usage": t.get("usage") or "", "service": t.get("service") or ""})
        cur["nearest_m"] = min(cur["nearest_m"], nearest)
        if t.get("usage") == "main":
            cur["usage"] = "main"
    return sorted(lines.values(), key=lambda l: l["nearest_m"])


def _dist_m(lat1, lon1, lat2, lon2) -> float:
    dlat = (lat2 - lat1) * 111_000
    dlon = (lon2 - lon1) * 111_000 * math.cos(math.radians(lat1))
    return math.hypot(dlat, dlon)




def discover(address: str, airport_nm: float = 15, heliport_nm: float = 6, rail_m: int = 5000) -> dict:
    """Everything for a config: {"label", "lat", "lon", "timezone", "airports": [...], "rail_lines": [...], "notes": [...]}."""
    lat, lon, name = geocode(address)
    notes = []
    tz = timezone_for(lat, lon)
    if not tz:
        notes.append(t("time zone lookup failed; kept the previous one"))
    aps = airports(lat, lon, airport_nm, heliport_nm)
    rws = runways({a["icao"] for a in aps})
    airport_cfg = [{"icao": a["icao"], "label": a["label"], "name": a["name"], "kind": a["kind"],
                    "lat": a["lat"], "lon": a["lon"], **({"runways": rws[a["icao"]]} if a["icao"] in rws else {})} for a in aps]
    try:
        lines = rail_lines(lat, lon, rail_m)
        rail_cfg = [{"name": l["name"], "operator": l["operator"], "nearest_m": int(l["nearest_m"])}
                    for l in lines if l["name"] != "(unnamed)"]
    except SystemExit:
        rail_cfg, notes = None, notes + [t("rail lookup (Overpass) failed; kept the previous rail lines")]
    return {"label": name.split(",")[0], "display_name": name, "lat": round(lat, 5), "lon": round(lon, 5),
            "timezone": tz, "airports": airport_cfg, "rail_lines": rail_cfg, "notes": notes}


def apply(cfg_path: Path, found: dict, remember: bool = True, source: str = "typed", name: str = "", ids: list[str] | None = None) -> dict:
    """Write a discovery result into config.yaml, keeping comments and everything
    else, in one atomic rewrite: the place being left is saved, the destination
    is matched against the saved places (board/places.py) and its settings,
    runway choices and rail lines come back. `remember` is off for a first
    setup, whose example values are nobody's place. Returns what happened, for
    the banner: {"known", "kind", "name", "restored", "reset", "left"}."""
    from ruamel.yaml import YAML
    from board import places
    yaml_rt = YAML(); yaml_rt.preserve_quotes = True; yaml_rt.indent(mapping=2, sequence=4, offset=2); yaml_rt.width = 200
    doc = yaml_rt.load(cfg_path.read_text())
    left = places.remember(doc)["name"] if remember else ""
    found = dict(found, place=place_label(found["lat"], found["lon"]) or "")
    arrival = places.arrive(doc, found, source=source, name=name, ids=ids)
    entry = arrival["entry"]
    # The label is the saved place's name ("Home"); roaming shows the town the geocoder gave.
    doc["location"]["label"] = entry["name"] if entry.get("kind") == places.SAVED else found["label"]
    doc["location"]["lat"], doc["location"]["lon"] = found["lat"], found["lon"]
    doc["location"]["place"] = found["place"]
    if found.get("timezone"):
        doc["location"]["timezone"] = found["timezone"]
    # Runway choices, labels and the main flag: from the place's saved airports
    # when we have been here, else from whatever the file holds now.
    remembered = entry.get("airports") if arrival["known"] else None
    keep = {a.get("icao"): a for a in (remembered if remembered is not None else (doc.get("airports") or []))}
    merged = []
    for a in found["airports"]:
        old = keep.get(a["icao"]) or {}
        for k in ("arrival_runways", "departure_runways", "label", "main"):
            if old.get(k):
                a[k] = old[k]
        merged.append(a)
    doc["airports"] = merged
    if found.get("rail_lines") is not None:
        doc.setdefault("rail", {})["lines"] = found["rail_lines"]
    elif arrival["known"] and entry.get("rail_lines"):
        doc.setdefault("rail", {})["lines"] = entry["rail_lines"]   # the lookup failed; what we had here last time
    # The entry keeps what is live here now (a roaming place that just moved needs this).
    entry["airports"], entry["rail_lines"] = places.plain(merged), places.plain(doc.get("rail", {}).get("lines") or [])
    tmp = cfg_path.with_suffix(".yaml.tmp")
    with open(tmp, "w") as fp:
        yaml_rt.dump(doc, fp)
    tmp.replace(cfg_path)
    return {"known": arrival["known"], "kind": entry.get("kind"), "name": entry["name"],
            "restored": arrival["restored"], "reset": arrival["reset"], "left": left}
