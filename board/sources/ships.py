"""Ships and boats nearby, from the AIS receiver.

AIS (161.975 and 162.025 MHz) is what vessels broadcast about themselves:
name, position, speed, course, type and destination. Class A sets (big
ships) send every few seconds under way; class B sets (small craft, patrol
and working boats on a lake or river) every half minute or so. Reception is
line of sight at 162 MHz, so a lake a few miles off can be in range of a
window antenna. The board's `ais` receiver preset runs
AIS-catcher on a dongle, and this source reads AIS-catcher's own web server
on the local port the receiver manager assigned (`-N <port>`), every
`poll_s`, for vessels within `radius_nm` of the location. No network calls
leave the machine.

Two answers are understood, verified against AIS-catcher 0.71 on 2026-12-21:

* `/api/v1/vessels?near=<lat>,<lon>&radius_nm=<r>&sort=distance&view=full`,
  the documented read API, on when the server was started with `api on`
  (docs: docs/api/openapi.json and docs/api/reference.md in
  github.com/jvde-github/AIS-catcher-docs). `{"data": [...], "meta": {...}}`,
  one object per vessel: mmsi, name, callsign, destination, class (other,
  unknown, cargo, class_b, passenger, special, tanker, high_speed, fishing,
  plane, helicopter, base_station, aton, sart_epirb), ship_type (1 to 99),
  transponder_type (class_a, class_b, base_station, sar_aircraft, ...),
  country, lat, lon, distance_nm, bearing_deg, speed_kn, course_deg,
  heading_deg, nav_status (under_way_engine, at_anchor, not_under_command,
  restricted_manoeuvrability, constrained_by_draught, moored, aground,
  fishing, under_way_sailing, ... or null), validated (pending, yes, no),
  level_db, messages, last_seen (ISO date-time), age_s.
* `/api/ships.json`, the older list every `-N` server answers by default
  (Source/Services/UiFormat.cpp, `shipBody`): `{"count": N, "ships": [...]}`
  with mmsi, lat, lon (null when unknown), distance, bearing, level, count,
  heading, cog, speed (each left out when unknown), shiptype (the AIS code),
  mmsi_type, shipclass, msg_type (a bitmask of message types heard; bits 1
  to 3 are class A position reports, bits 18 and 19 class B), validated,
  country, status (the numeric navigational status), callsign, shipname,
  destination, repeat, last_signal (seconds ago, not an epoch).

The v1 form is tried first and remembered; a 404 or 401 falls back to the
older list. Both are turned into the same tile (docs/more-sources.md).
"""

from __future__ import annotations

import logging
import time
from datetime import datetime

import requests

from board.config import Config
from board.geo import bearing_deg, compass, haversine_nm
from board.i18n import t

log = logging.getLogger(__name__)

WARN_EVERY_S = 600                                        # a dead local port is logged every ten minutes, not every poll
PHOTO = "/static/sources/ship.jpg"
NOT_AVAILABLE = {None, 0, 0.0, 91, 91.0, 181, 181.0}      # AIS "position not available"
SPEED_NA = 102.3                                          # AIS "speed not available"
COURSE_NA = 360.0

# AIS ship and cargo type codes (ITU-R M.1371 table 53), the ones people meet; shown through t().
SHIP_TYPES = {
    20: "wing in ground craft", 30: "fishing vessel", 31: "tug, towing", 32: "tug, towing a long tow",
    33: "dredger", 34: "dive boat", 35: "military vessel", 36: "sailing vessel", 37: "pleasure craft",
    40: "high-speed craft", 50: "pilot boat", 51: "search and rescue vessel", 52: "tug", 53: "port tender",
    54: "anti-pollution vessel", 55: "law enforcement vessel", 58: "medical transport", 59: "non-combatant ship",
}
SHIP_TYPE_RANGES = ((60, 69, "passenger ship"), (70, 79, "cargo ship"), (80, 89, "tanker"), (90, 99, "other vessel"),
                    (40, 49, "high-speed craft"), (20, 29, "wing in ground craft"))
# Navigational status: the AIS code and the v1 API's word for it; the text is shown through t().
NAV_STATUS = {
    0: "under way using engine", 1: "at anchor", 2: "not under command", 3: "restricted maneuverability",
    4: "constrained by her draft", 5: "moored", 6: "aground", 7: "fishing", 8: "under way sailing",
    11: "towing astern", 12: "pushing ahead", 14: "AIS-SART active",
}
NAV_STATUS_WORDS = {
    "under_way_engine": 0, "at_anchor": 1, "not_under_command": 2, "restricted_manoeuvrability": 3,
    "constrained_by_draught": 4, "moored": 5, "aground": 6, "fishing": 7, "under_way_sailing": 8,
    "towing_astern": 11, "pushing_ahead": 12, "ais_sart_active": 14,
}
CLASS_WORDS = {"cargo": "cargo ship", "class_b": "small craft (class B)", "passenger": "passenger ship", "special": "special craft",
               "tanker": "tanker", "high_speed": "high-speed craft", "fishing": "fishing vessel", "plane": "search and rescue aircraft",
               "helicopter": "search and rescue helicopter", "base_station": "shore station", "aton": "aid to navigation",
               "sart_epirb": "distress beacon"}
