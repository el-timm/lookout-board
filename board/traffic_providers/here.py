"""HERE's Traffic API v7 incidents, worldwide, free key from
platform.here.com, asked for a circle around the location."""

from __future__ import annotations

import re

import requests

from board.i18n import t
from board.traffic_providers.base import Provider, iso_epoch

URL = "https://data.traffic.hereapi.com/v7/incidents"
# HERE incident type -> the DriveNC sub type words; criticality -> severity.
KINDS = {"accident": "crash", "congestion": "congestion", "disabledVehicle": "disabledVehicle", "roadHazard": "hazardousConditions",
         "construction": "roadwork", "plannedEvent": "specialEvent", "massTransit": "massTransit", "otherNews": "incident",
         "weather": "weather", "roadClosure": "roadClosure", "laneRestriction": "laneClosure", "other": "incident"}
SEVERITY = {"critical": "Major", "major": "Major", "minor": "Minor", "low": "Minor"}


def events(data: dict) -> list[dict]:
    """HERE v7 incidents as DriveNC-shaped events."""
    out = []
    for res in (data or {}).get("results") or []:
        d = res.get("incidentDetails") or {}
        loc = res.get("location") or {}
        links = ((loc.get("shape") or {}).get("links")) or []
        points = [p for link in links for p in (link.get("points") or [])]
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
            "ID": d.get("id"), "Organization": "HERE", "RoadwayName": road or t("the road"), "DirectionOfTravel": "",
            "Description": desc, "Reported": iso_epoch(d.get("entryTime")),
            "StartDate": iso_epoch(d.get("startTime")), "PlannedEndDate": iso_epoch(d.get("endTime")),
            "LanesAffected": t("Lane restriction") if kind == "laneRestriction" else "", "Latitude": float(mid["lat"]), "Longitude": float(mid["lng"]),
            "EventType": "closures" if closed else ("roadwork" if kind == "construction" else "accidentsAndIncidents"),
            "EventSubType": KINDS.get(kind, "incident"), "IsFullClosure": closed,
            "Severity": SEVERITY.get(d.get("criticality") or "", ""), "Comment": "",
            "County": "", "Restrictions": {}, "DetourInstructions": "", "OriginalEventType": "",
            "Length": loc.get("length"),
        })
    return out


def fetch(session: requests.Session, lat: float, lon: float, radius_mi: float, key: str) -> list[dict]:
    r = session.get(URL, params={"apiKey": key, "in": f"circle:{lat:.5f},{lon:.5f};r={int(radius_mi * 1609.344)}",
                                 "locationReferencing": "shape"}, timeout=20)
    r.raise_for_status()
    return events(r.json())


PROVIDER = Provider(
    id="here", name="HERE", link="https://platform.here.com/", poll_s=600, fetch=fetch,
    help="HERE covers the world with a free key from platform.here.com.",
)
