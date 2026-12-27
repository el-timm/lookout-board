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
from board.i18n import t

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
        ts = float(p["time"]) / 1000
        hold = float(self.settings().get("hold_min", 60)) * 60
        if ts < now - hold or ts > now + 60:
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
        age_min = int(max(0.0, now - ts) // 60)
        ago = t("just now") if age_min < 1 else t("a minute ago") if age_min == 1 else t("{n} min ago", n=age_min)
        clock, when = self._local(ts)
        mag_text, km_text, mi_text, felt_text = f"{mag:.1f}", f"{km:.0f}", f"{nm * 1.1508:.0f}", f"{felt_km:.0f}"
        if felt:
            felt_rule = t("a magnitude {mag} is usually felt within about {felt_km} km; this one was {km} km away, so it was probably felt here",
                          mag=mag_text, felt_km=felt_text, km=km_text)
        else:
            felt_rule = t("a magnitude {mag} is usually felt within about {felt_km} km; this one was {km} km away, so too far to feel here",
                          mag=mag_text, felt_km=felt_text, km=km_text)
        status = p.get("status") or ""
        review = t("reviewed by a seismologist") if status == "reviewed" else t("automatic solution, not yet reviewed") if status == "automatic" else ""
        rows = [[t("Magnitude"), mag_text + (f" ({p['magType']})" if p.get("magType") else "")],
                [t("Depth"), f"{depth:.0f} km ({depth * 0.6214:.0f} mi)" if depth is not None else ""],
                [t("Time"), when], [t("Place"), usgs_place],
                [t("Distance"), t("{km} km ({mi} mi) to the {dir}", km=km_text, mi=mi_text, dir=brg)],
                [t("Felt rule"), felt_rule],
                [t("Felt reports"), t("{n} people told the USGS they felt it", n=p["felt"]) if p.get("felt") else ""],
                [t("Tsunami"), t("possible: check tsunami.gov") if p.get("tsunami") else t("no tsunami warning")],
                [t("Review"), review],
                [t("USGS id"), f.get("id") or ""], [t("Event page"), p.get("url") or ""],
                [t("Data from"), "USGS Earthquake Hazards Program"]]
        if place:
            subtitle = t("{dist} {dir} of here, near {place}", dist=dist, dir=brg, place=place)
        else:
            subtitle = t("{dist} {dir} of here", dist=dist, dir=brg)
        return {
            "kind": "quake", "kind_label": t("Earthquake"), "key": f.get("id"),
            "hold_s": max(30.0, ts + hold - now), "priority": 0 if felt else 1,   # only one you could feel outranks a pass
            "title": t("Magnitude {mag} earthquake", mag=mag_text),
            "subtitle": subtitle,
            "detail": t("{depth} km deep", depth=f"{depth:.0f}") if depth is not None else "", "detail2": clock,
            "route": "", "phase": t("Felt here {ago}", ago=ago) if felt else t("Too far to feel"),
            "tone": "arrival" if felt else "info", "stats": "", "dst": round(nm, 1),
            "photo": PHOTO, "photo_credit": t("seismograph trace, illustration"), "photo_link": p.get("url"),
            "timer_mode": "age", "timer_epoch": ts,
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
        return clock, t("{clock} {date}", clock=clock, date=d.strftime("%A %b %-d"))

    # Debugging ---------------------------------------------------------------

    def simulate(self) -> dict | None:
        """A magnitude 3.4 quake 20 km north of here, one minute ago."""
        now = time.time()
        loc = self.cfg.location
        label = loc.label if loc.label.lower() not in ("", "home", "house") else t("the board")
        return self._detection({
            "id": f"sim-{int(now)}",
            "properties": {"mag": 3.4, "magType": "ml", "place": "20 km N of " + t("{name} (simulated)", name=label),      # the USGS place shape the tile strips
                           "time": int((now - 60) * 1000), "url": "https://earthquake.usgs.gov/earthquakes/map/",
                           "felt": 12, "tsunami": 0, "status": "automatic"},
            "geometry": {"coordinates": [loc.lon, loc.lat + 20 / 111.0, 6.0]},
        }, now)