CLASS_A_MASK = (1 << 1) | (1 << 2) | (1 << 3)
CLASS_B_MASK = (1 << 18) | (1 << 19)


def ship_type_text(code) -> str:
    try:
        code = int(code)
    except (TypeError, ValueError):
        return ""
    if code in SHIP_TYPES:
        return t(SHIP_TYPES[code])
    for lo, hi, text in SHIP_TYPE_RANGES:
        if lo <= code <= hi:
            return t(text)
    return ""


def nav_status_code(status) -> int | None:
    """The AIS navigational status code from either API's value, None when unknown."""
    if isinstance(status, str):
        status = NAV_STATUS_WORDS.get(status, status)
    try:
        return int(status)
    except (TypeError, ValueError):
        return None


def nav_status_text(status) -> str:
    code = nav_status_code(status)
    return t(NAV_STATUS[code]) if code in NAV_STATUS else ""


# Parts of vessel names that are initials, kept as broadcast.
ACRONYMS = {"USCG", "USCGC", "USS", "USNS", "NOAA", "NCWRC", "RV", "MV", "SS", "FV", "LNG", "LPG", "II", "III", "IV"}


def title_case(name: str) -> str:
    """AIS names arrive in upper case; "AUXILIARY 123" reads better as "Auxiliary 123"."""
    words = []
    for w in (name or "").strip().split():
        words.append(w if (w.isdigit() or len(w) <= 2 or w in ACRONYMS) else w[0].upper() + w[1:].lower())
    return " ".join(words)


