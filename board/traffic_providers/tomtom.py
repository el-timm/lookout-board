"""TomTom's Traffic Incident Details API, worldwide, free key from
developer.tomtom.com. Asked for a bounding box around the location every
poll_s (10 min by default: the free allowance is quoted as 2,500 requests a
day on one TomTom page and monthly on another, so the board stays frugal;
the source backs off for an hour on a 429 or 403)."""

from __future__ import annotations

import math

import requests

from board.i18n import t
from board.traffic_providers.base import Provider, iso_epoch, midpoint

URL = "https://api.tomtom.com/traffic/services/5/incidentDetails"
# TomTom iconCategory -> the DriveNC sub type words the condition table knows.
KINDS = {0: "incident", 1: "crash", 2: "fog", 3: "hazardousConditions", 4: "rain", 5: "ice", 6: "congestion",
         7: "laneClosure", 8: "roadClosure", 9: "roadwork", 10: "wind", 11: "flood", 14: "disabledVehicle"}
SEVERITY = {1: "Minor", 2: "Moderate", 3: "Major", 4: "Major"}


def events(data: dict) -> list[dict]:
    """TomTom incidents as DriveNC-shaped events."""
    out = []
    for inc in (data or {}).get("incidents") or []:
        props = inc.get("properties") or {}
        pt = midpoint(inc.get("geometry") or {})
        if pt is None:
            continue
        cat = props.get("iconCategory")
        evs = props.get("events") or []
        words = [e.get("description") for e in evs if e.get("description")]
        roads = props.get("roadNumbers") or []
        road = roads[0] if roads else (props.get("from") or "")
        frm, to = props.get("from"), props.get("to")
        desc = ". ".join(dict.fromkeys(words)) if words else ""
        if frm and to:
            desc = t("{desc} between {a} and {b}", desc=desc, a=frm, b=to) if desc else t("between {a} and {b}", a=frm, b=to)
        elif frm:
            desc = t("{desc} near {place}", desc=desc, place=frm) if desc else t("near {place}", place=frm)
        delay = props.get("delay")
        mag = props.get("magnitudeOfDelay")
        closed = cat == 8 or mag == 4
        out.append({
            "ID": props.get("id"), "Organization": "TomTom", "RoadwayName": road or t("the road"), "DirectionOfTravel": "",
            "Description": desc or (KINDS.get(cat, "incident")), "Reported": iso_epoch(props.get("lastReportTime")),
            "StartDate": iso_epoch(props.get("startTime")), "PlannedEndDate": iso_epoch(props.get("endTime")),
            "LanesAffected": t("Lane closed") if cat == 7 else "", "Latitude": pt[0], "Longitude": pt[1],
            "EventType": "closures" if closed else ("roadwork" if cat == 9 else "accidentsAndIncidents"),
            "EventSubType": KINDS.get(cat, "incident"), "IsFullClosure": closed,
            "Severity": SEVERITY.get(mag, ""), "Comment": t("Delay about {min} min", min=int(delay // 60)) if delay and delay >= 60 else "",
            "County": "", "Restrictions": {}, "DetourInstructions": "", "OriginalEventType": "",
            "Length": props.get("length"),
        })
    return out


def fetch(session: requests.Session, lat: float, lon: float, radius_mi: float, key: str) -> list[dict]:
    dlat = radius_mi * 1.609344 / 111.32
    dlon = dlat / max(0.2, math.cos(math.radians(lat)))
    bbox = f"{lon - dlon:.4f},{lat - dlat:.4f},{lon + dlon:.4f},{lat + dlat:.4f}"
    fields = ("{incidents{type,geometry{type,coordinates},properties{id,iconCategory,magnitudeOfDelay,"
              "events{description,code,iconCategory},startTime,endTime,from,to,length,delay,roadNumbers,timeValidity,lastReportTime}}}")
    r = session.get(URL, params={"key": key, "bbox": bbox, "fields": fields, "language": "en-US",
                                 "timeValidityFilter": "present"}, timeout=20)
    r.raise_for_status()
    return events(r.json())


PROVIDER = Provider(
    id="tomtom", name="TomTom", link="https://developer.tomtom.com/", poll_s=600, fetch=fetch,
    help="TomTom covers the world with a free key from developer.tomtom.com.",
)
