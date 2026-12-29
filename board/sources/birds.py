"""Birds reported nearby, from eBird.

eBird's API (free key from https://ebird.org/api/keygen) lists recent
observations around a point. Reports are filed after the fact, so this is not
"a bird is passing now" but "someone saw this here recently"; the board treats
them as filler events, shown only when no aircraft or train is on it.

Each observation becomes a detection keyed by checklist and species, with the
species picture looked up on Wikipedia (lead image of the article for the
common name) and cached like every other photo.
"""

from __future__ import annotations

import logging
import re
import time
from datetime import datetime

import requests

from board import wiki
from board.clock import when_label
from board.config import Config
from board.i18n import t
from board.sun import local_tz

log = logging.getLogger(__name__)

EBIRD = "https://api.ebird.org/v2/data/obs/geo/recent"
COORDINATE = re.compile(r"-?\d{1,3}\.\d{3,}")    # a decimal latitude or longitude inside a place name


class BirdDetector:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.session = requests.Session()
        self.session.headers["User-Agent"] = cfg.enrich.user_agent
        self._next = 0.0
        self._seen: dict[str, float] = {}       # detection key -> when first reported to the tracker
        self._photos: dict[str, dict | None] = {}

    def poll(self) -> list[dict]:
        b = self.cfg.birds
        if not b.api_key or time.time() < self._next:
            return []
        self._next = time.time() + b.poll_s
        try:
            r = self.session.get(EBIRD, params={
                "lat": round(self.cfg.location.lat, 4), "lng": round(self.cfg.location.lon, 4),
                "dist": b.radius_km, "back": b.back_days, "maxResults": 50, "includeProvisional": "true",
            }, headers={"X-eBirdApiToken": b.api_key}, timeout=20)
            r.raise_for_status()
            obs = r.json()
        except (requests.RequestException, ValueError) as e:
            log.warning("ebird fetch failed: %s", e)
            return []
        now = time.time()
        # Forget keys older than two days so the map does not grow forever.
        self._seen = {k: ts for k, ts in self._seen.items() if now - ts < 2 * 86400}
        out = []
        for o in sorted(obs, key=lambda o: o.get("obsDt", ""), reverse=True):
            key = f"{o.get('subId')}-{o.get('speciesCode')}"
            if key in self._seen:
                continue
            self._seen[key] = now
            out.append(self._detection(o))
            if len(out) >= b.max_new_per_poll:
                break
        return out

    def _detection(self, o: dict) -> dict:
        # eBird stamps observations in the local time of the place, which is the
        # board's location. The caption is recomputed whenever the card is drawn
        # (board/clock.py); the text here is only the fallback for a stamp that
        # did not parse, and the first value the board shows.
        when = o.get("obsDt", "")
        obs_ts = None
        tz = local_tz(self.cfg)
        try:
            dt = datetime.strptime(when, "%Y-%m-%d %H:%M").replace(tzinfo=tz)
            obs_ts = dt.timestamp()
            when_text = when_label(obs_ts, self.cfg)
        except ValueError:
            try:                                # a checklist without a time: the date only, placed at noon
                dt = datetime.strptime(when, "%Y-%m-%d").replace(hour=12, tzinfo=tz)
                obs_ts = dt.timestamp()
                when_text = when_label(obs_ts, self.cfg, with_clock=False)
            except ValueError:
                when_text = when
        name = o.get("comName") or o.get("speciesCode") or t("bird")
        # eBird place names often end in the state, country and coordinates:
        # "123 Main Street, Springfield, Illinois, US (39.781, -89.650)", and a
        # personal location is sometimes nothing but coordinates: "NC 35.766, -78.865".
        where = re.sub(r"\s*\([^)]*\)\s*$", "", o.get("locName") or "")
        parts = [x.strip() for x in where.split(",") if x.strip()]
        if len(parts) >= 3 and parts[-1] in ("US", "USA"):
            parts = parts[:-2]
        parts = [p for p in parts if not COORDINATE.search(p)]    # never half a coordinate
        where = ", ".join(parts) or None
        # A hotspot name ("Lake Crabtree County Park", "Bond Park--Lake Trail")
        # is kept, trimmed to the place itself. Anything that is not a place
        # name (a private location, which is usually someone's home; a street
        # address; a rare-bird "stakeout" hotspot; coordinates) becomes the
        # neighborhood it sits in, from OpenStreetMap: the right grain, and
        # never an address. With no name at all the card says "seen nearby";
        # the distance and bearing on it still say where.
        not_a_place = bool(o.get("locationPrivate")) or not where or re.match(r"^\d+\s", where) or \
            re.search(r"\bstakeout\b", where, re.I) or where.upper().startswith("HOME")
        if not_a_place and o.get("lat") is not None:
            from board.locate import place_name
            where = place_name(o["lat"], o["lng"]) or (parts[-1] if len(parts) > 1 else None)
        elif where:
            where = where.split("--")[0].split(",")[0].strip()      # "Bond Park--Lake Trail", "Hemlock Bluffs, Cary" -> the place
        d = {
            "key": f"{o.get('subId')}-{o.get('speciesCode')}",
            "source": "ebird",
            "name": name,
            "sci_name": o.get("sciName"),
            "count": o.get("howMany"),
            "where": where,
            "when": when_text,
            "obs_ts": obs_ts,
            "lat": o.get("lat"), "lon": o.get("lng"),
            "link": f"https://ebird.org/checklist/{o.get('subId')}" if o.get("subId") else None,
        }
        d.update(self._photo(name) or {})
        return d

    def _photo(self, common_name: str) -> dict | None:
        """Wikipedia's lead image for the species, found once per species."""
        if common_name in self._photos:
            return self._photos[common_name]
        result = wiki.lead_image(self.session, common_name)
        self._photos[common_name] = result
        return result
