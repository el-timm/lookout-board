"""Follow a flight, the way a flight tracker does: someone at home watches a
family member's flight and knows when to leave for the airport.

Flights are added from the kiosk (the corner button) or the Aircraft settings
page, by flight number or by searching a route on a date, and kept in
.cache/flights.json across restarts. Each one is a Next up row while it is
hours out, a sticky tile (priority 0, the "onboard" view: route map, landing
countdown, delay, gate) from the moment it leaves the gate until a while
after it lands, then a one-line mention in the bottom bar until it is
removed or three hours have passed.

Where the facts come from:

- FlightAware AeroAPI (the key on the Lookups page): the schedule, gates,
  delays, the estimated landing, and the route search. $0.005 per status
  call and $0.02 per schedule search on the Personal tier, inside its $5 a
  month free credit; about a quarter per followed flight at the cadence here.
  Every call goes through AeroApi, which keeps a monthly count.
- The public ADS-B feeds (adsb.lol, adsb.fi), by callsign, free: the position,
  altitude and speed every 30 s while it flies. AeroAPI's own position only
  when the feeds have not seen it for ten minutes (over the ocean).
- adsbdb, free: a flight number to its ICAO callsign, airline and route.
- OurAirports (the file the move flow already caches): airport codes, names
  and coordinates, for the route map and the airport typeahead.

Without a key the board still follows a flight number: the tile appears once
the aircraft is in the air, with position, speed and distance to go, and
landing is worked out from the feed. No scheduled times, gates or searches.
"""

from __future__ import annotations

import csv
import json
import logging
import math
import os
import re
import threading
import time
import uuid
from datetime import date as _date, datetime, timedelta, timezone
from pathlib import Path

import requests

from board.config import Config
from board.geo import bearing_deg, compass, haversine_nm
from board.i18n import t
from board.sun import local_tz

log = logging.getLogger(__name__)

AEROAPI = "https://aeroapi.flightaware.com/aeroapi"
# Per result set on the Personal tier (flightaware.com/aeroapi, December 2026),
# for the estimate on the Lookups page; the bill itself is FlightAware's.
AEROAPI_PRICES = {"flights": 0.005, "schedules": 0.02, "position": 0.005}
FEED_CALLSIGN_URLS = ["https://api.adsb.lol/v2/callsign/{cs}", "https://opendata.adsb.fi/api/v2/callsign/{cs}"]
ADSBDB = "https://api.adsbdb.com/v0"

# How often AeroAPI is asked, by what the flight is doing (seconds).
STATUS_FAR_S = 1800          # scheduled, departure more than two hours away
STATUS_NEAR_S = 600          # within two hours of departure, or in the air
STATUS_CLOSE_S = 300         # taxiing, the last twenty minutes, landed but not at the gate
POSITION_S = 30              # the free feeds while it flies
FEED_WATCH_S = 60            # the free feeds while waiting for a flight to appear (no key, or close to departure)
FEED_BACKOFF_S = 120         # after the feeds failed or answered 429: they allow about a request a second per address
POSITION_FALLBACK_S = 600    # AeroAPI's position when the feeds have gone quiet this long
LANDED_FEED_GAP_S = 120      # no key: low near the destination and gone from the feeds this long means landed
REMOVE_AFTER_LANDING_S = 3 * 3600
NEVER_SEEN_S = 36 * 3600     # followed but never departed: dropped this long after its departure (or when it was added)
TRAIL_MAX = 240
SIM_HEX = "ac3aa8"           # the Southwest 737 MAX the other simulations use (N8873S)
# The simulation runs the whole life of a flight in about four minutes: the
# last stretch flown at this many times real speed, a short landed hold, then
# the line in the bar, then gone.
SIM_SPEEDUP = 12
SIM_HOLD_S = 60
SIM_LINE_S = 60
STATES = ("scheduled", "taxiing", "airborne", "landed", "at_gate", "cancelled")


# AeroAPI ----------------------------------------------------------------------

class AeroApi:
    """One door to FlightAware: the key, the requests, and a count of them by
    month, so the Lookups page can say what this month has cost."""

    def __init__(self, cfg: Config, session: requests.Session):
        self.cfg = cfg
        self.session = session
        self.usage_path = Path(cfg.enrich.cache_dir) / "aeroapi-usage.json"
        self.lock = threading.Lock()
        try:
            self._usage = json.loads(self.usage_path.read_text())
        except (OSError, ValueError):
            self._usage = {}

    @property
    def key(self) -> str:
        return (self.cfg.enrich.aeroapi_key or "").strip()

    def enabled(self) -> bool:
        return bool(self.key)

    def get(self, path: str, params: dict | None = None, kind: str = "flights", timeout: float = 10) -> dict | None:
        """The JSON for one GET; {} for a 404; None when there is no key or the
        call failed (logged). Every call that reached FlightAware is counted."""
        if not self.key:
            return None
        try:
            r = self.session.get(AEROAPI + path, headers={"x-apikey": self.key}, params=params or {}, timeout=timeout)
            self._count(kind)
            if r.status_code == 404:
                return {}
            r.raise_for_status()
            return r.json()
        except (requests.RequestException, ValueError) as e:
            log.warning("aeroapi %s failed: %s", path, e)
            return None

    def _count(self, kind: str) -> None:
        month = time.strftime("%Y-%m")
        with self.lock:
            u = self._usage
            if u.get("month") != month:
                u.clear()
                u.update({"month": month, "calls": 0, "usd": 0.0, "by": {}})
            u["calls"] = u.get("calls", 0) + 1
            u["usd"] = round(u.get("usd", 0.0) + AEROAPI_PRICES.get(kind, 0.005), 4)
            u.setdefault("by", {})[kind] = u["by"].get(kind, 0) + 1
            try:
                self.usage_path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.usage_path.with_suffix(".json.tmp")
                tmp.write_text(json.dumps(u))
                os.replace(tmp, self.usage_path)
            except OSError:
                pass

    def usage(self) -> dict:
        """{"month", "calls", "usd", "by"} for this month (zeros when none)."""
        with self.lock:
            u = dict(self._usage)
        if u.get("month") != time.strftime("%Y-%m"):
            return {"month": time.strftime("%Y-%m"), "calls": 0, "usd": 0.0, "by": {}}
        return u


# Airports ---------------------------------------------------------------------

class AirportIndex:
    """Airports with a code or scheduled service, from the OurAirports file
    the move flow caches, loaded on first use: codes to coordinates for the
    route map, and a search for the dialog's From and To fields."""

    KINDS = {"large_airport": 0, "medium_airport": 1, "small_airport": 2}

    def __init__(self):
        self._rows: list[dict] | None = None
        self._by_code: dict[str, dict] = {}
        self._lock = threading.Lock()

    def _ensure(self) -> None:
        with self._lock:
            if self._rows is not None:
                return
            rows: list[dict] = []
            try:
                from board.locate import OURAIRPORTS, _cached_csv
                with open(_cached_csv(OURAIRPORTS, "airports.csv"), encoding="utf-8") as fp:
                    for r in csv.DictReader(fp):
                        kind = r["type"]
                        if kind not in self.KINDS:
                            continue
                        iata = (r["iata_code"] or "").strip().upper()
                        scheduled = r["scheduled_service"] == "yes"
                        if not iata and not scheduled:
                            continue
                        try:
                            lat, lon = float(r["latitude_deg"]), float(r["longitude_deg"])
                        except ValueError:
                            continue
                        rows.append({"icao": r["ident"].strip().upper(), "iata": iata, "name": r["name"], "city": r["municipality"],
                                     "lat": round(lat, 4), "lon": round(lon, 4), "country": r["iso_country"],
                                     "region": (r["iso_region"] or "").split("-")[-1],
                                     "rank": self.KINDS[kind] + (0 if scheduled else 3)})
            except (OSError, requests.RequestException, KeyError) as e:
                log.warning("airport index unavailable: %s", e)
            by: dict[str, dict] = {}
            for a in sorted(rows, key=lambda a: a["rank"]):
                by.setdefault(a["icao"], a)
                if a["iata"]:
                    by.setdefault(a["iata"], a)
            self._rows, self._by_code = rows, by

    def by_code(self, code: str | None) -> dict | None:
        code = (code or "").strip().upper()
        if not code:
            return None
        self._ensure()
        a = self._by_code.get(code)
        if a is None and len(code) == 3:
            a = self._by_code.get("K" + code)          # a US three-letter code written without its K
        return a

    def search(self, q: str, limit: int = 8) -> list[dict]:
        """Airports matching a code, a city or a name, best first."""
        q = (q or "").strip()
        if not q:
            return []
        self._ensure()
        ql = q.lower()
        out: list[tuple[tuple, dict]] = []
        exact = self.by_code(q)
        for a in self._rows or []:
            if a is exact:
                continue
            name, city = a["name"].lower(), (a["city"] or "").lower()
            if city.startswith(ql):
                score = 0
            elif name.startswith(ql):
                score = 1
            elif len(ql) >= 3 and (f" {ql}" in f" {city}" or f" {ql}" in f" {name}"):
                score = 2
            else:
                continue
            out.append(((score, a["rank"], a["name"]), a))
        out.sort(key=lambda x: x[0])
        hits = ([exact] if exact else []) + [a for _, a in out]
        return hits[:limit]

    @staticmethod
    def code(a: dict | None) -> str:
        return (a or {}).get("iata") or (a or {}).get("icao") or ""


