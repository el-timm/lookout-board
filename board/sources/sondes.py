"""Weather balloons (radiosondes) nearby, from SondeHub.

Weather services release a balloon from each of their upper-air sites twice
a day, about an hour before the 00:00 and 12:00 UTC soundings (some sites
more often), and the winds aloft usually carry it over the next hundred
kilometers or so an hour later at 15 to 30 km up: a white dot in binoculars,
and the sonde box drifts down under a parachute somewhere downwind. Amateur
receivers report each sonde's position to SondeHub (https://sondehub.org/),
free, no key, and this source asks it every two minutes (`poll_s`) for
sondes heard in the last twenty minutes within `radius_km`.

A sonde gets a tile when it is within `near_km`, or above 15 km and heading
this way. SondeHub's sonde records carry no launch site, but its per-site
endpoint lists the sondes each station launched, so a sonde about to get a
tile is looked up at the nearest official stations (SondeHub's site list,
fetched once a day; the per-site answers cached ten minutes). A US site is
named "NWS <town>"; a sonde none of them claims says "unknown". The release
times of the nearest official site go into Next up (`launch_schedule`),
worked out from that site's record in the same list.
"""

from __future__ import annotations

import json
import logging
import math
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

from board.config import Config
from board.geo import NM_PER_KM, bearing_deg, compass, haversine_nm
from board.i18n import t
from board.sun import local_tz

log = logging.getLogger(__name__)

SONDES_URL = "https://api.v2.sondehub.org/sondes"
SITES_URL = "https://api.v2.sondehub.org/sites"
LAST_S = 20 * 60
SITES_MAX_AGE_S = 24 * 3600
SITE_SONDES_TTL_S = 600             # a station's recent-sondes list is good for this long
SITE_MATCH_KM = 400                 # stations this close to a sonde are asked whether it is theirs
SITE_MATCH_MAX = 6                  # nearest first; the site upwind usually answers on the first ask
HIGH_M = 15_000                     # above this and heading closer: worth a tile even outside near_km
OVERHEAD_M = 10_000
RELEASE_BEFORE_H = 1                # balloons go up about an hour before the nominal sounding time
PHOTO = "/static/sources/balloon.jpg"
FT_PER_M = 3.28084
KM_PER_MI = 1.609344


def _sites_file(cfg: Config) -> Path:
    return Path(cfg.enrich.cache_dir) / "sondehub-sites.json"


def _official_sites(sites: list[dict]) -> list[dict]:
    """WMO-numbered stations with a position; negative ids are university and hobby sites."""
    out = []
    for s in sites:
        if not str(s.get("station") or "").isdigit():
            continue
        if not (isinstance(s.get("position"), list) and len(s["position"]) == 2):
            continue
        out.append(s)
    return out


def _site_name(site: dict) -> tuple[str, str]:
    """("Greensboro, Piedmont Triad International Airport", "United States") from a site record."""
    raw = site.get("station_name") or ""
    name = raw.split("(")[0].strip()
    country = raw.rsplit("(", 1)[-1].rstrip(")").strip() if "(" in raw else ""
    return name, country


def _short_site_name(site: dict) -> str:
    """The name a tile uses: "NWS Greensboro" in the US, the town elsewhere, the number as a last resort."""
    name, country = _site_name(site)
    town = name.split(",")[0].strip()
    if country == "United States":
        return f"NWS {town or site.get('station')}"
    return town or name or str(site.get("station"))


def _sounding_hours_utc(site: dict) -> list[int]:
    """The nominal sounding hours in a site record's `times` ("0:00:00",
    "0:12:00": the hour is the middle field), sorted, 00 and 12 when unknown."""
    hours = set()
    for entry in site.get("times") or []:
        parts = str(entry).split(":")
        try:
            h = int(parts[1]) if len(parts) == 3 else int(parts[0])
        except (ValueError, IndexError):
            continue
        if 0 <= h < 24:
            hours.add(h)
    return sorted(hours) or [0, 12]


