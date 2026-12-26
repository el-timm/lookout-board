"""Earthquakes nearby, from the USGS.

The USGS FDSN event service (free, no key) returns every located quake in
GeoJSON. One request every poll_s asks for the last day within radius_km of
the location at min_mag and up; a quake that happened within the last
hold_min gets a tile that counts up from the moment of the quake
(docs/more-sources.md, "tiles").

Whether it was felt here is a rule of thumb, not a report: the radius within
which a quake is usually felt grows about 10^(0.5 M + 0.5) km with magnitude
(about 30 km for a magnitude 2, 100 km for a 3, 300 km for a 4). Inside that
radius the tile says "Felt here" and leads the board; outside it says "Too far
to feel" and takes an ordinary place.
"""

from __future__ import annotations

import logging
import re
import time
from datetime import datetime, timezone

import requests

from board.config import Config
from board.geo import bearing_deg, compass, haversine_nm

log = logging.getLogger(__name__)

USGS = "https://earthquake.usgs.gov/fdsnws/event/1/query"
PHOTO = "/static/sources/quake.jpg"             # a seismograph trace, drawn for this board


def felt_radius_km(mag: float) -> float:
    return 10 ** (0.5 * mag + 0.5)


class QuakeSource:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.session = requests.Session()
        self.session.headers["User-Agent"] = cfg.enrich.user_agent
        self._next = 0.0

    def settings(self) -> dict:
        return self.cfg.sources.get("quakes", {})

    def poll(self) -> dict:
        s = self.settings()
        if time.time() < self._next:
            return {}
        self._next = time.time() + float(s.get("poll_s", 120))
        loc = self.cfg.location
        start = datetime.fromtimestamp(time.time() - 86400, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
        try:
            r = self.session.get(USGS, params={
                "format": "geojson", "starttime": start, "orderby": "time",
                "latitude": round(loc.lat, 4), "longitude": round(loc.lon, 4),
                "maxradiuskm": float(s.get("radius_km", 300)), "minmagnitude": float(s.get("min_mag", 2.0)),
            }, timeout=20)
            r.raise_for_status()
            feats = r.json().get("features") or []
        except (requests.RequestException, ValueError) as e:
            log.warning("usgs fetch failed: %s", e)
            return {}
        now = time.time()
        tiles = []
        for f in feats:
            try:
                det = self._detection(f, now)
            except (TypeError, ValueError, KeyError) as e:
                log.warning("usgs event %s skipped: %s", f.get("id"), e)
                continue
            if det:
                tiles.append(det)
        return {"tiles": tiles}

    # One quake -> one detection --------------------------------------------

    def _detection(self, f: dict, now: float) -> dict | None:
        p = f.get("properties") or {}
        coords = (f.get("geometry") or {}).get("coordinates") or []
        if len(coords) < 2 or p.get("mag") is None or not p.get("time"):
            return None
        t = float(p["time"]) / 1000
        hold = float(self.settings().get("hold_min", 60)) * 60
        if t < now - hold or t > now + 60:
            return None                         # older than the hold window: not news any more
        lon, lat = float(coords[0]), float(coords[1])
        depth = float(coords[2]) if len(coords) > 2 and coords[2] is not None else None
        mag = float(p["mag"])
        loc = self.cfg.location
        nm = haversine_nm(loc.lat, loc.lon, lat, lon)
        km = nm * 1.852
        brg = compass(bearing_deg(loc.lat, loc.lon, lat, lon))
        metric = self.cfg.weather.units == "metric"
        dist = f"{km:.0f} km" if metric else f"{nm * 1.1508:.0f} mi"
        felt_km = felt_radius_km(mag)
        felt = km <= felt_km
        # USGS places read "5 km WNW of Maeystown, Illinois"; the tile already says how far.
        usgs_place = p.get("place") or ""
        place = re.sub(r"^\s*\d+(?:\.\d+)?\s*km\s+[NESW]{1,3}\s+of\s+", "", usgs_place, flags=re.I)
        age_min = int(max(0.0, now - t) // 60)
        ago = "just now" if age_min < 1 else "a minute ago" if age_min == 1 else f"{age_min} min ago"
        clock, when = self._local(t)
        rows = [["Magnitude", f"{mag:.1f}" + (f" ({p['magType']})" if p.get("magType") else "")],
                ["Depth", f"{depth:.0f} km ({depth * 0.6214:.0f} mi)" if depth is not None else ""],
                ["Time", when], ["Place", usgs_place],
                ["Distance", f"{km:.0f} km ({nm * 1.1508:.0f} mi) to the {brg}"],
                ["Felt rule", f"a magnitude {mag:.1f} is usually felt within about {felt_km:.0f} km; this one was {km:.0f} km away, so "
                              + ("it was probably felt here" if felt else "too far to feel here")],
                ["Felt reports", f"{p['felt']} people told the USGS they felt it" if p.get("felt") else ""],
                ["Tsunami", "possible: check tsunami.gov" if p.get("tsunami") else "no tsunami warning"],
                ["Review", {"reviewed": "reviewed by a seismologist", "automatic": "automatic solution, not yet reviewed"}.get(p.get("status") or "", "")],
                ["USGS id", f.get("id") or ""], ["Event page", p.get("url") or ""],
                ["Data from", "USGS Earthquake Hazards Program"]]
        return {
            "kind": "quake", "kind_label": "Earthquake", "key": f.get("id"),
            "hold_s": max(30.0, t + hold - now), "priority": 0 if felt else 1,   # only one you could feel outranks a pass
            "title": f"Magnitude {mag:.1f} earthquake",
            "subtitle": f"{dist} {brg} of here" + (f", near {place}" if place else ""),
            "detail": f"{depth:.0f} km deep" if depth is not None else "", "detail2": clock,
            "route": "", "phase": f"Felt here {ago}" if felt else "Too far to feel",
            "tone": "arrival" if felt else "info", "stats": "", "dst": round(nm, 1),
            "photo": PHOTO, "photo_credit": "seismograph trace, illustration", "photo_link": p.get("url"),
            "timer_mode": "age", "timer_epoch": t,
            "details": [[k, v] for k, v in rows if v],
        }

    def _local(self, ts: float) -> tuple[str, str]:
        """("4:12pm", "4:12pm Sunday Dec 20") in the board's time zone."""
        tz = None
        if self.cfg.location.timezone:
            try:
                from zoneinfo import ZoneInfo
                tz = ZoneInfo(self.cfg.location.timezone)
            except Exception:
                tz = None
        d = datetime.fromtimestamp(ts, tz) if tz else datetime.fromtimestamp(ts).astimezone()
        clock = d.strftime("%-I:%M%p").lower()
        return clock, f"{clock} {d.strftime('%A %b %-d')}"

    # Debugging ---------------------------------------------------------------

    def simulate(self) -> dict | None:
        """A magnitude 3.4 quake 20 km north of here, one minute ago."""
        now = time.time()
        loc = self.cfg.location
        label = loc.label if loc.label.lower() not in ("", "home", "house") else "the board"
        return self._detection({
            "id": f"sim-{int(now)}",
            "properties": {"mag": 3.4, "magType": "ml", "place": f"20 km N of {label} (simulated)",
                           "time": int((now - 60) * 1000), "url": "https://earthquake.usgs.gov/earthquakes/map/",
                           "felt": 12, "tsunami": 0, "status": "automatic"},
            "geometry": {"coordinates": [loc.lon, loc.lat + 20 / 111.0, 6.0]},
        }, now)