# Helpers ----------------------------------------------------------------------

def _epoch(iso: str | None) -> float | None:
    if not iso:
        return None
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _first(*vals):
    for v in vals:
        if v:
            return v
    return None


def _display_ident(iata: str | None, icao: str | None) -> str:
    """"WN 3012": the form on a ticket, with a space before the number."""
    for ident in (iata, icao):
        ident = (ident or "").upper()
        # An ICAO airline code is three letters; an IATA code two characters,
        # one of them a letter (WN, 9E, B6). Then the number.
        m = re.match(r"^([A-Z]{3})(\d{1,4}[A-Z]?)$", ident) or re.match(r"^((?=[A-Z0-9]*[A-Z])[A-Z0-9]{2})(\d{1,4}[A-Z]?)$", ident)
        if m:
            return f"{m.group(1)} {m.group(2)}"
    return (iata or icao or "").upper()


def _gc_point(lat1: float, lon1: float, lat2: float, lon2: float, frac: float) -> tuple[float, float]:
    """The point `frac` of the way along the great circle from 1 to 2."""
    p1, l1, p2, l2 = map(math.radians, (lat1, lon1, lat2, lon2))
    d = 2 * math.asin(math.sqrt(math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin((l2 - l1) / 2) ** 2))
    if d < 1e-9:
        return lat1, lon1
    a, b = math.sin((1 - frac) * d) / math.sin(d), math.sin(frac * d) / math.sin(d)
    x = a * math.cos(p1) * math.cos(l1) + b * math.cos(p2) * math.cos(l2)
    y = a * math.cos(p1) * math.sin(l1) + b * math.cos(p2) * math.sin(l2)
    z = a * math.sin(p1) + b * math.sin(p2)
    return math.degrees(math.atan2(z, math.sqrt(x * x + y * y))), math.degrees(math.atan2(y, x))


# The follower -----------------------------------------------------------------