def nearest_launch_site(cfg: Config) -> dict | None:
    """The nearest official station in the cached SondeHub site list, with
    its distance and bearing from the location folded in; None without a
    cache (the source writes one on its first poll)."""
    f = _sites_file(cfg)
    try:
        data = json.loads(f.read_text())
    except (OSError, ValueError):
        return None
    sites = list(data.values()) if isinstance(data, dict) else list(data or [])
    loc = cfg.location
    best = None
    for s in _official_sites(sites):
        slon, slat = s["position"]
        try:
            km = haversine_nm(loc.lat, loc.lon, float(slat), float(slon)) / NM_PER_KM
            brg = bearing_deg(loc.lat, loc.lon, float(slat), float(slon))
        except (TypeError, ValueError):
            continue
        if best is None or km < best["_km"]:
            best = dict(s, _km=km, _bearing=brg)
    return best


def nearest_launch_site_sentence(cfg: Config) -> str:
    """For the settings page: where the nearest balloon comes from and how far
    away that is, worked out from the configured location."""
    site = nearest_launch_site(cfg)
    if site is None:
        return t("Weather services release a balloon twice a day from each of their sites, and the nearest one usually drifts this way on the winds aloft.")
    km = site["_km"]
    return t("The nearest launch site is {site}, about {km} km ({mi} mi) to the {dir}; its balloon usually drifts this way on the winds aloft.",
             site=_short_site_name(site), km=f"{km:.0f}", mi=f"{km / KM_PER_MI:.0f}", dir=compass(site["_bearing"]))


