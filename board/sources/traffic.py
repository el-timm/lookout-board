"""Traffic incidents near the location: crashes, closures, roadwork.

Three providers, one setting (`sources.traffic.provider`), one key field:

- `tomtom`: TomTom's Traffic Incident Details API, worldwide, free key from
  developer.tomtom.com. Asked for a bounding box around the location every
  `poll_s` (10 min by default: the free allowance is quoted as 2,500
  requests a day on one TomTom page and monthly on another, so the board
  stays frugal and backs off for an hour on a 429 or 403).
- `here`: HERE's Traffic API v7 incidents, worldwide, free key from
  platform.here.com, asked for a circle around the location.
- `drivenc`: NCDOT's DriveNC, the richest feed for North Carolina roads
  (lanes, detours, restrictions), statewide with no spatial filter.
- `auto` (the default): DriveNC when the location is in North Carolina,
  TomTom elsewhere.

Every provider is normalised into the DriveNC event shape below, so the
tile and its detail rows are built once for all three.

DriveNC feed: `GET https://www.drivenc.gov/api/v2/get/event?key=<developer key>`,
documented at https://www.drivenc.gov/help/endpoint/event (index at
https://www.drivenc.gov/developers/doc). It returns a JSON list of every
current event statewide; there is no spatial filter, so the board filters
by distance itself. The old TIMS endpoint
(eapps.ncdot.gov/services/traffic-prod/v1/incidents) answers only with a
pointer to that page since 2026-05-27, and tims.ncdot.gov/tims/API is gone.

The key is free but required: sign up for a DriveNC account, log in, and
request the key on the developer page; without it the API answers
`{"message": "Invalid Key"}`. Throttling is ten calls a minute; the board
sends one request every `poll_s` (2 min by default). Without a key, `poll()`
returns nothing and logs one warning an hour.

Fields per event (all documented on the help page): ID, SourceId,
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
OriginalEventType (the incident type behind a closure).

The site's own map uses undocumented marker endpoints
(/map/mapIcons/Incidents, ids and coordinates only); the board does not
touch those.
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
from board.sun import local_tz

log = logging.getLogger(__name__)

EVENTS_URL = "https://www.drivenc.gov/api/v2/get/event"
TOMTOM_URL = "https://api.tomtom.com/traffic/services/5/incidentDetails"
HERE_URL = "https://data.traffic.hereapi.com/v7/incidents"
MI_PER_NM = 1.15078
WARN_EVERY_S = 3600
HOLD_S = 600
BACKOFF_S = 3600                 # after a 429 or 403 from a metered provider
PROVIDERS = ("auto", "tomtom", "here", "drivenc")
PROVIDER_NAMES = {"tomtom": "TomTom", "here": "HERE", "drivenc": "NCDOT DriveNC"}
PROVIDER_LINKS = {"tomtom": "https://developer.tomtom.com/", "here": "https://platform.here.com/", "drivenc": "https://www.drivenc.gov/"}
DEFAULT_POLL_S = {"tomtom": 600, "here": 600, "drivenc": 120}
# North Carolina, roughly: where DriveNC is the better feed.
NC_BOX = (33.8, 36.6, -84.4, -75.4)

# TomTom iconCategory -> the DriveNC sub type words the condition table knows.
TOMTOM_KINDS = {0: "incident", 1: "crash", 2: "fog", 3: "hazardousConditions", 4: "rain", 5: "ice", 6: "congestion",
                7: "laneClosure", 8: "roadClosure", 9: "roadwork", 10: "wind", 11: "flood", 14: "disabledVehicle"}
TOMTOM_SEVERITY = {1: "Minor", 2: "Moderate", 3: "Major", 4: "Major"}
# HERE incident type -> the same words; criticality -> severity.
HERE_KINDS = {"accident": "crash", "congestion": "congestion", "disabledVehicle": "disabledVehicle", "roadHazard": "hazardousConditions",
              "construction": "roadwork", "plannedEvent": "specialEvent", "massTransit": "massTransit", "otherNews": "incident",
              "weather": "weather", "roadClosure": "roadClosure", "laneRestriction": "laneClosure", "other": "incident"}
HERE_SEVERITY = {"critical": "Major", "major": "Major", "minor": "Minor", "low": "Minor"}

# EventSubType / EventType words -> the condition in plain words. Matched by
# lower-case substring, first hit wins; anything else is the sub type split
# into words ("policeActivity" -> "Police activity").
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


def condition(ev: dict) -> str:
    """"Crash", "Roadwork", "Road closed": the event in plain words."""
    kind = (ev.get("EventSubType") or ev.get("OriginalEventType") or ev.get("EventType") or "")
    low = kind.replace(" ", "").lower()
    for needle, word in CONDITIONS:
        if needle in low:
            return word
    if ev.get("IsFullClosure"):
        return "Road closed"
    return _words(kind) or "Incident"


def where(ev: dict) -> str:
    """The cross street or place from the description: "near Black Ankle Road"."""
    desc = ev.get("Description") or ""
    m = re.search(r"\b(at|near|between|before|after|past)\b\s+(.+?)(?:[.;]|$)", desc, flags=re.I)
    if not m:
        return ""
    place = m.group(2).strip()
    return f"{m.group(1).lower()} {place}" if len(place) <= 60 else f"{m.group(1).lower()} {place[:57]}..."


def _iso_epoch(value) -> float | None:
    """An ISO 8601 time from TomTom or HERE as Unix seconds, or None."""
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _midpoint(geometry: dict) -> tuple[float, float] | None:
    """(lat, lon) of a GeoJSON Point or the middle of a LineString."""
    coords = (geometry or {}).get("coordinates")
    if not coords:
        return None
    if (geometry or {}).get("type") == "Point":
        return float(coords[1]), float(coords[0])
    mid = coords[len(coords) // 2]
    return float(mid[1]), float(mid[0])


def in_north_carolina(lat: float, lon: float) -> bool:
    return NC_BOX[0] <= lat <= NC_BOX[1] and NC_BOX[2] <= lon <= NC_BOX[3]


def tomtom_events(data: dict) -> list[dict]:
    """TomTom incidents as DriveNC-shaped events."""
    out = []
    for inc in (data or {}).get("incidents") or []:
        props = inc.get("properties") or {}
        pt = _midpoint(inc.get("geometry") or {})
        if pt is None:
            continue
        cat = props.get("iconCategory")
        events = props.get("events") or []
        words = [e.get("description") for e in events if e.get("description")]
        roads = props.get("roadNumbers") or []
        road = roads[0] if roads else (props.get("from") or "")
        frm, to = props.get("from"), props.get("to")
        desc = ". ".join(dict.fromkeys(words)) if words else ""
        if frm and to:
            desc = f"{desc} between {frm} and {to}".strip()
        elif frm:
            desc = f"{desc} near {frm}".strip()
        delay = props.get("delay")
        mag = props.get("magnitudeOfDelay")
        closed = cat == 8 or mag == 4
        out.append({
            "ID": props.get("id"), "Organization": "TomTom", "RoadwayName": road or "the road", "DirectionOfTravel": "",
            "Description": desc or (TOMTOM_KINDS.get(cat, "incident")), "Reported": _iso_epoch(props.get("lastReportTime")),
            "StartDate": _iso_epoch(props.get("startTime")), "PlannedEndDate": _iso_epoch(props.get("endTime")),
            "LanesAffected": "Lane closed" if cat == 7 else "", "Latitude": pt[0], "Longitude": pt[1],
            "EventType": "closures" if closed else ("roadwork" if cat == 9 else "accidentsAndIncidents"),
            "EventSubType": TOMTOM_KINDS.get(cat, "incident"), "IsFullClosure": closed,
            "Severity": TOMTOM_SEVERITY.get(mag, ""), "Comment": f"Delay about {int(delay // 60)} min" if delay and delay >= 60 else "",
            "County": "", "Restrictions": {}, "DetourInstructions": "", "OriginalEventType": "",
            "Length": props.get("length"),
        })
    return out


def here_events(data: dict) -> list[dict]:
    """HERE v7 incidents as DriveNC-shaped events."""
    out = []
    for res in (data or {}).get("results") or []:
        d = res.get("incidentDetails") or {}
        loc = res.get("location") or {}
        links = ((loc.get("shape") or {}).get("links")) or []
        points = [p for l in links for p in (l.get("points") or [])]
        if not points:
            continue
        mid = points[len(points) // 2]
        kind = d.get("type") or "other"
        closed = bool(d.get("roadClosed")) or kind == "roadClosure"
        desc = ((d.get("description") or {}).get("value")) or ((d.get("summary") or {}).get("value")) or ""
        road = loc.get("description") or ""
        if not road and desc:
            m = re.search(r"\b(?:on|along)\s+([A-Z][\w .-]{1,40}?)(?:[,.;]| between | near | at |$)", desc)
            road = m.group(1).strip() if m else ""
        out.append({
            "ID": d.get("id"), "Organization": "HERE", "RoadwayName": road or "the road", "DirectionOfTravel": "",
            "Description": desc, "Reported": _iso_epoch(d.get("entryTime")),
            "StartDate": _iso_epoch(d.get("startTime")), "PlannedEndDate": _iso_epoch(d.get("endTime")),
            "LanesAffected": "Lane restriction" if kind == "laneRestriction" else "", "Latitude": float(mid["lat"]), "Longitude": float(mid["lng"]),
            "EventType": "closures" if closed else ("roadwork" if kind == "construction" else "accidentsAndIncidents"),
            "EventSubType": HERE_KINDS.get(kind, "incident"), "IsFullClosure": closed,
            "Severity": HERE_SEVERITY.get(d.get("criticality") or "", ""), "Comment": "",
            "County": "", "Restrictions": {}, "DetourInstructions": "", "OriginalEventType": "",
            "Length": loc.get("length"),
        })
    return out


def _ago(secs: float) -> str:
    secs = max(0, int(secs))
    if secs < 90:
        return "a minute ago"
    if secs < 3600:
        return f"{secs // 60} min ago"
    if secs < 86400:
        return f"{secs // 3600} h ago"
    return f"{secs // 86400} days ago"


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

    def provider(self) -> str:
        """The provider in force: the setting, or by location on auto."""
        s = self._settings()
        choice = str(s.get("provider") or "auto").lower()
        if choice in PROVIDERS and choice != "auto":
            return choice
        loc = self.cfg.location
        return "drivenc" if in_north_carolina(loc.lat, loc.lon) else "tomtom"

    def _fetch(self, provider: str, key: str, radius_mi: float) -> list[dict]:
        """One request to the provider, answered as DriveNC-shaped events.
        Raises requests exceptions and ValueError like the DriveNC path did."""
        loc = self.cfg.location
        if provider == "drivenc":
            r = self.session.get(EVENTS_URL, params={"key": key, "format": "json"}, timeout=20)
            r.raise_for_status()
            data = r.json()
            if not isinstance(data, list):
                raise ValueError((data or {}).get("message") if isinstance(data, dict) else str(data)[:80])
            return data
        if provider == "tomtom":
            dlat = radius_mi * 1.609344 / 111.32
            dlon = dlat / max(0.2, math.cos(math.radians(loc.lat)))
            bbox = f"{loc.lon - dlon:.4f},{loc.lat - dlat:.4f},{loc.lon + dlon:.4f},{loc.lat + dlat:.4f}"
            fields = ("{incidents{type,geometry{type,coordinates},properties{id,iconCategory,magnitudeOfDelay,"
                      "events{description,code,iconCategory},startTime,endTime,from,to,length,delay,roadNumbers,timeValidity,lastReportTime}}}")
            r = self.session.get(TOMTOM_URL, params={"key": key, "bbox": bbox, "fields": fields, "language": "en-US",
                                                     "timeValidityFilter": "present"}, timeout=20)
            r.raise_for_status()
            return tomtom_events(r.json())
        if provider == "here":
            r = self.session.get(HERE_URL, params={"apiKey": key, "in": f"circle:{loc.lat:.5f},{loc.lon:.5f};r={int(radius_mi * 1609.344)}",
                                                   "locationReferencing": "shape"}, timeout=20)
            r.raise_for_status()
            return here_events(r.json())
        raise ValueError(f"unknown traffic provider {provider!r}")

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
        self._next = time.time() + float(s.get("poll_s") or DEFAULT_POLL_S.get(provider, 600))
        key = (s.get("api_key") or "").strip()
        if not key:
            self._warn("traffic: no key for %s (sources.traffic.api_key); get a free one at %s",
                       PROVIDER_NAMES[provider], PROVIDER_LINKS[provider])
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
                self._warn("traffic: %s answered %s (a wrong key, or the free allowance is used up); trying again in an hour", PROVIDER_NAMES[provider], status)
            else:
                self._warn("traffic: %s feed failed: %s", PROVIDER_NAMES[provider], e)
            return {}
        except (requests.RequestException, ValueError) as e:
            self._warn("traffic: %s feed failed: %s", PROVIDER_NAMES[provider], e)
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
        what = condition(ev)
        road = ev.get("RoadwayName") or "the road"
        direction = ev.get("DirectionOfTravel") or ""
        if direction in ("Unknown", "All Directions", "Both Directions"):
            direction = ""
        bearing = compass(bearing_deg(loc.lat, loc.lon, ev["Latitude"], ev["Longitude"]))
        place = where(ev)
        start = ev.get("StartDate") or ev.get("Reported")
        end = ev.get("PlannedEndDate")
        lanes = ev.get("LanesAffected") or ""
        full = bool(ev.get("IsFullClosure"))
        closure = full or ev.get("EventType") in WARNING_TYPES or what in CLOSURE_WORDS
        ampm = lambda s: s.replace("AM", "am").replace("PM", "pm")
        fmt = lambda ts: ampm(datetime.fromtimestamp(ts, tz).strftime("%-I:%M%p")) if ts else ""
        fmt_day = lambda ts: ampm(datetime.fromtimestamp(ts, tz).strftime("%a %-d %b %-I:%M%p")) if ts else ""
        if end and end > now:
            phase = f"Expected to clear by {fmt(end) if end - now < 20 * 3600 else fmt_day(end)}"
        elif start:
            phase = f"Started {_ago(now - start)}"
        else:
            phase = ""
        detail = lanes or ("All lanes closed" if full else "") or (ev.get("Severity") if ev.get("Severity") not in (None, "", "Unknown") else "")
        rows: list[list[str]] = []

        def add(label, value):
            if value not in (None, "", [], {}):
                rows.append([label, str(value)])

        add("What", f"{what}{' (' + _words(ev.get('EventSubType')) + ')' if ev.get('EventSubType') and _words(ev['EventSubType']) != what else ''}")
        add("Road", f"{road} {direction}".strip())
        add("Where", f"{place[:1].upper() + place[1:] if place else ''}" if place else f"{dist_mi:.1f} mi {bearing} of here")
        add("Distance", f"{dist_mi:.1f} mi {bearing}")
        add("Description", ev.get("Description"))
        add("Lanes", lanes)
        add("Full closure", "yes" if full else None)
        add("Severity", ev.get("Severity") if ev.get("Severity") not in (None, "", "Unknown") else None)
        add("Started", fmt_day(start))
        add("Reported", fmt_day(ev.get("Reported")) if ev.get("Reported") and ev.get("Reported") != start else None)
        add("Last update", fmt_day(ev.get("LastUpdated")))
        add("Expected end", fmt_day(end))
        add("County", ev.get("County"))
        add("Comment", ev.get("Comment"))
        restr = ev.get("Restrictions") or {}
        if isinstance(restr, dict):
            units = {"Width": "ft", "Height": "ft", "Length": "ft", "Weight": "tons", "Speed": "mph"}
            add("Restrictions", ", ".join(f"{k.lower()} {v} {units.get(k, '')}".strip() for k, v in restr.items() if v))
        detour = ev.get("DetourInstructions")
        if isinstance(detour, list) and detour:
            add("Detour", " ".join(detour)[:400])
        elif isinstance(detour, str):
            add("Detour", detour[:400])
        add("Schedule", ev.get("RecurrenceSchedules") or ev.get("Recurrence"))
        add("Major event", ev.get("MajorEvent"))
        if ev.get("Length"):
            add("Stretch affected", f"{ev['Length'] / 1609.344:.1f} mi")
        org = ev.get("Organization") or ""
        if org in ("TomTom", "HERE"):
            add("Source", f"{org} traffic, incident {ev.get('ID')}")
        else:
            add("Source", f"NCDOT DriveNC ({org}), event {ev.get('ID')}" if org else f"NCDOT DriveNC, event {ev.get('ID')}")
        link = PROVIDER_LINKS["tomtom"] if org == "TomTom" else PROVIDER_LINKS["here"] if org == "HERE" else PROVIDER_LINKS["drivenc"]
        return {
            "kind": "traffic", "key": str(ev.get("ID")), "hold_s": HOLD_S, "priority": 1,
            "title": f"{what} on {road}",
            "subtitle": f"{road}{' ' + direction if direction else ''}{' ' + place if place else ''}, {dist_mi:.1f} mi {bearing}",
            "detail": detail, "detail2": f"started {fmt(start)}" if start else "",
            "route": "", "phase": phase, "tone": "warning" if closure else "info",
            "stats": "", "dst": round(dist_mi / MI_PER_NM, 2),
            "photo": "/static/sources/traffic.jpg", "photo_credit": "", "photo_link": link,
            "timer_mode": "age" if start else None, "timer_epoch": int(start) if start else None,
            "kind_label": "Traffic",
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
            "ID": "sim", "SourceId": "0", "Organization": "simulated", "RoadwayName": "Bypass",
            "DirectionOfTravel": "Eastbound",
            "Description": "Crash on the Bypass Eastbound near Exit 12 (Mill Road). 2 Right lanes closed.",
            "Reported": now - 420, "LastUpdated": now - 60, "StartDate": now - 420, "PlannedEndDate": now + 2400,
            "LanesAffected": "2 Right lanes closed", "Latitude": lat, "Longitude": lon,
            "EventType": "accidentsAndIncidents", "EventSubType": "crash", "IsFullClosure": False,
            "Severity": "Major", "Comment": "Expect delays", "County": "",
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