class FlightFollower:
    def __init__(self, cfg: Config, enricher):
        self.cfg = cfg
        self.enricher = enricher
        self.aero: AeroApi = enricher.aero
        self.session = enricher.session
        self.airports = AirportIndex()
        self.path = Path(cfg.enrich.cache_dir) / "flights.json"
        self.lock = threading.RLock()
        self.flights: dict[str, dict] = {}
        self._gone: list[str] = []          # event keys the loop should drop now (unfollowed, hold over)
        self._feed_index = 0
        self._dirty = False
        self._budget = {"status": 0, "position": 0}
        # Set by the loop while nobody is watching (display.quiet_after_min):
        # status calls three times as far apart, positions every five minutes.
        self.quiet = False
        self._load()

    # Settings -------------------------------------------------------------

    @property
    def settings(self):
        return self.cfg.flights

    def has_key(self) -> bool:
        return self.aero.enabled()

    def _tz(self):
        return local_tz(self.cfg)

    def _clock(self, epoch: float | None) -> str:
        if not epoch:
            return ""
        return datetime.fromtimestamp(epoch, self._tz()).strftime("%-I:%M%p").lower()

    def _day(self, epoch: float | None) -> str:
        if not epoch:
            return ""
        return datetime.fromtimestamp(epoch, self._tz()).strftime("%a %b %-d")

    def _local_date(self, when: str | None) -> _date:
        """A date from the dialog: blank or "0" is today, "1" tomorrow, "2" the
        day after, else YYYY-MM-DD; all in the board's zone."""
        today = datetime.now(self._tz()).date()
        s = (when or "").strip()
        if s in ("", "0", "today"):
            return today
        if s in ("1", "+1", "tomorrow"):
            return today + timedelta(days=1)
        if s in ("2", "+2"):
            return today + timedelta(days=2)
        try:
            return _date.fromisoformat(s)
        except ValueError:
            return today

    def _day_bounds(self, d: _date) -> tuple[str, str]:
        """ISO datetimes (UTC) for the local day, for AeroAPI's start and end."""
        tz = self._tz()
        start = datetime.combine(d, datetime.min.time(), tz)
        iso = lambda x: x.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        return iso(start), iso(start + timedelta(days=1))

    # Persistence -------------------------------------------------------------

    def _load(self) -> None:
        try:
            data = json.loads(self.path.read_text())
        except (OSError, ValueError):
            return
        now = time.time()
        for rec in data.get("flights") or []:
            if not isinstance(rec, dict) or not rec.get("id") or rec.get("simulated"):
                continue
            rec["state"] = self._derive_state(rec)
            rec["next_status"] = now
            rec["next_pos"] = now
            self.flights[rec["id"]] = rec
        if self.flights:
            log.info("following %d flight%s from %s", len(self.flights), "s" if len(self.flights) != 1 else "", self.path)

    def _write(self) -> None:
        with self.lock:
            recs = [r for r in self.flights.values() if not r.get("simulated")]
            body = json.dumps({"flights": recs})
            self._dirty = False
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".json.tmp")
            tmp.write_text(body)
            os.replace(tmp, self.path)
        except OSError as e:
            log.warning("could not save the followed flights: %s", e)

    # Lookups (the web thread) ----------------------------------------------------

    @staticmethod
    def normalise_ident(text: str) -> str:
        return re.sub(r"[\s\-\.]", "", (text or "")).upper()

    def _adsbdb_route(self, ident: str) -> dict:
        """adsbdb's record for a flight number in either form: the ICAO
        callsign, the airline and the usual route. Cached a day like the
        enricher's own route lookups (same file)."""
        d = self.enricher._cached(f"route-{ident}", lambda: self.enricher._get_json(f"{ADSBDB}/callsign/{ident}"))
        fr = (d or {}).get("response", {})
        fr = fr.get("flightroute") if isinstance(fr, dict) else None
        return fr or {}

    def _airline_name(self, code: str | None) -> str:
        if not code:
            return ""
        d = self.enricher._cached(f"airline-{code}", lambda: self.enricher._get_json(f"{ADSBDB}/airline/{code}"))
        rows = (d or {}).get("response") or []
        if isinstance(rows, list) and rows and isinstance(rows[0], dict):
            return rows[0].get("name") or ""
        return ""

    def _airport(self, code_icao: str | None, code_iata: str | None, city: str | None = None, name: str | None = None,
                 lat=None, lon=None, tz: str | None = None) -> dict:
        """One end of a flight, with coordinates from the index when the
        source gave none (AeroAPI's flight record has codes and a city only)."""
        known = self.airports.by_code(code_icao) or self.airports.by_code(code_iata) or {}
        return {"code": code_iata or known.get("iata") or code_icao or known.get("icao") or "",
                "iata": code_iata or known.get("iata") or "", "icao": code_icao or known.get("icao") or "",
                "city": city or known.get("city") or "", "name": name or known.get("name") or "",
                "lat": lat if lat is not None else known.get("lat"), "lon": lon if lon is not None else known.get("lon"),
                "tz": tz or ""}

    def _from_aeroapi(self, f: dict) -> dict:
        """The parts of an AeroAPI flight record the board keeps."""
        o, d = f.get("origin") or {}, f.get("destination") or {}
        times = lambda prefix: {leg: _epoch(f.get(f"{prefix}_{leg}")) for leg in ("out", "off", "on", "in")}
        rec = {
            "fa_flight_id": f.get("fa_flight_id"),
            "ident_iata": f.get("ident_iata") or "", "ident_icao": f.get("ident_icao") or "",
            "callsign": f.get("ident_icao") or f.get("ident") or "",
            "airline_icao": f.get("operator_icao") or f.get("operator") or "", "airline_iata": f.get("operator_iata") or "",
            "flight_number": f.get("flight_number") or "",
            "origin": self._airport(o.get("code_icao"), o.get("code_iata"), o.get("city"), o.get("name"), tz=o.get("timezone")),
            "destination": self._airport(d.get("code_icao"), d.get("code_iata"), d.get("city"), d.get("name"), tz=d.get("timezone")),
            "sched": times("scheduled"), "est": times("estimated"), "act": times("actual"),
            "status_text": f.get("status") or "", "cancelled": bool(f.get("cancelled")), "diverted": bool(f.get("diverted")),
            "progress_api": f.get("progress_percent"),
            "gate_origin": f.get("gate_origin") or "", "gate_dest": f.get("gate_destination") or "",
            "terminal_origin": f.get("terminal_origin") or "", "terminal_dest": f.get("terminal_destination") or "",
            "baggage": f.get("baggage_claim") or "",
            "registration": f.get("registration") or "", "type": f.get("aircraft_type") or "",
            "departure_delay_s": f.get("departure_delay"), "arrival_delay_s": f.get("arrival_delay"),
            "source": "aeroapi", "status_at": time.time(),
        }
        rec["airline"] = self._airline_name(rec["airline_icao"] or rec["airline_iata"])
        return rec

    def _candidate(self, rec: dict, extra: dict | None = None) -> dict:
        """A row for the dialog's result lists and the followed list."""
        o, d = rec.get("origin") or {}, rec.get("destination") or {}
        departs = _first((rec.get("act") or {}).get("out"), self._departs_epoch(rec))
        lands = _first((rec.get("act") or {}).get("on"), (rec.get("est") or {}).get("on"), (rec.get("sched") or {}).get("on"),
                       (rec.get("sched") or {}).get("in"))
        phase, tone = self._phase(rec, time.time())
        row = {"id": rec.get("id"), "fa_flight_id": rec.get("fa_flight_id"),
               "title": _display_ident(rec.get("ident_iata"), rec.get("ident_icao")),
               "ident_iata": rec.get("ident_iata") or "", "ident_icao": rec.get("ident_icao") or "",
               "airline": rec.get("airline") or "", "route": f"{o.get('city') or o.get('code')} > {d.get('city') or d.get('code')}",
               "codes": f"{o.get('code')} > {d.get('code')}",
               "departs": self._clock(departs), "lands": self._clock(lands), "day": self._day(departs),
               "departs_epoch": departs, "lands_epoch": lands,
               "status": phase, "tone": tone, "state": rec.get("state") or self._derive_state(rec),
               "followed": bool(rec.get("id")) and rec.get("id") in self.flights}
        if extra:
            row.update(extra)
        return row

    def _already(self, fa_flight_id: str | None, ident_icao: str | None = None, day: str | None = None) -> dict | None:
        with self.lock:
            for rec in self.flights.values():
                if fa_flight_id and rec.get("fa_flight_id") == fa_flight_id:
                    return rec
                if not fa_flight_id and ident_icao and rec.get("ident_icao") == ident_icao and rec.get("day") == day:
                    return rec
        return None

    def lookup(self, ident: str, when: str | None = None) -> tuple[list[dict], str]:
        """The legs a flight number flies on a day, as candidate rows, and a
        message when there are none. Without a key: one row from adsbdb."""
        ident = self.normalise_ident(ident)
        if not re.match(r"^[A-Z0-9]{3,8}$", ident):
            return [], t("Type a flight number, such as WN 3012 or SWA3012.")
        day = self._local_date(when)
        route = self._adsbdb_route(ident)
        icao = (route.get("callsign_icao") or "").upper() or ident
        if self.has_key():
            start, end = self._day_bounds(day)
            d = self.aero.get(f"/flights/{icao}", {"ident_type": "designator", "start": start, "end": end, "max_pages": 1})
            if d is None:
                return [], t("FlightAware did not answer. Try again in a moment.")
            flights = d.get("flights") or []
            if not flights and icao != ident:
                d = self.aero.get(f"/flights/{ident}", {"ident_type": "designator", "start": start, "end": end, "max_pages": 1})
                flights = (d or {}).get("flights") or []
            if not flights:
                return [], t("No {ident} on {day}. Check the number and the date.", ident=_display_ident(ident, icao), day=day.strftime("%a %b %-d"))
            recs = [self._from_aeroapi(f) for f in flights]
            recs.sort(key=lambda r: (r["sched"].get("out") or r["sched"].get("off") or 0))
            out = []
            for rec in recs:
                hit = self._already(rec["fa_flight_id"])
                out.append(self._candidate(rec, {"followed": bool(hit), "id": hit["id"] if hit else None}))
            return out, ""
        if not route:
            return [], t("No flight found for {ident}. Check the number.", ident=ident)
        rec = self._free_record(ident, route)
        fix = self._feed_fix(rec["callsign"])
        hit = self._already(None, rec["ident_icao"], day.isoformat())
        note = (t("In the air now. Usual route shown; no times without a FlightAware key.") if fix
                else t("Not in the air yet; the board will watch for it. Usual route shown; no times without a FlightAware key."))
        return [self._candidate(rec, {"followed": bool(hit), "id": hit["id"] if hit else None, "status": note, "day": day.strftime("%a %b %-d")})], ""

    def _free_record(self, ident: str, route: dict) -> dict:
        """What adsbdb knows about a flight number, as a record with no times."""
        o, d = route.get("origin") or {}, route.get("destination") or {}
        al = route.get("airline") or {}
        return {"fa_flight_id": None,
                "ident_iata": (route.get("callsign_iata") or "").upper(), "ident_icao": (route.get("callsign_icao") or ident).upper(),
                "callsign": (route.get("callsign_icao") or ident).upper(),
                "airline": al.get("name") or "", "airline_icao": al.get("icao") or "", "airline_iata": al.get("iata") or "",
                "flight_number": re.sub(r"^[A-Z]+", "", ident),
                "origin": self._airport(o.get("icao_code"), o.get("iata_code"), o.get("municipality"), o.get("name"), o.get("latitude"), o.get("longitude")),
                "destination": self._airport(d.get("icao_code"), d.get("iata_code"), d.get("municipality"), d.get("name"), d.get("latitude"), d.get("longitude")),
                "sched": {}, "est": {}, "act": {}, "status_text": "", "cancelled": False, "diverted": False,
                "gate_origin": "", "gate_dest": "", "terminal_origin": "", "terminal_dest": "", "baggage": "",
                "registration": "", "type": "", "source": "free"}

    def search(self, origin: str, destination: str, when: str | None = None) -> tuple[list[dict], str]:
        """Scheduled flights between two airports on a day (AeroAPI schedules)."""
        if not self.has_key():
            return [], t("Searching by route needs a FlightAware AeroAPI key (Settings > Lookups and photos).")
        o = self.airports.by_code(origin) or next(iter(self.airports.search(origin, 1)), None)
        d = self.airports.by_code(destination) or next(iter(self.airports.search(destination, 1)), None)
        if not o or not d:
            return [], t("Name both airports: a code (RDU) or a city.")
        day = self._local_date(when)
        start, end = self._day_bounds(day)
        resp = self.aero.get(f"/schedules/{start}/{end}", {"origin": o["icao"], "destination": d["icao"],
                                                             "include_codeshares": "false", "max_pages": 2}, kind="schedules")
        if resp is None:
            return [], t("FlightAware did not answer. Try again in a moment.")
        items = resp.get("scheduled") or []
        if not items:
            return [], t("No flights from {origin} to {destination} on {day}.", origin=AirportIndex.code(o), destination=AirportIndex.code(d), day=day.strftime("%a %b %-d"))
        out = []
        for it in sorted(items, key=lambda x: x.get("scheduled_out") or ""):
            rec = {"fa_flight_id": it.get("fa_flight_id"), "ident_iata": it.get("ident_iata") or "", "ident_icao": it.get("ident_icao") or "",
                   "callsign": it.get("ident_icao") or it.get("ident") or "",
                   "airline": self._airline_name((it.get("ident_icao") or "")[:3]), "flight_number": re.sub(r"^[A-Z]+", "", it.get("ident_iata") or it.get("ident") or ""),
                   "origin": self._airport(it.get("origin_icao") or it.get("origin"), it.get("origin_iata")),
                   "destination": self._airport(it.get("destination_icao") or it.get("destination"), it.get("destination_iata")),
                   "sched": {"out": _epoch(it.get("scheduled_out")), "in": _epoch(it.get("scheduled_in"))}, "est": {}, "act": {},
                   "status_text": "", "cancelled": False, "diverted": False, "type": it.get("aircraft_type") or "", "source": "aeroapi"}
            hit = self._already(rec["fa_flight_id"])
            out.append(self._candidate(rec, {"followed": bool(hit), "id": hit["id"] if hit else None,
                                             "status": t("Scheduled") + (f" · {rec['type']}" if rec["type"] else "")}))
        return out, ""

    def follow(self, fa_flight_id: str | None = None, ident: str | None = None, when: str | None = None) -> tuple[str | None, str]:
        """Follow a leg by its FlightAware id (from a result row), or the next
        leg of a flight number on a day. Returns (id, message)."""
        now = time.time()
        if fa_flight_id and self.has_key():
            hit = self._already(fa_flight_id)
            if hit:
                return hit["id"], t("Already following {ident}.", ident=_display_ident(hit.get("ident_iata"), hit.get("ident_icao")))
            d = self.aero.get(f"/flights/{fa_flight_id}", {"ident_type": "fa_flight_id", "max_pages": 1})
            flights = (d or {}).get("flights") or []
            if not flights:
                return None, t("FlightAware did not answer. Try again in a moment.")
            rec = self._from_aeroapi(flights[0])
        else:
            ident = self.normalise_ident(ident or "")
            rows, msg = self.lookup(ident, when)
            if not rows:
                return None, msg
            if self.has_key():
                # The next leg that has not landed; the first if all have.
                open_rows = [r for r in rows if r["state"] not in ("landed", "at_gate")]
                row = (open_rows or rows)[0]
                if row.get("followed"):
                    return row["id"], t("Already following {ident}.", ident=row["title"])
                d = self.aero.get(f"/flights/{row['fa_flight_id']}", {"ident_type": "fa_flight_id", "max_pages": 1})
                flights = (d or {}).get("flights") or []
                if not flights:
                    return None, t("FlightAware did not answer. Try again in a moment.")
                rec = self._from_aeroapi(flights[0])
            else:
                row = rows[0]
                if row.get("followed"):
                    return row["id"], t("Already following {ident}.", ident=row["title"])
                rec = self._free_record(ident, self._adsbdb_route(ident))
        rec.update({"id": uuid.uuid4().hex[:10], "added_at": now, "day": self._local_date(when).isoformat(),
                    "hex": rec.get("hex"), "pos": None, "trail": [], "next_status": now + STATUS_NEAR_S, "next_pos": now,
                    "landed_at": _first((rec.get("act") or {}).get("on")), "tile_dropped": False})
        rec["state"] = self._derive_state(rec)
        with self.lock:
            self.flights[rec["id"]] = rec
            self._dirty = True
        self._write()
        log.info("following flight %s %s > %s (%s)", _display_ident(rec.get("ident_iata"), rec.get("ident_icao")),
                 rec["origin"].get("code"), rec["destination"].get("code"), rec["state"])
        return rec["id"], t("Following {ident}.", ident=_display_ident(rec.get("ident_iata"), rec.get("ident_icao")))

    def unfollow(self, fid: str) -> bool:
        with self.lock:
            rec = self.flights.pop(fid, None)
            if rec is None:
                return False
            self._gone.append(f"flight-{fid}")
            self._dirty = True
        self._write()
        log.info("no longer following flight %s", _display_ident(rec.get("ident_iata"), rec.get("ident_icao")))
        return True

    # Polling (the main loop) --------------------------------------------------------

    def _derive_state(self, rec: dict) -> str:
        act = rec.get("act") or {}
        if rec.get("cancelled"):
            return "cancelled"
        if act.get("in"):
            return "at_gate"
        if act.get("on") or rec.get("landed_at"):
            return "landed"
        if act.get("off") or rec.get("airborne_seen"):
            return "airborne"
        if act.get("out"):
            return "taxiing"
        return "scheduled"

    def _departs_epoch(self, rec: dict) -> float | None:
        """When it leaves the gate (the time on the ticket), else the takeoff."""
        est, sched = rec.get("est") or {}, rec.get("sched") or {}
        return _first(est.get("out"), est.get("off"), sched.get("out"), sched.get("off"))

    def _lands_epoch(self, rec: dict, now: float) -> float | None:
        """When it lands: FlightAware's estimate, else from the position and speed."""
        act, est, sched = rec.get("act") or {}, rec.get("est") or {}, rec.get("sched") or {}
        if act.get("on"):
            return act["on"]
        if rec.get("landed_at"):
            return rec["landed_at"]
        if est.get("on"):
            return est["on"]
        pos, dest = rec.get("pos"), rec.get("destination") or {}
        if pos and dest.get("lat") is not None and (pos.get("gs") or 0) > 60:
            to_go = haversine_nm(pos["lat"], pos["lon"], dest["lat"], dest["lon"])
            return pos.get("ts", now) + to_go / pos["gs"] * 3600 + 300      # plus five minutes for the approach
        return sched.get("on")

    def _delay_min(self, rec: dict, now: float) -> int | None:
        """Minutes late (negative: early), arrival once it flies, departure before."""
        sched = rec.get("sched") or {}
        st = rec.get("state")
        if st in ("airborne", "landed", "at_gate"):
            lands = self._lands_epoch(rec, now)
            if lands and sched.get("on"):
                return int(round((lands - sched["on"]) / 60))
            if rec.get("arrival_delay_s") is not None:
                return int(round(rec["arrival_delay_s"] / 60))
        departs = self._departs_epoch(rec)
        base = sched.get("out") or sched.get("off")
        if departs and base:
            return int(round((departs - base) / 60))
        if rec.get("departure_delay_s") is not None:
            return int(round(rec["departure_delay_s"] / 60))
        return None

    def _delay_text(self, delay: int | None) -> str:
        if delay is None:
            return ""
        if abs(delay) < 5:
            return t("on time")
        return t("{n} min early", n=-delay) if delay < 0 else t("{n} min late", n=delay)

    def poll(self) -> dict:
        """Every loop pass: refresh what is due (at most one status and one
        position call per pass, so the loop never waits on several), then the
        tiles, Next up rows and bottom-bar lines, plus the event keys to drop."""
        now = time.time()
        self._budget = {"status": 1, "position": 1}
        with self.lock:
            recs = list(self.flights.values())
        for rec in recs:
            try:
                if rec.get("simulated"):
                    self._advance_sim(rec, now)
                else:
                    self._refresh(rec, now)
            except Exception as e:          # one flight's surprise must not stop the loop
                log.warning("flight %s refresh failed: %s", rec.get("ident_icao"), e)
        self._expire(now)
        if self._dirty:
            self._write()
        return self._outputs(now)

    def _refresh(self, rec: dict, now: float) -> None:
        before = rec.get("state")
        st = rec.get("state") or self._derive_state(rec)
        # Status from FlightAware, on the cadence for what it is doing.
        if self.has_key() and rec.get("fa_flight_id") and now >= rec.get("next_status", 0) and self._budget["status"] > 0:
            self._budget["status"] -= 1
            d = self.aero.get(f"/flights/{rec['fa_flight_id']}", {"ident_type": "fa_flight_id", "max_pages": 1})
            flights = (d or {}).get("flights") or []
            if flights:
                fresh = self._from_aeroapi(flights[0])
                rec.update(fresh)
                if (rec.get("act") or {}).get("on") and not rec.get("landed_at"):
                    rec["landed_at"] = rec["act"]["on"]
                self._dirty = True
            st = self._derive_state(rec)
            rec["next_status"] = now + self._status_cadence(rec, st, now) * (3 if self.quiet else 1)
        elif self.has_key() and not rec.get("fa_flight_id") and now >= rec.get("next_status", 0) and self._budget["status"] > 0:
            # Followed before the key was set: pin the leg now.
            self._budget["status"] -= 1
            rows, _ = self.lookup(rec.get("ident_iata") or rec.get("ident_icao") or "", rec.get("day"))
            open_rows = [r for r in rows if r["state"] not in ("landed", "at_gate")]
            if open_rows:
                d = self.aero.get(f"/flights/{open_rows[0]['fa_flight_id']}", {"ident_type": "fa_flight_id", "max_pages": 1})
                flights = (d or {}).get("flights") or []
                if flights:
                    rec.update(self._from_aeroapi(flights[0]))
                    self._dirty = True
            rec["next_status"] = now + STATUS_FAR_S
        # Position from the free feeds while it could be moving.
        departs = self._departs_epoch(rec)
        watching = st in ("taxiing", "airborne") or (st == "scheduled" and (not self.has_key() or (departs and now > departs - 1800)))
        if watching and now >= rec.get("next_pos", 0) and self._budget["position"] > 0:
            self._budget["position"] -= 1
            fix = self._feed_fix(rec.get("callsign") or rec.get("ident_icao") or "")
            rec["next_pos"] = now + (POSITION_S if st in ("taxiing", "airborne") else FEED_WATCH_S)
            if self.quiet:
                rec["next_pos"] = now + 300
            if fix is None:
                rec["next_pos"] = now + FEED_BACKOFF_S          # the feeds are down or rate-limiting: ease off
            if fix:
                self._take_fix(rec, fix, now, "feed")
            elif fix == {} and st == "airborne":
                self._maybe_landed(rec, now)
            if fix is None and self.has_key() and st == "airborne" and rec.get("fa_flight_id") \
                    and now - ((rec.get("pos") or {}).get("ts") or 0) > POSITION_FALLBACK_S and now >= rec.get("next_api_pos", 0):
                rec["next_api_pos"] = now + POSITION_FALLBACK_S
                d = self.aero.get(f"/flights/{rec['fa_flight_id']}/position", kind="position")
                lp = (d or {}).get("last_position") or {}
                if lp.get("latitude") is not None:
                    self._take_fix(rec, {"lat": lp["latitude"], "lon": lp["longitude"], "alt_baro": (lp.get("altitude") or 0) * 100,
                                         "gs": lp.get("groundspeed"), "track": lp.get("heading"), "seen": 0}, now, "aeroapi")
        rec["state"] = self._derive_state(rec)
        if rec["state"] != before:
            rec["state_at"] = now
            if rec["state"] == "landed" and not rec.get("landed_at"):
                rec["landed_at"] = now
            if rec["state"] == "cancelled" and not rec.get("cancelled_at"):
                rec["cancelled_at"] = now
            self._dirty = True
            log.info("flight %s is now %s", _display_ident(rec.get("ident_iata"), rec.get("ident_icao")), rec["state"])

    def _status_cadence(self, rec: dict, st: str, now: float) -> float:
        if st in ("cancelled", "at_gate"):
            return 6 * 3600
        if st == "landed":
            return STATUS_CLOSE_S
        if st == "taxiing":
            return STATUS_CLOSE_S
        if st == "airborne":
            lands = self._lands_epoch(rec, now)
            return STATUS_CLOSE_S if lands and lands - now < 1200 else STATUS_NEAR_S
        departs = self._departs_epoch(rec)
        return STATUS_NEAR_S if departs and departs - now < 7200 else STATUS_FAR_S

    def _feed_fix(self, callsign: str) -> dict | None:
        """The aircraft flying as `callsign` on the public feeds: its readsb
        record; {} when the feeds answered but nobody flies it; None when
        the feeds are down."""
        if not callsign:
            return {}
        n = len(FEED_CALLSIGN_URLS)
        for _ in range(n):
            url = FEED_CALLSIGN_URLS[self._feed_index].format(cs=callsign)
            try:
                r = self.session.get(url, timeout=10)
                r.raise_for_status()
                acs = r.json().get("ac") or []
            except (requests.RequestException, ValueError) as e:
                log.warning("flight feed %s failed: %s", url, e)
                self._feed_index = (self._feed_index + 1) % n
                continue
            acs = [a for a in acs if a.get("lat") is not None and a.get("lon") is not None]
            if not acs:
                return {}
            return min(acs, key=lambda a: a.get("seen") or 0)
        return None

    def _take_fix(self, rec: dict, a: dict, now: float, src: str) -> None:
        alt = a.get("alt_baro")
        on_ground = alt == "ground" or (isinstance(alt, (int, float)) and alt < 300 and (a.get("gs") or 0) < 60)
        ts = now - float(a.get("seen") or 0)
        pos = {"lat": round(float(a["lat"]), 4), "lon": round(float(a["lon"]), 4),
               "alt": int(alt) if isinstance(alt, (int, float)) else (0 if alt == "ground" else None),
               "gs": int(a.get("gs") or 0) if a.get("gs") is not None else None,
               "track": a.get("track"), "ts": ts, "src": src, "on_ground": on_ground}
        rec["pos"] = pos
        rec["last_fix_at"] = now
        for k_from, k_to in (("hex", "hex"), ("r", "registration"), ("t", "type"), ("desc", "type_name")):
            if a.get(k_from) and not rec.get(k_to):
                rec[k_to] = a[k_from]
        if not on_ground and (isinstance(alt, (int, float)) and alt > 500 or alt is None):
            if not rec.get("airborne_seen"):
                rec["airborne_seen"] = ts
            rec["airborne_last"] = ts
        trail = rec.setdefault("trail", [])
        if not trail or ts - trail[-1][0] >= 60 or abs(trail[-1][1] - pos["lat"]) > 0.02 or abs(trail[-1][2] - pos["lon"]) > 0.02:
            trail.append([int(ts), pos["lat"], pos["lon"]])
            if len(trail) > TRAIL_MAX:
                rec["trail"] = trail[::2]
        # A landing seen from the feed: on the ground near the destination.
        dest = rec.get("destination") or {}
        if on_ground and dest.get("lat") is not None and rec.get("airborne_seen") and not rec.get("landed_at") \
                and haversine_nm(pos["lat"], pos["lon"], dest["lat"], dest["lon"]) < 15:
            rec["landed_at"] = ts
        self._dirty = True

    def _maybe_landed(self, rec: dict, now: float) -> None:
        """No key: the feeds no longer list it. Low and close to the destination
        at the last fix, and gone for a couple of minutes, counts as landed."""
        if self.has_key() or rec.get("landed_at"):
            return
        pos, dest = rec.get("pos") or {}, rec.get("destination") or {}
        if not pos or dest.get("lat") is None:
            return
        near = haversine_nm(pos["lat"], pos["lon"], dest["lat"], dest["lon"]) < 30
        low = pos.get("alt") is not None and pos["alt"] < 4000
        if near and low and now - (rec.get("last_fix_at") or now) > LANDED_FEED_GAP_S:
            rec["landed_at"] = rec.get("last_fix_at") or now
            self._dirty = True

    def _expire(self, now: float) -> None:
        with self.lock:
            for fid, rec in list(self.flights.items()):
                st = rec.get("state")
                gone = False
                if rec.get("simulated"):
                    gone = now > rec.get("expires", 0) or (bool(rec.get("landed_at")) and now - rec["landed_at"] > SIM_HOLD_S + SIM_LINE_S)
                elif st in ("landed", "at_gate") and rec.get("landed_at"):
                    gone = now - rec["landed_at"] > REMOVE_AFTER_LANDING_S
                elif st == "cancelled":
                    gone = now - (rec.get("cancelled_at") or now) > REMOVE_AFTER_LANDING_S
                elif st == "scheduled":
                    gone = now > (self._departs_epoch(rec) or rec.get("added_at") or now) + NEVER_SEEN_S
                elif st in ("taxiing", "airborne"):
                    gone = now > (rec.get("airborne_last") or rec.get("state_at") or rec.get("added_at") or now) + 12 * 3600
                if gone:
                    self.flights.pop(fid)
                    self._gone.append(f"flight-{fid}")
                    self._dirty = True
                    log.info("flight %s dropped (%s)", _display_ident(rec.get("ident_iata"), rec.get("ident_icao")), st)

    # Outputs ---------------------------------------------------------------------

    def suppress_hex(self) -> set[str]:
        """Hexes of followed flights with a tile up: the tracker skips their
        aircraft events, so one aircraft never has two tiles."""
        now = time.time()
        with self.lock:
            return {r["hex"].lower() for r in self.flights.values() if r.get("hex") and self._tile_up(r, now)}

    def _tile_up(self, rec: dict, now: float) -> bool:
        st = rec.get("state")
        if st in ("taxiing", "airborne"):
            return True
        if st == "scheduled":
            # The heads-up: a tile from this long before it leaves the gate.
            departs = self._departs_epoch(rec)
            before = float(self.settings.tile_before_min) * 60
            return bool(departs and before and departs - now < before)
        if st in ("landed", "at_gate") and rec.get("landed_at"):
            hold = SIM_HOLD_S if rec.get("simulated") else float(self.settings.landed_hold_min) * 60
            return now - rec["landed_at"] < hold
        return False

    def _outputs(self, now: float) -> dict:
        tiles, upcoming, lines = [], [], []
        with self.lock:
            recs = list(self.flights.values())
            gone, self._gone = self._gone, []
        for rec in recs:
            st = rec.get("state")
            if self._tile_up(rec, now):
                tiles.append(self._tile(rec, now))
            elif st == "scheduled" and self._departs_epoch(rec):
                upcoming.append(self._upcoming(rec, now))
            else:
                if st in ("landed", "at_gate") and not rec.get("tile_dropped"):
                    rec["tile_dropped"] = True
                    gone.append(f"flight-{rec['id']}")
                line = self._line(rec, now)
                if line:
                    lines.append(line)
        return {"tiles": tiles, "upcoming": upcoming, "lines": lines, "gone": gone}

    def _phase(self, rec: dict, now: float) -> tuple[str, str]:
        """The sentence under the title, and its tone."""
        st = rec.get("state") or self._derive_state(rec)
        o, d = rec.get("origin") or {}, rec.get("destination") or {}
        delay = self._delay_min(rec, now)
        dtext = self._delay_text(delay)
        if st == "cancelled":
            sched = (rec.get("sched") or {}).get("out") or (rec.get("sched") or {}).get("off")
            return (t("Cancelled; was to depart {time}", time=self._clock(sched)) if sched else t("Cancelled")), "alert"
        if st == "at_gate":
            at = (rec.get("act") or {}).get("in")
            return (t("At gate {gate} since {time}", gate=rec["gate_dest"], time=self._clock(at)) if rec.get("gate_dest")
                    else t("At the gate since {time}", time=self._clock(at))), "info"
        if st == "landed":
            at = rec.get("landed_at")
            parts = [t("Landed {time}, {delay}", time=self._clock(at), delay=dtext) if dtext else t("Landed {time}", time=self._clock(at))]
            if rec.get("gate_dest"):
                parts.append(t("gate {gate}", gate=rec["gate_dest"]))
            if rec.get("baggage"):
                parts.append(t("baggage {claim}", claim=rec["baggage"]))
            return " · ".join(parts), "arrival"
        if st == "airborne":
            lands = self._lands_epoch(rec, now)
            if rec.get("diverted"):
                return t("Diverted to {city}, lands {time}", city=d.get("city") or d.get("code"), time=self._clock(lands)), "alert"
            if rec.get("source") == "free" or not (rec.get("sched") or {}).get("on"):
                mins = max(1, int(round((lands - now) / 60))) if lands else None
                text = t("In the air, about {min} min to {city}", min=mins, city=d.get("city") or d.get("code")) if mins else t("In the air")
                return text, "arrival"
            text = t("In the air, lands {time}, {delay}", time=self._clock(lands), delay=dtext) if dtext else t("In the air, lands {time}", time=self._clock(lands))
            return text, ("warning" if delay is not None and delay >= 15 else "arrival")
        if st == "taxiing":
            out = (rec.get("act") or {}).get("out")
            return t("Left the gate {time}, taxiing at {code}", time=self._clock(out), code=o.get("code")), ("warning" if delay is not None and delay >= 15 else "departure")
        # Scheduled.
        if rec.get("source") == "free" or not self._departs_epoch(rec):
            return t("Waiting for takeoff; the board watches the public feeds"), "info"
        departs = self._departs_epoch(rec)
        if delay is not None and delay >= 5:
            return t("Delayed {n} min, now departs {time}", n=delay, time=self._clock(departs)), "warning"
        return t("Departs {time} from {code}", time=self._clock(departs), code=o.get("code")), "info"

    def _tile_phase(self, rec: dict, now: float) -> tuple[str, str]:
        """The tile's sentence: the landing time and the delay already sit on
        the Lands line above it, so this says what the flight is doing."""
        st = rec.get("state")
        o, d = rec.get("origin") or {}, rec.get("destination") or {}
        city = d.get("city") or d.get("code") or ""
        delay = self._delay_min(rec, now)
        late = delay is not None and delay >= 15
        if st == "airborne" and not rec.get("diverted"):
            if rec.get("source") == "free":
                if not self._geometry(rec, now)["fits"]:
                    return t("In the air; its usual route is {route}, but not today", route=f"{o.get('code')} > {d.get('code')}"), "info"
                return t("In the air to {city}, from the public feeds", city=city), "arrival"
            return (t("In the air to {city}, running late", city=city) if late else t("In the air to {city}", city=city)), ("warning" if late else "arrival")
        if st == "taxiing":
            return t("Left the gate at {code}, taxiing out", code=o.get("code")), ("warning" if late else "departure")
        if st == "landed":
            return (t("On the ground at {code}, taxiing to gate {gate}", code=d.get("code"), gate=rec["gate_dest"]) if rec.get("gate_dest")
                    else t("On the ground at {code}, taxiing in", code=d.get("code"))), "arrival"
        if st == "scheduled" and self._departs_epoch(rec) and rec.get("source") != "free":
            # The departing-soon tile: the time sits on the big line above.
            if delay is not None and delay >= 5:
                return t("Delayed {n} min at {code}", n=delay, code=o.get("code")), "warning"
            if delay is not None and delay <= -5:
                return t("Leaves {city} early", city=o.get("city") or o.get("code")), "info"
            return t("Leaves {city} on time", city=o.get("city") or o.get("code")), "info"
        return self._phase(rec, now)

    def _big(self, rec: dict, now: float) -> tuple[str, float | None]:
        """The tile's big line: what the countdown counts to, and its wording."""
        st = rec.get("state")
        if st in ("landed", "at_gate"):
            return "landed", rec.get("landed_at")
        if st == "airborne":
            return "lands", self._lands_epoch(rec, now)
        if st == "taxiing":
            return "takes_off", _first((rec.get("est") or {}).get("off"), (rec.get("sched") or {}).get("off"), self._lands_epoch(rec, now))
        return "departs", self._departs_epoch(rec)

    def _geometry(self, rec: dict, now: float) -> dict:
        """Distances along the route and the progress, from the position."""
        o, d, pos = rec.get("origin") or {}, rec.get("destination") or {}, rec.get("pos")
        total = haversine_nm(o["lat"], o["lon"], d["lat"], d["lon"]) if o.get("lat") is not None and d.get("lat") is not None else None
        flown = to_go = None
        if pos and total:
            flown = haversine_nm(o["lat"], o["lon"], pos["lat"], pos["lon"])
            to_go = haversine_nm(pos["lat"], pos["lon"], d["lat"], d["lon"])
        st = rec.get("state")
        # A position well off the line between the airports means the route
        # is not this leg (airlines reuse flight numbers; adsbdb knows the
        # usual route only): then there is no progress to report.
        fits = flown is None or total is None or (flown <= total * 1.15 and to_go <= total * 1.15)
        if st in ("landed", "at_gate"):
            pct = 100
        elif fits and flown is not None and to_go is not None and flown + to_go > 0:
            pct = int(round(100 * flown / (flown + to_go)))
        elif rec.get("progress_api") is not None and st == "airborne":
            pct = int(rec["progress_api"])
        else:
            pct = None
        return {"total_nm": total, "flown_nm": flown if fits else None, "to_go_nm": to_go, "fits": fits,
                "progress_pct": max(0, min(100, pct)) if pct is not None else None}

    def _flight_block(self, rec: dict, now: float) -> dict:
        """What the screen draws the onboard view from."""
        o, d, pos = rec.get("origin") or {}, rec.get("destination") or {}, rec.get("pos")
        g = self._geometry(rec, now)
        loc = self.cfg.location
        overhead = None
        if pos and pos.get("gs") and pos.get("track") is not None:
            dst = haversine_nm(loc.lat, loc.lon, pos["lat"], pos["lon"])
            if dst <= 20:
                from board.frame import closest_approach_s
                cpa = closest_approach_s({"gs": pos["gs"], "track": pos["track"], "dst": dst, "dir": bearing_deg(loc.lat, loc.lon, pos["lat"], pos["lon"])})
                if cpa is not None and cpa > -120:
                    overhead = pos.get("ts", now) + cpa
        delay = self._delay_min(rec, now)
        trail = rec.get("trail") or []
        if len(trail) > 120:
            trail = trail[:: len(trail) // 120 + 1]
        return {"state": rec.get("state"), "source": rec.get("source"),
                "origin": {"code": o.get("code"), "city": o.get("city"), "lat": o.get("lat"), "lon": o.get("lon")},
                "destination": {"code": d.get("code"), "city": d.get("city"), "lat": d.get("lat"), "lon": d.get("lon")},
                "pos": pos, "trail": [[p[1], p[2]] for p in trail],
                "progress_pct": g["progress_pct"],
                "flown_nm": round(g["flown_nm"]) if g["flown_nm"] is not None else None,
                "to_go_nm": round(g["to_go_nm"]) if g["to_go_nm"] is not None else None,
                "total_nm": round(g["total_nm"]) if g["total_nm"] is not None else None,
                "departs_epoch": self._departs_epoch(rec), "lands_epoch": self._lands_epoch(rec, now), "landed_epoch": rec.get("landed_at"),
                "delay_min": delay, "delay_text": self._delay_text(delay),
                "gate": rec.get("gate_dest") or "", "terminal": rec.get("terminal_dest") or "", "baggage": rec.get("baggage") or "",
                "gate_origin": rec.get("gate_origin") or "", "terminal_origin": rec.get("terminal_origin") or "",
                "cancelled": bool(rec.get("cancelled")), "diverted": bool(rec.get("diverted")),
                "big": dict(zip(("label", "epoch"), self._big(rec, now))),
                "overhead_epoch": overhead, "home": [loc.lat, loc.lon]}

    def _title(self, rec: dict) -> str:
        return _display_ident(rec.get("ident_iata"), rec.get("ident_icao")) or rec.get("callsign") or t("Flight")

    def _subtitle(self, rec: dict) -> str:
        o, d = rec.get("origin") or {}, rec.get("destination") or {}
        route = f"{o.get('city') or o.get('code') or '?'} > {d.get('city') or d.get('code') or '?'}"
        return f"{rec['airline']} · {route}" if rec.get("airline") else route

    def _photo(self, rec: dict) -> dict:
        if not rec.get("hex"):
            return {}
        return self.enricher.sighting_photo({"hex": rec["hex"], "r": rec.get("registration"), "t": rec.get("type"), "desc": rec.get("type_name")})

    def _details(self, rec: dict, now: float) -> list:
        o, d, pos = rec.get("origin") or {}, rec.get("destination") or {}, rec.get("pos") or {}
        sched, est, act = rec.get("sched") or {}, rec.get("est") or {}, rec.get("act") or {}
        g = self._geometry(rec, now)
        rows: list = []
        add = lambda k, v: rows.append([k, str(v)]) if v not in (None, "", []) else None
        add(t("Flight"), self._title(rec) + (f" ({rec['ident_icao']})" if rec.get("ident_icao") and rec.get("ident_iata") else ""))
        add(t("Airline"), rec.get("airline"))
        typ = rec.get("type_name") or rec.get("type")
        add(t("Aircraft"), f"{typ} · {rec['registration']}" if typ and rec.get("registration") else (typ or rec.get("registration")))
        place = lambda ap: f"{ap.get('name') or ''}{', ' + ap['city'] if ap.get('city') and ap.get('city') not in (ap.get('name') or '') else ''} ({ap.get('code')})".strip()
        add(t("From"), place(o))
        if rec.get("gate_origin") or rec.get("terminal_origin"):
            add(t("Departure gate"), " ".join(x for x in (t("terminal {n}", n=rec["terminal_origin"]) if rec.get("terminal_origin") else "", t("gate {gate}", gate=rec["gate_origin"]) if rec.get("gate_origin") else "") if x))
        if sched.get("out") or sched.get("off"):
            add(t("Scheduled departure"), self._clock(sched.get("out") or sched.get("off")) + (" " + self._day(sched.get("out") or sched.get("off"))))
        if act.get("out"):
            add(t("Left the gate"), self._clock(act["out"]))
        elif est.get("out") or est.get("off"):
            add(t("Expected departure"), self._clock(est.get("out") or est.get("off")))
        if act.get("off"):
            add(t("Took off"), self._clock(act["off"]))
        add(t("To"), place(d))
        if rec.get("gate_dest") or rec.get("terminal_dest"):
            add(t("Arrival gate"), " ".join(x for x in (t("terminal {n}", n=rec["terminal_dest"]) if rec.get("terminal_dest") else "", t("gate {gate}", gate=rec["gate_dest"]) if rec.get("gate_dest") else "") if x))
        add(t("Baggage claim"), rec.get("baggage"))
        if sched.get("on") or sched.get("in"):
            add(t("Scheduled arrival"), self._clock(sched.get("on") or sched.get("in")))
        if act.get("on"):
            add(t("Landed"), self._clock(act["on"]))
        elif rec.get("landed_at"):
            add(t("Landed"), self._clock(rec["landed_at"]))
        else:
            lands = self._lands_epoch(rec, now)
            add(t("Expected landing"), self._clock(lands))
        if act.get("in"):
            add(t("At the gate"), self._clock(act["in"]))
        phase, _ = self._phase(rec, now)
        add(t("Status"), phase)
        add(t("Delay"), self._delay_text(self._delay_min(rec, now)))
        if g["total_nm"]:
            if g["flown_nm"] is not None and g["progress_pct"] is not None:
                add(t("Progress"), t("{pct}%: {flown} of {total} mi flown, {left} mi to go",
                                      pct=g["progress_pct"], flown=f"{g['flown_nm'] * 1.15078:,.0f}", total=f"{g['total_nm'] * 1.15078:,.0f}", left=f"{g['to_go_nm'] * 1.15078:,.0f}"))
            elif not g["fits"]:
                add(t("Progress"), t("unknown: the position does not sit between {origin} and {destination}, so this leg is not the usual route for the number",
                                      origin=o.get("code"), destination=d.get("code")))
            else:
                add(t("Route length"), t("{mi} mi", mi=f"{g['total_nm'] * 1.15078:,.0f}"))
        if pos:
            if pos.get("alt") is not None:
                add(t("Altitude"), t("{alt} ft", alt=f"{pos['alt']:,}"))
            if pos.get("gs"):
                add(t("Speed"), t("{kt} kt ({mph} mph)", kt=pos["gs"], mph=f"{pos['gs'] * 1.15078:,.0f}"))
            if pos.get("track") is not None:
                add(t("Heading"), f"{int(pos['track'])}° {compass(pos['track'])}")
            loc = self.cfg.location
            nm = haversine_nm(loc.lat, loc.lon, pos["lat"], pos["lon"])
            add(t("Where"), t("{nm} nm to the {dir} of here", nm=f"{nm:,.0f}", dir=compass(bearing_deg(loc.lat, loc.lon, pos["lat"], pos["lon"]))))
            age = now - (pos.get("ts") or now)
            add(t("Position from"), (t("a public ADS-B feed (adsb.lol, adsb.fi)") if pos.get("src") == "feed" else t("FlightAware AeroAPI") if pos.get("src") == "aeroapi" else t("a simulation"))
                + (t(", {n} s ago", n=int(age)) if age >= 5 else ""))
        add(t("Status from"), t("FlightAware AeroAPI") if rec.get("source") == "aeroapi" else t("the free route database and the public feeds (no FlightAware key)") if rec.get("source") == "free" else t("a simulation"))
        if rec.get("added_at"):
            add(t("Followed since"), self._clock(rec["added_at"]))
        return rows

    def _tile(self, rec: dict, now: float) -> dict:
        phase, tone = self._tile_phase(rec, now)
        fb = self._flight_block(rec, now)
        pos = rec.get("pos") or {}
        st = rec.get("state")
        stats = []
        if st == "airborne" and pos:
            if pos.get("alt") is not None:
                stats.append(t("{alt} ft", alt=f"{pos['alt']:,}"))
            if pos.get("gs"):
                stats.append(t("{kt} kt", kt=pos["gs"]))
            if fb["flown_nm"] is not None and fb["total_nm"]:
                stats.append(t("{flown} of {total} mi flown", flown=f"{fb['flown_nm'] * 1.15078:,.0f}", total=f"{fb['total_nm'] * 1.15078:,.0f}"))
            elif fb["to_go_nm"] is not None:
                stats.append(t("{mi} mi from {code}", mi=f"{fb['to_go_nm'] * 1.15078:,.0f}", code=fb["destination"]["code"]))
        loc = self.cfg.location
        dst = haversine_nm(loc.lat, loc.lon, pos["lat"], pos["lon"]) if pos else \
            (haversine_nm(loc.lat, loc.lon, fb["destination"]["lat"], fb["destination"]["lon"]) if fb["destination"].get("lat") is not None else 0)
        hold = float(self.settings.landed_hold_min) * 60 if st in ("landed", "at_gate") else 600
        typ = rec.get("type_name") or rec.get("type") or ""
        det = {"kind": "flight", "key": rec["id"], "priority": 0, "hold_s": hold, "tier": "near",
               "title": self._title(rec), "subtitle": self._subtitle(rec),
               "detail": " · ".join(x for x in (typ, rec.get("registration") or "") if x), "detail2": "",
               "route": f"{fb['origin']['code']} > {fb['destination']['code']}",
               "phase": phase, "tone": tone, "stats": " · ".join(stats), "stats_short": " ".join(stats[:2]),
               "dst": round(dst, 1), "kind_label": t("Followed flight"),
               "timer_mode": "lands", "timer_epoch": fb["big"]["epoch"],
               "details": self._details(rec, now), "flight": fb, "hex": rec.get("hex")}
        det.update(self._photo(rec))
        if rec.get("hex"):
            det["photo_key"] = rec["hex"]
        return det

    def _upcoming(self, rec: dict, now: float) -> dict:
        departs = self._departs_epoch(rec)
        lands = self._lands_epoch(rec, now)
        phase, tone = self._phase(rec, now)
        o, d = rec.get("origin") or {}, rec.get("destination") or {}
        sub = t("departs {dep} · lands {arr}", dep=self._clock(departs), arr=self._clock(lands)) if lands else t("departs {dep}", dep=self._clock(departs))
        if tone == "warning":
            sub = phase
        return {"kind": "flight", "key": f"flight-{rec['id']}", "kind_label": t("Followed flight"),
                "title": f"{self._title(rec)} {o.get('city') or o.get('code')} > {d.get('city') or d.get('code')}",
                "sub": sub, "at_epoch": int(departs), "end_epoch": int(lands) if lands else int(departs) + 3 * 3600,
                "icon": "plane", "image": self._photo(rec).get("photo"), "strip": True, "tone": tone,
                "details": self._details(rec, now)}

    def _line(self, rec: dict, now: float) -> dict | None:
        """One line for the bottom bar: a landed flight after its hold, a
        cancelled one, or a flight the board is waiting to see take off."""
        phase, tone = self._phase(rec, now)
        return {"key": f"flight-{rec['id']}", "title": self._title(rec), "text": phase, "tone": tone,
                "sub": self._subtitle(rec), "photo": self._photo(rec).get("photo"), "details": self._details(rec, now)}

    def summary(self) -> dict:
        """The followed list for the dialog and the settings page, the bar
        lines, and what the screen may do. Pushed on the stream as env.flights."""
        with self.lock:
            recs = list(self.flights.values())
        rows = [self._candidate(r, {"followed": True, "id": r["id"], "simulated": bool(r.get("simulated"))}) for r in recs]
        rows.sort(key=lambda r: (r.get("departs_epoch") or 0))
        return {"list": rows, "screen_add": bool(self.settings.screen_add), "has_key": self.has_key(),
                "usage": self.aero.usage() if self.has_key() else None}

    # Simulation ---------------------------------------------------------------------

    def simulate(self) -> dict | None:
        """A Southwest 737 from Austin most of the way to Raleigh-Durham,
        followed as a family member's flight, for three minutes: the onboard
        tile with the route map, the landing countdown, a gate and a carousel."""
        now = time.time()
        o = self.airports.by_code("AUS") or {"iata": "AUS", "icao": "KAUS", "city": "Austin", "name": "Austin-Bergstrom International Airport", "lat": 30.1945, "lon": -97.6699}
        d = self.airports.by_code("RDU") or {"iata": "RDU", "icao": "KRDU", "city": "Raleigh", "name": "Raleigh-Durham International Airport", "lat": 35.8776, "lon": -78.7875}
        rec = {"id": "sim-" + uuid.uuid4().hex[:6], "simulated": True, "expires": now + 600, "added_at": now,
               "fa_flight_id": None, "ident_iata": "WN3012", "ident_icao": "SWA3012", "callsign": "SWA3012",
               "airline": "Southwest Airlines", "airline_icao": "SWA", "airline_iata": "WN", "flight_number": "3012",
               "origin": self._airport(o.get("icao"), o.get("iata"), o.get("city"), o.get("name"), o.get("lat"), o.get("lon")),
               "destination": self._airport(d.get("icao"), d.get("iata"), d.get("city"), d.get("name"), d.get("lat"), d.get("lon")),
               "sched": {"out": now - 2.6 * 3600, "off": now - 2.3 * 3600, "on": now + 8 * 60, "in": now + 16 * 60},
               "est": {"on": now + 2 * 60, "in": now + 10 * 60}, "act": {"out": now - 2.5 * 3600, "off": now - 2.3 * 3600},
               "status_text": "En Route / On Time", "cancelled": False, "diverted": False,
               "gate_origin": "12", "gate_dest": "C12", "terminal_origin": "", "terminal_dest": "2", "baggage": "4",
               "registration": "N8873S", "type": "B38M", "type_name": "Boeing 737 MAX 8", "hex": SIM_HEX,
               "source": "simulation", "day": self._local_date(None).isoformat(), "trail": [], "pos": None, "tile_dropped": False,
               "sim_frac": 0.82, "sim_gs": 455, "sim_at": now}
        o_, d_ = rec["origin"], rec["destination"]
        # The trail so far, every 2 % of the way.
        for i in range(0, 42):
            lat, lon = _gc_point(o_["lat"], o_["lon"], d_["lat"], d_["lon"], i / 50)
            rec["trail"].append([int(now - (0.82 - i / 50) * 2.3 * 3600), round(lat, 4), round(lon, 4)])
        self._advance_sim(rec, now)
        rec["state"] = "airborne"
        with self.lock:
            self.flights[rec["id"]] = rec
        return self._tile(rec, now)

    def _advance_sim(self, rec: dict, now: float) -> None:
        """Move the simulated flight along the great circle (sped up), land it
        at the end, and let the rest of the life cycle run as for a real one."""
        if rec.get("landed_at"):
            rec["state"] = "at_gate" if (rec.get("act") or {}).get("in") else "landed"
            if rec["state"] == "landed" and now - rec["landed_at"] > SIM_HOLD_S / 2:
                rec.setdefault("act", {})["in"] = now          # at the gate half way through the hold
                rec["state"] = "at_gate"
            return
        o, d = rec["origin"], rec["destination"]
        total = haversine_nm(o["lat"], o["lon"], d["lat"], d["lon"])
        frac = rec["sim_frac"] + (now - rec["sim_at"]) * rec["sim_gs"] * SIM_SPEEDUP / 3600 / total
        rec["airborne_seen"] = rec["airborne_seen"] if rec.get("airborne_seen") else now - 2.3 * 3600
        if frac >= 1.0:
            lat, lon = d["lat"], d["lon"]
            self._take_fix(rec, {"lat": lat, "lon": lon, "alt_baro": "ground", "gs": 12, "track": 50, "seen": 0,
                                 "hex": SIM_HEX, "r": "N8873S", "t": "B38M", "desc": "BOEING 737 MAX 8"}, now, "simulation")
            rec["act"]["on"] = rec["landed_at"] = now
            rec["est"]["on"] = now
            rec["state"] = "landed"
            return
        left_s = (1 - frac) * total / (rec["sim_gs"] * SIM_SPEEDUP) * 3600
        rec["est"]["on"] = now + left_s                           # the countdown follows the sped-up flight
        rec["est"]["in"] = now + left_s + 8 * 60
        lat, lon = _gc_point(o["lat"], o["lon"], d["lat"], d["lon"], frac)
        nxt = _gc_point(o["lat"], o["lon"], d["lat"], d["lon"], min(1.0, frac + 0.001))
        alt = 34000 if frac < 0.9 else int(34000 * (1 - frac) / 0.1) + 1500
        self._take_fix(rec, {"lat": lat, "lon": lon, "alt_baro": alt, "gs": rec["sim_gs"], "track": round(bearing_deg(lat, lon, nxt[0], nxt[1])),
                             "seen": 0, "hex": SIM_HEX, "r": "N8873S", "t": "B38M", "desc": "BOEING 737 MAX 8"}, now, "simulation")
        rec["state"] = "airborne"