class SondeSource:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.session = requests.Session()
        self.session.headers["User-Agent"] = cfg.enrich.user_agent
        self._next = 0.0
        self._sites: list[dict] = []
        self._next_sites = 0.0
        self._site_sondes: dict[str, tuple[float, set[str]]] = {}   # station -> (fetched, serials)
        self._tiles: list[dict] = []    # the last poll's detections, repeated between fetches
        self._launch_site: dict | None = None   # the nearest official station, from the site list

    @property
    def settings(self) -> dict:
        return self.cfg.sources.get("sondes", {})

    # Polling ------------------------------------------------------------------

    def poll(self) -> dict:
        now = time.time()
        if now < self._next:
            return {}
        self._next = now + float(self.settings.get("poll_s", 120))
        if now >= self._next_sites:
            self._next_sites = now + 3600            # retry hourly; the cache file holds the daily clock
            self._load_sites()
        try:
            self._tiles = self._fetch_tiles()
            out = {"tiles": self._tiles}
            # launch_schedule; greensboro_launches is the older name of the same switch.
            if self.settings.get("launch_schedule", self.settings.get("greensboro_launches", True)):
                out["upcoming"] = self._next_launch(now)
            return out
        except Exception as e:            # a surprise in the feed's shape must not stop the loop
            log.warning("sonde feed parse failed: %s", e)
            return {}

    def _fetch_tiles(self, radius_km: float | None = None) -> list[dict]:
        s, loc = self.settings, self.cfg.location
        radius_km = radius_km or float(s.get("radius_km", 60))
        try:
            r = self.session.get(SONDES_URL, params={"lat": round(loc.lat, 4), "lon": round(loc.lon, 4),
                                                     "distance": int(radius_km * 1000), "last": LAST_S}, timeout=20)
            r.raise_for_status()
            data = r.json()
        except (requests.RequestException, ValueError) as e:
            log.warning("sonde feed failed: %s", e)
            return self._tiles                 # keep the last answer until the hold runs out
        sondes = list(data.values()) if isinstance(data, dict) else list(data or [])
        out = []
        for sonde in sondes:
            det = self._detection(sonde)
            if det and self._worth_a_tile(det):
                self._name_launch_site(det)
                out.append(_public(det))
        out.sort(key=lambda d: d["dst"])
        return out

    # Launch sites ---------------------------------------------------------------------

    def _load_sites(self) -> None:
        """SondeHub's station list, from the cache if fresh, else fetched; stale beats nothing."""
        f = _sites_file(self.cfg)
        text = None
        if f.is_file() and time.time() - f.stat().st_mtime < SITES_MAX_AGE_S:
            text = f.read_text()
        else:
            try:
                r = self.session.get(SITES_URL, timeout=20)
                r.raise_for_status()
                text = r.text
                json.loads(text)
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text(text)
            except (requests.RequestException, ValueError, OSError) as e:
                log.warning("sondehub sites fetch failed: %s", e)
                text = f.read_text() if f.is_file() else None
        if not text:
            return
        try:
            data = json.loads(text)
        except ValueError:
            return
        sites = list(data.values()) if isinstance(data, dict) else list(data or [])
        self._sites = [s for s in sites if isinstance(s.get("position"), list) and len(s["position"]) == 2]
        self._launch_site = nearest_launch_site(self.cfg)

    def _stations_near(self, lat: float, lon: float) -> list[dict]:
        """Official stations (WMO-numbered) within SITE_MATCH_KM of a sonde, nearest first."""
        near = []
        for s in _official_sites(self._sites):
            slon, slat = s["position"]
            try:
                km = haversine_nm(lat, lon, float(slat), float(slon)) / NM_PER_KM
            except (TypeError, ValueError):
                continue
            if km <= SITE_MATCH_KM:
                near.append((km, s))
        return [s for _, s in sorted(near, key=lambda x: x[0])[:SITE_MATCH_MAX]]

    def _station_serials(self, station: str) -> set[str]:
        """Serials SondeHub lists as launched from a station, cached SITE_SONDES_TTL_S."""
        now = time.time()
        hit = self._site_sondes.get(station)
        if hit and now - hit[0] < SITE_SONDES_TTL_S:
            return hit[1]
        serials: set[str] = set()
        try:
            r = self.session.get(f"{SONDES_URL}/site/{station}", timeout=15)
            r.raise_for_status()
            data = r.json()
            items = data.values() if isinstance(data, dict) else data
            serials = {str(s.get("serial")) for s in items if isinstance(s, dict) and s.get("serial")}
        except (requests.RequestException, ValueError) as e:
            log.warning("sondehub site %s lookup failed: %s", station, e)
            if hit:
                return hit[1]                  # stale beats nothing
        self._site_sondes[station] = (now, serials)
        return serials

    def _name_launch_site(self, det: dict) -> None:
        """Ask the nearest official stations whether this sonde is theirs, and
        write the answer into the detection's words."""
        site = t("unknown")
        for s in self._stations_near(det["_lat"], det["_lon"]):
            station = str(s.get("station"))
            if det["key"] not in self._station_serials(station):
                continue
            site = _short_site_name(s)
            break
        det["detail"] = t("launched from {site}", site=site)
        det["details"] = [[k, site if k == t("Launch site") else v] for k, v in det["details"]]

    # One sonde ------------------------------------------------------------------------

    def _detection(self, sonde: dict) -> dict | None:
        loc = self.cfg.location
        try:
            lat, lon, alt = float(sonde["lat"]), float(sonde["lon"]), float(sonde["alt"])
        except (KeyError, TypeError, ValueError):
            return None
        serial = str(sonde.get("serial") or "").strip()
        if not serial:
            return None
        heard = _epoch(sonde.get("datetime") or sonde.get("time_received"))
        now = time.time()
        if heard and now - heard > LAST_S:
            return None
        km = haversine_nm(loc.lat, loc.lon, lat, lon) / NM_PER_KM
        brg = bearing_deg(loc.lat, loc.lon, lat, lon)
        direction = compass(brg)
        vel_v = _float(sonde.get("vel_v"))
        vel_h = _float(sonde.get("vel_h"))
        heading = _float(sonde.get("heading"))
        closing = None
        if heading is not None:
            to_home = bearing_deg(lat, lon, loc.lat, loc.lon)
            closing = abs((heading - to_home + 180) % 360 - 180) < 90
        mi = km / 1.609
        near = km <= float(self.settings.get("near_km", 25))
        site = t("unknown")                    # _name_launch_site fills this for the sondes shown
        manufacturer, subtype = sonde.get("manufacturer") or "", sonde.get("subtype") or sonde.get("type") or ""
        kind = f"{manufacturer} {subtype}".strip()
        freq = _float(sonde.get("frequency"))
        tz = local_tz(self.cfg)
        # Whole sentences per climb case: the subtitle and the Climb rate row.
        mi_text, ft_text, rate = f"{mi:.0f}", f"{alt * FT_PER_M:,.0f}", f"{abs(vel_v):.1f}" if vel_v is not None else ""
        if vel_v is None:
            climb = ""
            subtitle = t("{mi} mi {dir}, {ft} ft, altitude steady", mi=mi_text, dir=direction, ft=ft_text)
        elif vel_v > 0.3:
            climb = t("climbing at {rate} m/s", rate=rate)
            subtitle = t("{mi} mi {dir}, {ft} ft, climbing at {rate} m/s", mi=mi_text, dir=direction, ft=ft_text, rate=rate)
        elif vel_v < -0.3:
            climb = t("descending at {rate} m/s", rate=rate)
            subtitle = t("{mi} mi {dir}, {ft} ft, descending at {rate} m/s", mi=mi_text, dir=direction, ft=ft_text, rate=rate)
        else:
            climb = t("level at {rate} m/s", rate=rate)
            subtitle = t("{mi} mi {dir}, {ft} ft, level at {rate} m/s", mi=mi_text, dir=direction, ft=ft_text, rate=rate)
        if heading is None:
            heading_text = ""
        elif closing:
            heading_text = t("{heading}° ({dir}), toward here", heading=f"{heading:.0f}", dir=compass(heading))
        else:
            heading_text = f"{heading:.0f}° ({compass(heading)})"
        details = [[t("Serial"), serial],
                   [t("Altitude"), f"{alt * FT_PER_M:,.0f} ft ({alt / 1000:.1f} km)"],
                   [t("Climb rate"), climb],
                   [t("Ground speed"), f"{vel_h * 3.6:.0f} km/h ({vel_h * 2.237:.0f} mph)" if vel_h is not None else ""],
                   [t("Heading"), heading_text],
                   [t("Distance"), f"{mi:.1f} mi ({km:.0f} km)"],
                   [t("Bearing"), f"{brg:.0f}° ({direction})"],
                   [t("Launch site"), site],
                   [t("Frequency"), f"{freq:.3f} MHz" if freq else ""],
                   [t("Type"), kind],
                   [t("Temperature"), f"{sonde['temp']:.0f} °C" if isinstance(sonde.get("temp"), (int, float)) else ""],
                   [t("Last heard"), datetime.fromtimestamp(heard, tz).strftime("%-I:%M:%S%p").lower() if heard else ""],
                   [t("Heard by"), sonde.get("uploader_callsign") or ""],
                   [t("SondeHub"), f"https://sondehub.org/{serial}"]]
        if near and alt > OVERHEAD_M:
            phase = t("Overhead-ish: look {dir}, high", dir=direction)
        else:
            phase = t("Passing {mi} mi {dir}", mi=mi_text, dir=direction)
        return {"kind": "sonde", "key": serial, "priority": 1, "hold_s": 600,
                "title": t("Weather balloon {serial}", serial=serial),
                "subtitle": subtitle,
                "detail": t("launched from {site}", site=site), "detail2": kind,
                "route": "", "phase": phase, "tone": "info",
                "stats": f"{alt * FT_PER_M:,.0f} ft  {vel_h * 2.237:.0f} mph  {mi:.1f} mi {direction}" if vel_h is not None else f"{alt * FT_PER_M:,.0f} ft  {mi:.1f} mi {direction}",
                "dst": km * NM_PER_KM,
                "photo": PHOTO, "photo_credit": None, "photo_link": f"https://sondehub.org/{serial}",
                "timer_mode": "age", "timer_epoch": None,
                "details": [[k, v] for k, v in details if v],
                "_km": km, "_alt_m": alt, "_closing": closing, "_lat": lat, "_lon": lon}

    def _worth_a_tile(self, det: dict) -> bool:
        near = det["_km"] <= float(self.settings.get("near_km", 25))
        return near or (det["_alt_m"] > HIGH_M and bool(det["_closing"]))

    # The nearest site's launches ----------------------------------------------------------

    def _next_launch(self, now: float) -> list[dict]:
        """The next scheduled release from the nearest official station, as a
        Next up entry; nothing until the site list has been fetched."""
        site = self._launch_site
        if site is None:
            return []
        utc = datetime.fromtimestamp(now, timezone.utc)
        candidates = []
        for day in (0, 1):
            base = (utc + timedelta(days=day)).replace(minute=0, second=0, microsecond=0)
            for h in _sounding_hours_utc(site):
                candidates.append(base.replace(hour=(h - RELEASE_BEFORE_H) % 24))
        nxt = min((c for c in candidates if c.timestamp() + 600 >= now), key=lambda c: c.timestamp())
        at = int(nxt.timestamp())
        when = datetime.fromtimestamp(at, local_tz(self.cfg)).strftime("%a %-I:%M%p").lower().capitalize()
        short = _short_site_name(site)
        name, country = _site_name(site)
        station = str(site.get("station"))
        km, direction = site["_km"], compass(site["_bearing"])
        burst = site.get("burst_altitude")
        if isinstance(burst, (int, float)) and burst > 0:
            usually = t("climbs to about {km} km in about 90 minutes, drifting with the winds aloft, then the balloon bursts and the sonde parachutes down",
                        km=f"{burst / 1000:.0f}")
        else:
            usually = t("climbs to 25 to 33 km in about 90 minutes, drifting with the winds aloft, then the balloon bursts and the sonde parachutes down")
        station_name = f"{'NWS ' if country == 'United States' else ''}{name or short}"
        return [{"kind": "sonde", "key": f"sonde-launch-{station}-{nxt.strftime('%Y-%m-%d')}-{nxt.hour:02d}",
                 "title": t("Weather balloon launch, {site}", site=short.removeprefix("NWS ")),
                 "sub": t("drifts this way on the winds aloft; on the board when it is near"),
                 "at_epoch": at, "end_epoch": at + 600, "icon": "balloon", "image": PHOTO, "strip": False,
                 "details": [[t("Station"), t("{name} (WMO {station})", name=station_name, station=station)],
                             [t("Release"), t("{when} ({hour}:00 UTC, for the {sounding}Z sounding)", when=when, hour=f"{nxt.hour:02d}",
                                              sounding=f"{(nxt.hour + RELEASE_BEFORE_H) % 24:02d}")],
                             [t("Distance"), t("about {km} km ({mi} mi) to the {dir}", km=f"{km:.0f}", mi=f"{km / KM_PER_MI:.0f}", dir=direction)],
                             [t("Usually"), usually],
                             [t("Track live"), "https://sondehub.org/"]]}]

    # Simulation ----------------------------------------------------------------------------

    def simulate(self) -> dict:
        """A fake sonde 12 km NW at 18 km altitude, drifting this way."""
        loc = self.cfg.location
        d_lat = 12 * math.cos(math.radians(315)) / 111.32
        d_lon = 12 * math.sin(math.radians(315)) / (111.32 * math.cos(math.radians(loc.lat)))
        sonde = {"serial": f"SIM{int(time.time()) % 100000}", "lat": loc.lat + d_lat, "lon": loc.lon + d_lon, "alt": 18_000.0,
                 "vel_v": 5.1, "vel_h": 22.0, "heading": 135.0, "frequency": 404.5, "temp": -58.0,
                 "manufacturer": "Graw", "type": "DFM", "subtype": "DFM17", "uploader_callsign": t("simulated"),
                 "datetime": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
        det = self._detection(sonde)
        site = self._launch_site or nearest_launch_site(self.cfg)
        name = t("{name} (simulated)", name=_short_site_name(site) if site else t("a weather service site"))
        det["detail"] = t("launched from {site}", site=name)
        det["details"] = [[k, name if k == t("Launch site") else v] for k, v in det["details"]]
        return _public(det)


def _public(det: dict) -> dict:
    """The detection without the working fields (_km and friends) the sifting used."""
    return {k: v for k, v in det.items() if not k.startswith("_")}


def _epoch(iso: str | None) -> float | None:
    if not iso:
        return None
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _float(v) -> float | None:
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None
