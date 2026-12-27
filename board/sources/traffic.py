"""Traffic incidents near the location: crashes, closures, roadwork.

The providers live in board/traffic_providers, one module each (TomTom and
HERE worldwide, NCDOT DriveNC for North Carolina; docs/traffic-providers.md
says how to add one). One setting (`sources.traffic.provider`) names one,
or `auto`: the regional provider covering the location if there is one,
else TomTom. One key field serves whichever is chosen.

Every provider answers in the DriveNC event shape, so the tile and its
detail rows are built once for all of them. Fields per event (all documented
at https://www.drivenc.gov/help/endpoint/event): ID, SourceId,
Organization, RoadwayName, DirectionOfTravel (Unknown, All Directions,
Northbound, ..., Both Directions), Description ("Crash on I-73 Northbound
near Black Ankle Road. 1 Right lane closed."), Reported, LastUpdated,
StartDate, PlannedEndDate (Unix seconds, PlannedEndDate often null),
LanesAffected, Latitude, Longitude, LatitudeSecondary, LongitudeSecondary,
EventType (roadwork | closures | accidentsAndIncidents), EventSubType (free
text: crash, vehicleCrash, disabledVehicle, ...), IsFullClosure, Severity
(Unknown, Minor, Major, ...), Comment, EncodedPolyline, Restrictions
({Width, Height, Length, Weight, Speed}), DetourPolyline, DetourInstructions
(list), Recurrence, RecurrenceSchedules, MajorEvent, County,
OriginalEventType (the incident type behind a closure), Length (meters,
from the worldwide feeds).
"""

from __future__ import annotations

import logging
import math
import re
import time
from datetime import datetime

import requests

from board.config import Config
from board.geo import bearing_deg, compass, haversine_nm
from board.i18n import t
from board.sun import local_tz
from board import traffic_providers as providers

log = logging.getLogger(__name__)

MI_PER_NM = 1.15078
WARN_EVERY_S = 3600
HOLD_S = 600
BACKOFF_S = 3600                 # after a 429 or 403 from a metered provider
# EventSubType / EventType words -> the condition in plain words, shown
# through t(). Matched by lower-case substring, first hit wins; anything else
# is the sub type split into words ("policeActivity" -> "Police activity").
CONDITIONS = [
    ("crash", "Crash"), ("accident", "Crash"), ("collision", "Crash"),
    ("disabledvehicle", "Disabled vehicle"), ("disabled", "Disabled vehicle"), ("stalled", "Stalled vehicle"),
    ("debris", "Debris on the road"), ("spill", "Spill"), ("fire", "Fire"),
    ("flood", "Flooding"), ("ice", "Ice"), ("snow", "Snow"), ("fog", "Fog"), ("weather", "Weather"),
    ("signal", "Traffic signal problem"), ("police", "Police activity"), ("emergency", "Emergency vehicles"),
    ("animal", "Animal on the road"), ("obstruction", "Obstruction"),
    ("construction", "Roadwork"), ("roadwork", "Roadwork"), ("maintenance", "Roadwork"), ("paving", "Paving"),
    ("bridge", "Bridge work"), ("utility", "Utility work"), ("specialevent", "Special event"), ("event", "Special event"),
    ("closure", "Road closed"), ("closed", "Road closed"),
    ("congestion", "Heavy traffic"), ("jam", "Heavy traffic"), ("hazardous", "Dangerous conditions"),
    ("rain", "Heavy rain"), ("wind", "High wind"), ("laneclosure", "Lane closed"), ("masstransit", "Transit disruption"),
]
CLOSURE_WORDS = ("Crash", "Road closed")
WARNING_TYPES = ("closures", "accidentsAndIncidents")


def _words(camel: str) -> str:
    s = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", camel or "").replace("_", " ").strip()
    return s[:1].upper() + s[1:].lower() if s else ""