class ShipSource:
    def __init__(self, cfg: Config, receivers=None):
        self.cfg = cfg
        self.receivers = receivers
        self.session = requests.Session()
        self.session.headers["User-Agent"] = cfg.enrich.user_agent if hasattr(cfg, "enrich") else "Lookout-board/0.1"
        self._next = 0.0
        self._v1: bool | None = None        # None: not tried yet; True: the v1 API answers; False: use the v0 list
        self._tiles: list[dict] = []
        self._warned = 0.0

    @property
    def settings(self) -> dict:
        return self.cfg.sources.get("ships", {}) or {}

    # Where to read ------------------------------------------------------------

    def _port(self) -> int | None:
        """The AIS receiver's local web port: from the manager when it runs an
        `ais` receiver that is up, else the explicit `port` setting."""
        if self.receivers is not None and self.receivers.state_of("ais") is not None:
            if not self.receivers.healthy("ais"):
                return None
            for r in self.receivers.status().get("receivers") or []:
                if r.get("listen") == "ais" and r.get("port"):
                    return int(r["port"])
            return None if self.settings.get("port") is None else int(self.settings["port"])
        port = self.settings.get("port")
        return int(port) if port else None

    # Polling --------------------------------------------------------------------

    def poll(self) -> dict:
        now = time.time()
        if now < self._next:
            return {}
        self._next = now + float(self.settings.get("poll_s", 5))
        try:
            port = self._port()
            if port is None:
                self._tiles = []
                return {}
            self._tiles = self._fetch_tiles(port, now)
            return {"tiles": self._tiles}
        except Exception as e:                  # never out of poll()
            if now - self._warned >= WARN_EVERY_S:
                self._warned = now
                log.warning("ships: poll failed: %s", e)
            self._tiles = []
            return {}

    def _fetch_tiles(self, port: int, now: float) -> list[dict]:
        loc = self.cfg.location
        radius = float(self.settings.get("radius_nm", 8))
        base = f"http://127.0.0.1:{port}"
        vessels: list[dict] = []
        if self._v1 is not False:
            try:
                r = self.session.get(f"{base}/api/v1/vessels", timeout=3,
                                     params={"near": f"{loc.lat:.5f},{loc.lon:.5f}", "radius_nm": radius,
                                             "sort": "distance", "view": "full", "limit": 100})
                if r.status_code in (401, 403, 404):
                    self._v1 = False
                else:
                    r.raise_for_status()
                    self._v1 = True
                    vessels = [self._from_v1(v, now) for v in (r.json().get("data") or [])]
            except requests.HTTPError:
                self._v1 = False                # answered, but not with the v1 API: use the older list from now on
            # A connection error decides nothing: the server may simply not be up yet.
        if self._v1 is False:
            r = self.session.get(f"{base}/api/ships.json", timeout=3)
            r.raise_for_status()
            data = r.json()
            ships = data.get("ships") if isinstance(data, dict) else data
            if isinstance(ships, dict):
                ships = list(ships.values())
            vessels = [self._from_v0(s, now) for s in (ships or [])]
        tiles = []
        for v in vessels:
            try:
                det = self._detection(v, now, radius)
            except (TypeError, ValueError, KeyError) as e:
                log.warning("ships: vessel %s skipped: %s", v.get("mmsi"), e)
                continue
            if det:
                tiles.append(det)
        return tiles

    # Both answers into one shape ----------------------------------------------------

    @staticmethod
    def _from_v1(v: dict, now: float) -> dict:
        last = v.get("last_seen")
        try:
            heard = datetime.fromisoformat(str(last).replace("Z", "+00:00")).timestamp() if last else now - float(v.get("age_s") or 0)
        except ValueError:
            heard = now - float(v.get("age_s") or 0)
        tt = v.get("transponder_type") or ""
        return {"mmsi": v.get("mmsi"), "name": v.get("name") or "", "callsign": v.get("callsign") or "",
                "destination": v.get("destination") or "", "type_code": v.get("ship_type"), "class_word": v.get("class") or "",
                "transponder": "A" if tt == "class_a" else "B" if tt == "class_b" else tt.replace("_", " "),
                "country": v.get("country") or "", "lat": v.get("lat"), "lon": v.get("lon"),
                "speed": v.get("speed_kn"), "course": v.get("course_deg"), "heading": v.get("heading_deg"),
                "status": v.get("nav_status"), "validated": v.get("validated"), "level": v.get("level_db"),
                "messages": v.get("messages"), "heard": heard}

    @staticmethod
    def _from_v0(s: dict, now: float) -> dict:
        msg = int(s.get("msg_type") or 0)
        transponder = "A" if msg & CLASS_A_MASK else "B" if msg & CLASS_B_MASK else ""
        validated = s.get("validated")
        validated = {1: "yes", 0: "pending", -1: "no"}.get(validated, validated)
        return {"mmsi": s.get("mmsi"), "name": s.get("shipname") or "", "callsign": s.get("callsign") or "",
                "destination": s.get("destination") or "", "type_code": s.get("shiptype"), "class_word": "",
                "transponder": transponder, "country": s.get("country") or "", "lat": s.get("lat"), "lon": s.get("lon"),
                "speed": s.get("speed"), "course": s.get("cog"), "heading": s.get("heading"),
                "status": s.get("status"), "validated": validated, "level": s.get("level"),
                "messages": s.get("count"), "heard": now - float(s.get("last_signal") or 0)}

    # One vessel -> one detection ------------------------------------------------------

    def _detection(self, v: dict, now: float, radius: float) -> dict | None:
        lat, lon = v.get("lat"), v.get("lon")
        if lat in NOT_AVAILABLE or lon in NOT_AVAILABLE or not v.get("mmsi"):
            return None
        lat, lon = float(lat), float(lon)
        if not (-90 < lat < 90 and -180 < lon < 180):
            return None
        loc = self.cfg.location
        nm = haversine_nm(loc.lat, loc.lon, lat, lon)
        if nm > radius:
            return None
        brg = compass(bearing_deg(loc.lat, loc.lon, lat, lon))
        metric = getattr(getattr(self.cfg, "weather", None), "units", "imperial") == "metric"
        dist = f"{nm * 1.852:.1f} km" if metric else f"{nm * 1.1508:.1f} mi"
        name = title_case(v.get("name") or "")
        mmsi = int(v["mmsi"])
        class_word = v.get("class_word") or ""
        kind_text = ship_type_text(v.get("type_code")) or (t(CLASS_WORDS[class_word]) if class_word in CLASS_WORDS else "")
        if not kind_text and v.get("transponder") == "B":
            kind_text = t("small craft")
        speed = v.get("speed")
        speed = None if speed is None or float(speed) >= SPEED_NA else float(speed)
        course = v.get("course")
        course = None if course is None or float(course) >= COURSE_NA else float(course)
        heading = v.get("heading")
        heading = None if heading is None or int(heading) >= 511 else int(heading)
        status_code = nav_status_code(v.get("status"))
        status_text = t(NAV_STATUS[status_code]) if status_code in NAV_STATUS else ""
        moving = speed is not None and speed >= 0.5
        if status_code in (1, 5, 6):            # at anchor, moored, aground: the status is the phase
            phase = status_text[:1].upper() + status_text[1:]
        elif moving:
            speed_text = f"{speed:.0f}"
            phase = t("Under way, {speed} kt heading {dir}", speed=speed_text, dir=compass(course)) if course is not None \
                else t("Under way, {speed} kt", speed=speed_text)
        elif status_text:
            phase = status_text[:1].upper() + status_text[1:]
        else:
            phase = t("Stopped") if speed is not None else t("Position report")
        if speed is None:
            detail = kind_text
        elif course is not None:
            detail = t("{speed} kt, course {dir}", speed=f"{speed:.1f}", dir=compass(course))
        else:
            detail = f"{speed:.1f} kt"
        heard = float(v.get("heard") or now)
        ago = int(max(0.0, now - heard))
        ago_text = t("just now") if ago < 10 else t("{n} s ago", n=ago) if ago < 90 else t("{n} min ago", n=ago // 60)
        destination = (v.get("destination") or "").strip()
        kind_cap = kind_text[:1].upper() + kind_text[1:] if kind_text else t("Vessel")
        subtitle = t("{kind}, bound for {destination}", kind=kind_cap, destination=title_case(destination)) if destination else kind_cap
        level = v.get("level")
        transponder = v.get("transponder") or ""
        class_text = t("A (a ship's set: fast reports)") if transponder == "A" \
            else t("B (a small craft's set: a report every half minute or so)") if transponder == "B" else transponder
        validated = v.get("validated") or ""
        check_text = t("position consistent with the one before") if validated == "yes" \
            else t("position did not check out") if validated == "no" \
            else t("not checked yet") if validated == "pending" else ""
        rows = [[t("Name"), name], [t("MMSI"), str(mmsi)], [t("Call sign"), (v.get("callsign") or "").strip()],
                [t("Flag"), v.get("country") or ""],
                [t("Class"), class_text],
                [t("Type"), t("{kind} (AIS type {code})", kind=kind_text, code=v["type_code"]) if v.get("type_code") else kind_text],
                [t("Status"), status_text], [t("Speed"), f"{speed:.1f} kt ({speed * 1.15078:.1f} mph)" if speed is not None else ""],
                [t("Course"), f"{course:.0f}° ({compass(course)})" if course is not None else ""],
                [t("Heading"), f"{heading}° ({compass(heading)})" if heading is not None else ""],
                [t("Destination"), title_case(destination)],
                [t("Distance"), t("{nm} nm ({mi} mi) to the {dir}", nm=f"{nm:.1f}", mi=f"{nm * 1.1508:.1f}", dir=brg)],
                [t("Position"), f"{lat:.4f}, {lon:.4f}"], [t("Last heard"), ago_text],
                [t("Position check"), check_text],
                [t("Signal level"), f"{float(level):.0f} dB" if level is not None else ""],
                [t("Messages heard"), str(v["messages"]) if v.get("messages") else ""],
                [t("Heard by"), t("the AIS receiver on 162 MHz")]]
        return {
            "kind": "ship", "kind_label": t("Ship"), "key": str(mmsi),
            "hold_s": float(self.settings.get("hold_s", 300)), "priority": 1,
            "title": name or t("MMSI {mmsi}", mmsi=mmsi), "subtitle": subtitle,
            "detail": detail, "detail2": t("{dist} {dir} of here", dist=dist, dir=brg),
            "route": "", "phase": phase, "tone": "info", "stats": "", "dst": round(nm, 1),
            "photo": PHOTO, "photo_credit": t("small boat, illustration"), "photo_link": None,
            "timer_mode": "age", "timer_epoch": heard,
            "map": {"lat": lat, "lon": lon, "track": course if course is not None else heading, "gs": speed, "dst": round(nm, 1)},
            "details": [[k, val] for k, val in rows if val],
        }

    # Debugging -------------------------------------------------------------------

    def simulate(self) -> dict | None:
        """A Coast Guard Auxiliary facility boat 4.5 nm west of the location,
        making 7 knots northbound, heard a few seconds ago."""
        import math
        now = time.time()
        loc = self.cfg.location
        lat = loc.lat
        lon = loc.lon - 4.5 / 60 / math.cos(math.radians(loc.lat))
        return self._detection({"mmsi": 338000123, "name": "AUXILIARY 123", "callsign": "", "destination": "",
                                "type_code": 51, "class_word": "class_b", "transponder": "B", "country": "US",
                                "lat": lat, "lon": lon, "speed": 7.0, "course": 0.0, "heading": 2,
                                "status": 0, "validated": "yes", "level": -21.0, "messages": 14, "heard": now - 8},
                               now, max(8.0, float(self.settings.get("radius_nm", 8))))
