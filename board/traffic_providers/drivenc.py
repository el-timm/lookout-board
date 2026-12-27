"""NCDOT DriveNC: the North Carolina DOT's incident feed, the richest source
for that state's roads (lanes, detours, restrictions).

`GET https://www.drivenc.gov/api/v2/get/event?key=<developer key>`, documented
at https://www.drivenc.gov/help/endpoint/event (index at
https://www.drivenc.gov/developers/doc). It returns a JSON list of every
current event statewide; there is no spatial filter, so the board filters by
distance itself. The old TIMS endpoint
(eapps.ncdot.gov/services/traffic-prod/v1/incidents) answers only with a
pointer to that page since 2026-05-27, and tims.ncdot.gov/tims/API is gone.

The key is free but required: sign up for a DriveNC account, log in, and
request the key on the developer page; without it the API answers
`{"message": "Invalid Key"}`. Throttling is ten calls a minute; the board
sends one request every poll_s (2 min by default). The feed's own event
shape is the one every other provider normalizes into (base.py docstring in
board/sources/traffic.py lists the fields).

The site's own map uses undocumented marker endpoints
(/map/mapIcons/Incidents, ids and coordinates only); the board does not
touch those.
"""

from __future__ import annotations

import requests

from board.i18n import t
from board.traffic_providers.base import Provider

EVENTS_URL = "https://www.drivenc.gov/api/v2/get/event"
# North Carolina, roughly: where DriveNC is the better feed.
NC_BOX = (33.8, 36.6, -84.4, -75.4)


def covers(lat: float, lon: float) -> bool:
    return NC_BOX[0] <= lat <= NC_BOX[1] and NC_BOX[2] <= lon <= NC_BOX[3]


def fetch(session: requests.Session, lat: float, lon: float, radius_mi: float, key: str) -> list[dict]:
    r = session.get(EVENTS_URL, params={"key": key, "format": "json"}, timeout=20)
    r.raise_for_status()
    data = r.json()
    if not isinstance(data, list):
        raise ValueError((data or {}).get("message") if isinstance(data, dict) else str(data)[:80])
    return data


def source_text(ev: dict) -> str:
    org = ev.get("Organization") or ""
    return t("NCDOT DriveNC ({org}), event {id}", org=org, id=ev.get("ID")) if org else t("NCDOT DriveNC, event {id}", id=ev.get("ID"))


PROVIDER = Provider(
    id="drivenc", name="NCDOT DriveNC", region="North Carolina", covers=covers,
    link="https://www.drivenc.gov/", poll_s=120, fetch=fetch, source_text=source_text,
    help="DriveNC knows North Carolina roads best (lanes, detours) but nothing beyond the state line; "
         "the free key comes from drivenc.gov (sign up, then request a key on its developer page).",
)