def _condition_word(ev: dict) -> str:
    """The condition as the table spells it (the source language), for code
    that compares it; `condition()` is the same in the active language."""
    kind = (ev.get("EventSubType") or ev.get("OriginalEventType") or ev.get("EventType") or "")
    low = kind.replace(" ", "").lower()
    for needle, word in CONDITIONS:
        if needle in low:
            return word
    if ev.get("IsFullClosure"):
        return "Road closed"
    return _words(kind) or "Incident"


def condition(ev: dict) -> str:
    """"Crash", "Roadwork", "Road closed": the event in plain words."""
    return t(_condition_word(ev))


def where(ev: dict) -> str:
    """The cross street or place from the description: "near Black Ankle Road"."""
    desc = ev.get("Description") or ""
    m = re.search(r"\b(at|near|between|before|after|past)\b\s+(.+?)(?:[.;]|$)", desc, flags=re.I)
    if not m:
        return ""
    place = m.group(2).strip()
    return f"{m.group(1).lower()} {place}" if len(place) <= 60 else f"{m.group(1).lower()} {place[:57]}..."


def _ago(secs: float) -> str:
    secs = max(0, int(secs))
    if secs < 90:
        return t("a minute ago")
    if secs < 3600:
        return t("{n} min ago", n=secs // 60)
    if secs < 86400:
        return t("{n} h ago", n=secs // 3600)
    return t("{n} days ago", n=secs // 86400)


def _restriction(field: str, value) -> str:
    """One DriveNC Restrictions entry ("Width": 12) as words with its unit."""
    if field == "Width":
        return t("width {v} ft", v=value)
    if field == "Height":
        return t("height {v} ft", v=value)
    if field == "Length":
        return t("length {v} ft", v=value)
    if field == "Weight":
        return t("weight {v} tons", v=value)
    if field == "Speed":
        return t("speed {v} mph", v=value)
    return f"{field.lower()} {value}"


class TrafficSource:
    """Every incident within `radius_mi` of the location, as a tile, from
    whichever provider is chosen."""

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.session = requests.Session()
        self.session.headers["User-Agent"] = cfg.enrich.user_agent
        self._next = 0.0
        self._warned = 0.0
        self.events: list[dict] = []       # the last successful fetch, normalised

    def provider(self) -> providers.Provider:
        """The provider in force: the setting's, or on auto (or an unknown
        name) the registry's pick for this location."""
        choice = str(self._settings().get("provider") or providers.AUTO).lower()
        p = providers.get(choice) if choice != providers.AUTO else None
        loc = self.cfg.location
        return p or providers.auto(loc.lat, loc.lon)

    def _fetch(self, p: providers.Provider, key: str, radius_mi: float) -> list[dict]:
        """One request to the provider, answered as DriveNC-shaped events
        stamped with the provider's id. Raises requests exceptions and
        ValueError."""
        loc = self.cfg.location
        events = p.fetch(self.session, loc.lat, loc.lon, radius_mi, key)
        for ev in events:
            ev["_provider"] = p.id
        return events

    def _settings(self) -> dict:
        return self.cfg.sources.get("traffic", {}) or {}

    def _warn(self, msg: str, *args) -> None:
        if time.time() - self._warned >= WARN_EVERY_S:
            self._warned = time.time()
            log.warning(msg, *args)

    def poll(self) -> dict:
        s = self._settings()
        if time.time() < self._next:
            return {}
        provider = self.provider()
        self._next = time.time() + float(s.get("poll_s") or provider.poll_s)
        key = (s.get("api_key") or "").strip()
        if not key:
            self._warn("traffic: no key for %s (sources.traffic.api_key); get a free one at %s", provider.name, provider.link)
            return {}
        radius_mi = float(s.get("radius_mi", 5))
        try:
            data = self._fetch(provider, key, radius_mi)
            self.events = data
        except requests.HTTPError as e:
            status = getattr(e.response, "status_code", None)
            if status in (401, 403, 429):
                # A metered provider saying no: wrong key, or the free allowance spent. Rest an hour.
                self._next = time.time() + BACKOFF_S
                self._warn("traffic: %s answered %s (a wrong key, or the free allowance is used up); trying again in an hour", provider.name, status)
            else:
                self._warn("traffic: %s feed failed: %s", provider.name, e)
            return {}
        except (requests.RequestException, ValueError) as e:
            self._warn("traffic: %s feed failed: %s", provider.name, e)
            return {}
        return {"tiles": self.detections(data, radius_mi)}

    # Parsing --------------------------------------------------------------

    def nearby(self, events: list[dict], radius_mi: float) -> list[tuple[dict, float]]:
        """(event, distance in miles) for current events inside the radius, nearest first."""
        loc = self.cfg.location
        now = time.time()
        out = []
        for ev in events:
            lat, lon = ev.get("Latitude"), ev.get("Longitude")
            if lat is None or lon is None:
                continue
            start = ev.get("StartDate") or ev.get("Reported")
            if start and start > now + 60:          # scheduled roadwork that has not begun
                continue
            d_mi = haversine_nm(loc.lat, loc.lon, lat, lon) * MI_PER_NM
            if d_mi <= radius_mi:
                out.append((ev, d_mi))
        out.sort(key=lambda x: x[1])
        return out

    def detections(self, events: list[dict], radius_mi: float) -> list[dict]:
        return [self._detection(ev, d) for ev, d in self.nearby(events, radius_mi)]

    def _detection(self, ev: dict, dist_mi: float) -> dict:
        loc = self.cfg.location
        tz = local_tz(self.cfg)
        now = time.time()
        word = _condition_word(ev)              # compared below; `what` is its wording on the screen
        what = t(word)
        road = ev.get("RoadwayName") or t("the road")
        direction = ev.get("DirectionOfTravel") or ""
        if direction in ("Unknown", "All Directions", "Both Directions"):
            direction = ""
        bearing = compass(bearing_deg(loc.lat, loc.lon, ev["Latitude"], ev["Longitude"]))
        place = where(ev)
        start = ev.get("StartDate") or ev.get("Reported")
        end = ev.get("PlannedEndDate")
        lanes = ev.get("LanesAffected") or ""
        full = bool(ev.get("IsFullClosure"))
        closure = full or ev.get("EventType") in WARNING_TYPES or word in CLOSURE_WORDS
        ampm = lambda s: s.replace("AM", "am").replace("PM", "pm")
        fmt = lambda ts: ampm(datetime.fromtimestamp(ts, tz).strftime("%-I:%M%p")) if ts else ""
        fmt_day = lambda ts: ampm(datetime.fromtimestamp(ts, tz).strftime("%a %-d %b %-I:%M%p")) if ts else ""
        if end and end > now:
            phase = t("Expected to clear by {time}", time=fmt(end) if end - now < 20 * 3600 else fmt_day(end))
        elif start:
            phase = t("Started {ago}", ago=_ago(now - start))
        else:
            phase = ""
        detail = lanes or (t("All lanes closed") if full else "") or (ev.get("Severity") if ev.get("Severity") not in (None, "", "Unknown") else "")
        mi_text = f"{dist_mi:.1f}"
        rows: list[list[str]] = []

        def add(label, value):
            if value not in (None, "", [], {}):
                rows.append([label, str(value)])

        subtype = _words(ev.get("EventSubType")) if ev.get("EventSubType") else ""
        add(t("What"), t("{what} ({subtype})", what=what, subtype=subtype) if subtype and subtype != word else what)
        add(t("Road"), f"{road} {direction}".strip())
        add(t("Where"), place[:1].upper() + place[1:] if place else t("{mi} mi {dir} of here", mi=mi_text, dir=bearing))
        add(t("Distance"), f"{mi_text} mi {bearing}")
        add(t("Description"), ev.get("Description"))
        add(t("Lanes"), lanes)
        add(t("Full closure"), t("yes") if full else None)
        add(t("Severity"), ev.get("Severity") if ev.get("Severity") not in (None, "", "Unknown") else None)
        add(t("Started"), fmt_day(start))
        add(t("Reported"), fmt_day(ev.get("Reported")) if ev.get("Reported") and ev.get("Reported") != start else None)
        add(t("Last update"), fmt_day(ev.get("LastUpdated")))
        add(t("Expected end"), fmt_day(end))
        add(t("County"), ev.get("County"))
        add(t("Comment"), ev.get("Comment"))
        restr = ev.get("Restrictions") or {}
        if isinstance(restr, dict):
            add(t("Restrictions"), ", ".join(_restriction(k, v) for k, v in restr.items() if v))
        detour = ev.get("DetourInstructions")
        if isinstance(detour, list) and detour:
            add(t("Detour"), " ".join(detour)[:400])
        elif isinstance(detour, str):
            add(t("Detour"), detour[:400])
        add(t("Schedule"), ev.get("RecurrenceSchedules") or ev.get("Recurrence"))
        add(t("Major event"), ev.get("MajorEvent"))
        if ev.get("Length"):
            add(t("Stretch affected"), f"{ev['Length'] / 1609.344:.1f} mi")
        p = providers.get(ev.get("_provider") or "")
        add(t("Source"), p.source_row(ev) if p else t("{org}, event {id}", org=ev.get("Organization") or t("a simulation"), id=ev.get("ID")))
        link = p.link if p else ""
        where_text = " ".join(x for x in (road, direction, place) if x)
        return {
            "kind": "traffic", "key": str(ev.get("ID")), "hold_s": HOLD_S, "priority": 1,
            "title": t("{what} on {road}", what=what, road=road),
            "subtitle": t("{where}, {mi} mi {dir}", where=where_text, mi=mi_text, dir=bearing),
            "detail": detail, "detail2": t("started {time}", time=fmt(start)) if start else "",
            "route": "", "phase": phase, "tone": "warning" if closure else "info",
            "stats": "", "dst": round(dist_mi / MI_PER_NM, 2),
            "photo": "/static/sources/traffic.jpg", "photo_credit": "", "photo_link": link,
            "timer_mode": "age" if start else None, "timer_epoch": int(start) if start else None,
            "kind_label": t("Traffic"),
            "details": rows,
        }

    def simulate(self) -> dict:
        """A crash on a made-up bypass two miles north-east of the location, started 7 min ago."""
        loc = self.cfg.location
        off_km = 2 * 1.609344 / math.sqrt(2)
        lat = loc.lat + off_km / 111.32
        lon = loc.lon + off_km / (111.32 * math.cos(math.radians(loc.lat)))
        now = int(time.time())
        fake = {
            "ID": "sim", "SourceId": "0", "Organization": t("simulated"), "RoadwayName": t("Bypass"),
            "DirectionOfTravel": "Eastbound",
            "Description": t("Crash on the Bypass Eastbound near Exit 12 (Mill Road). 2 Right lanes closed."),
            "Reported": now - 420, "LastUpdated": now - 60, "StartDate": now - 420, "PlannedEndDate": now + 2400,
            "LanesAffected": t("2 Right lanes closed"), "Latitude": lat, "Longitude": lon,
            "EventType": "accidentsAndIncidents", "EventSubType": "crash", "IsFullClosure": False,
            "Severity": "Major", "Comment": t("Expect delays"), "County": "",
            "Restrictions": {}, "DetourInstructions": "", "OriginalEventType": "accidentsAndIncidents",
        }
        return self._detection(fake, haversine_nm(loc.lat, loc.lon, lat, lon) * MI_PER_NM)


if __name__ == "__main__":
    import json
    import sys
    from board import config
    logging.basicConfig(level=logging.INFO)
    src = TrafficSource(config.load("config.yaml"))
    out = src.poll()
    print(json.dumps(out, indent=1))
    if "--sim" in sys.argv:
        print(json.dumps(src.simulate(), indent=1))
