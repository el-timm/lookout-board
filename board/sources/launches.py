"""Rocket launches that could be seen from the location.

Launch Library 2 (The Space Devs, https://ll.thespacedevs.com/) lists every
upcoming launch with its pad coordinates. The free tier allows 15 requests an
hour; the board asks every 30 minutes and backs off to an hour after a 429.
A launch counts when its pad is within `max_km` (for a board in central North
Carolina, Wallops Island is about 400 km away and the Cape about 900; the
settings page works the figures out for the configured location) and its
NET falls inside the next `horizon_days`. Placeholders dated to a month or a
quarter are skipped until the NET firms up to a day.

Each launch becomes an `upcoming` entry (Next up and the bottom strip) with a
tile from ten minutes before the NET to fifteen minutes after it. Whether it
is a night launch, the kind that shows from hundreds of km away as a moving
orange point, comes from the Sun's altitude at the NET (PyEphem).
"""

from __future__ import annotations

import logging
import math
import time
from datetime import datetime, timedelta, timezone

import ephem
import requests

from board.config import Config
from board.geo import NM_PER_KM, bearing_deg, compass, haversine_nm
from board.i18n import t
from board.sun import local_tz

log = logging.getLogger(__name__)

LL2_URL = "https://ll.thespacedevs.com/2.2.0/launch/upcoming/"
LL2_PARAMS = {"limit": 30, "mode": "detailed"}
BACKOFF_S = 3600                    # after a 429: the free tier is 15 requests an hour
PARSE_S = 30                        # how often the cached feed is re-sifted (settings, horizon)
TILE_BEFORE_S = 10 * 60
TILE_AFTER_S = 15 * 60
# NET precisions worth a countdown; coarser ones (Month, Quarter, Year) are placeholders.
FIRM_PRECISION = {"Second", "Minute", "Hour", "Day"}
# Pad location names as people say them. Anything else keeps the part before the first comma.
SHORT_PLACE = {"Wallops Flight Facility": "Wallops Island", "Cape Canaveral SFS": "Cape Canaveral",
               "Kennedy Space Center": "Kennedy Space Center"}
# Launch sites with regular orbital traffic, for the settings page's "how far
# is the nearest pad" sentence: (name as people say it, lat, lon).
NOTABLE_SITES = [
    ("Cape Canaveral", 28.49, -80.58), ("Wallops Island", 37.84, -75.49), ("Vandenberg", 34.74, -120.57),
    ("Starbase, Boca Chica", 25.99, -97.16), ("Kodiak", 57.44, -152.34), ("Kourou", 5.24, -52.77),
    ("Baikonur", 45.96, 63.31), ("Plesetsk", 62.93, 40.58), ("Vostochny", 51.88, 128.33),
    ("Tanegashima", 30.40, 130.97), ("Sriharikota", 13.73, 80.23), ("Jiuquan", 40.96, 100.29),
    ("Wenchang", 19.61, 110.95), ("Taiyuan", 38.85, 111.61), ("Xichang", 28.25, 102.03),
    ("Mahia", -39.26, 177.86), ("Esrange, Kiruna", 67.89, 21.10), ("Andoya", 69.29, 16.02),
    ("SaxaVord, Shetland", 60.82, -0.77), ("Naro, Goheung", 34.43, 127.54),
]


def nearby_pads_sentence(cfg: Config) -> str:
    """"From Springfield, Wallops Island is about 400 km away and Cape
    Canaveral about 900.": the two nearest launch sites, worked out from the
    configured location, for the settings page."""
    from board.config import place_name
    loc = cfg.location
    near = sorted(((haversine_nm(loc.lat, loc.lon, lat, lon) / NM_PER_KM, name) for name, lat, lon in NOTABLE_SITES))[:2]
    if not near:
        return ""
    def km(d: float) -> str:
        return f"{round(d, -2) if d >= 1000 else round(d, -1):,.0f}"
    (d1, n1), (d2, n2) = near
    where = place_name(cfg) if (cfg.location.place or "").strip() else t("here")
    return t("From {where}, {site1} is about {km1} km away and {site2} about {km2}.",
             where=where, site1=n1, km1=km(d1), site2=n2, km2=km(d2))


def _epoch(iso: str | None) -> float | None:
    if not iso:
        return None
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


class LaunchSource:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.session = requests.Session()
        self.session.headers["User-Agent"] = cfg.enrich.user_agent
        self._next = 0.0
        self._launches: list[dict] = []     # the feed's launches, kept across failed fetches
        self._parsed: list[dict] = []       # the ones that matter here, re-sifted every PARSE_S
        self._next_parse = 0.0
        self._sim: dict | None = None       # a fake launch from simulate(), gone after its window

    @property
    def settings(self) -> dict:
        return self.cfg.sources.get("launches", {})

    # Polling ------------------------------------------------------------------

    def poll(self) -> dict:
        now = time.time()
        if now >= self._next:
            self._next = now + float(self.settings.get("poll_s", 1800))
            self._fetch()
        if self._sim and now > self._sim["_net"] + TILE_AFTER_S:
            self._sim, self._next_parse = None, 0.0
        try:
            return self._output(now)
        except Exception as e:            # a surprise in the feed's shape must not stop the loop
            log.warning("launch feed parse failed: %s", e)
            return {}

    def _output(self, now: float) -> dict:
        """Next up entries for every launch that matters, and a tile for any in
        its liftoff window. Sifting the feed is cheap but not free, so it is
        redone every PARSE_S rather than every loop."""
        if now >= self._next_parse:
            self._next_parse = now + PARSE_S
            launches = list(self._launches) + ([self._sim] if self._sim else [])
            self._parsed = [p for p in (self._parse(l) for l in launches) if p]
        upcoming = [self._upcoming(p) for p in self._parsed]
        tiles = [self._tile(p, now) for p in self._parsed if p["net"] - TILE_BEFORE_S <= now <= p["net"] + TILE_AFTER_S]
        return {"upcoming": upcoming, "tiles": tiles}

    def _fetch(self) -> None:
        try:
            r = self.session.get(LL2_URL, params=LL2_PARAMS, timeout=20)
            if r.status_code == 429:
                self._next = time.time() + BACKOFF_S
                log.warning("launch feed rate-limited (429), backing off an hour")
                return
            r.raise_for_status()
            results = r.json().get("results")
            if not isinstance(results, list):
                raise ValueError("no results list")
            self._launches, self._next_parse = results, 0.0
        except (requests.RequestException, ValueError) as e:
            log.warning("launch feed failed: %s", e)

    # One launch ------------------------------------------------------------------

    def nearby(self, launch: dict) -> tuple[float, float] | None:
        """(distance km, bearing deg) from the location to the pad, or None without coordinates."""
        pad = launch.get("pad") or {}
        try:
            lat, lon = float(pad["latitude"]), float(pad["longitude"])
        except (KeyError, TypeError, ValueError):
            return None
        loc = self.cfg.location
        return haversine_nm(loc.lat, loc.lon, lat, lon) / NM_PER_KM, bearing_deg(loc.lat, loc.lon, lat, lon)

    def _parse(self, launch: dict) -> dict | None:
        """The fields the board uses, or None when the launch is too far, too
        vague, or outside the horizon."""
        s = self.settings
        geo = self.nearby(launch)
        if not geo:
            return None
        km, brg = geo
        if km > float(s.get("max_km", 900)):
            return None
        net = _epoch(launch.get("net"))
        if net is None:
            return None
        now = time.time()
        if net > now + float(s.get("horizon_days", 7)) * 86400 or net < now - TILE_AFTER_S:
            return None
        precision = ((launch.get("net_precision") or {}).get("name") or "")
        if precision and precision not in FIRM_PRECISION and not launch.get("_simulated"):
            return None
        rocket = ((launch.get("rocket") or {}).get("configuration") or {})
        pad = launch.get("pad") or {}
        place = (pad.get("location") or {}).get("name") or pad.get("name") or t("the pad")
        place = place.split(",")[0].strip()
        image = launch.get("image")
        if isinstance(image, dict):                   # the 2.3 shape, in case the feed moves
            image = image.get("image_url")
        return {
            "id": launch.get("id") or launch.get("slug") or launch.get("name"),
            "name": launch.get("name") or "",
            "rocket": rocket.get("name") or rocket.get("full_name") or t("Rocket"),
            "rocket_full": rocket.get("full_name") or rocket.get("name") or "",
            "provider": (launch.get("launch_service_provider") or {}).get("name") or "",
            "mission": (launch.get("mission") or {}).get("name") or "",
            "mission_type": (launch.get("mission") or {}).get("type") or "",
            "pad": pad.get("name") or "",
            "place": SHORT_PLACE.get(place, place),
            "place_full": (pad.get("location") or {}).get("name") or "",
            "km": km, "bearing": brg, "dir": compass(brg),
            "net": net,
            "window_start": _epoch(launch.get("window_start")),
            "window_end": _epoch(launch.get("window_end")),
            "status": (launch.get("status") or {}).get("name") or "",
            "status_abbrev": (launch.get("status") or {}).get("abbrev") or "",
            "probability": launch.get("probability"),
            "image": image if isinstance(image, str) and image.startswith("http") else None,
            "url": launch.get("url") or "",
            "night": self._is_night(net),
        }

    def _is_night(self, when: float) -> bool:
        """Sun more than 6 deg below the horizon here at the NET: a night launch,
        the kind whose plume and flame carry hundreds of km."""
        obs = ephem.Observer()
        obs.lat, obs.lon = str(self.cfg.location.lat), str(self.cfg.location.lon)
        obs.pressure = 0
        obs.date = datetime.fromtimestamp(when, timezone.utc)
        return math.degrees(float(ephem.Sun(obs).alt)) < -6

    # Output shapes -----------------------------------------------------------------

    def _clock(self, epoch: float | None) -> str:
        if not epoch:
            return ""
        return datetime.fromtimestamp(epoch, local_tz(self.cfg)).strftime("%a %-I:%M%p").lower().capitalize()

    def _details(self, p: dict) -> list[list[str]]:
        rows = [[t("Mission"), p["mission"] + (f" ({p['mission_type']})" if p["mission_type"] and p["mission"] else p["mission_type"])],
                [t("Rocket"), p["rocket_full"]], [t("Provider"), p["provider"]],
                [t("Pad"), f"{p['pad']}, {p['place_full']}" if p["pad"] and p["place_full"] else p["pad"] or p["place_full"]],
                [t("Distance"), t("{km} km ({mi} mi) to the {dir}, bearing {bearing}°",
                                  km=f"{p['km']:.0f}", mi=f"{p['km'] / 1.609:.0f}", dir=p["dir"], bearing=f"{p['bearing']:.0f}")],
                [t("Liftoff (NET)"), self._clock(p["net"])]]
        if p["window_start"] and p["window_end"] and p["window_end"] > p["window_start"]:
            rows.append([t("Window"), t("{start} to {end}", start=self._clock(p["window_start"]), end=self._clock(p["window_end"]))])
        rows += [[t("Sky here"), t("dark: a night launch") if p["night"] else t("daylight")],
                 [t("Status"), p["status"]],
                 [t("Weather go"), f"{p['probability']}%" if p["probability"] is not None else ""],
                 [t("Launch Library"), p["url"]]]
        return [[k, v] for k, v in rows if v]

    def _sub(self, p: dict) -> str:
        if p["night"]:
            return t("night launch: look {dir}, low; visible a couple of minutes after liftoff if the sky is clear", dir=p["dir"])
        return t("daylight launch: look {dir}, low; a faint plume a couple of minutes after liftoff if the sky is very clear", dir=p["dir"])

    def _upcoming(self, p: dict) -> dict:
        return {"kind": "launch", "key": p["id"],
                "title": t("{rocket} from {place}", rocket=p["rocket"], place=p["place"]), "sub": self._sub(p),
                "at_epoch": int(p["net"]), "end_epoch": int(p["net"]) + 900,
                "icon": "rocket", "image": p["image"], "strip": True,
                "details": self._details(p)}

    def _tile(self, p: dict, now: float) -> dict:
        if now < p["net"]:
            phase = t("Liftoff in {min} min", min=max(1, int(round((p["net"] - now) / 60))))
            timer_mode = "eta"
        else:
            phase = t("Lifting off now: look {dir}", dir=p["dir"])
            timer_mode = "age"
        km = f"{p['km']:.0f}"
        detail = t("{km} km {dir}, night launch", km=km, dir=p["dir"]) if p["night"] else t("{km} km {dir}, daylight launch", km=km, dir=p["dir"])
        return {"kind": "launch", "key": p["id"], "priority": 1, "hold_s": 60,
                "title": t("{rocket} from {place}", rocket=p["rocket"], place=p["place"]), "subtitle": p["mission"] or p["provider"],
                "detail": detail,
                "detail2": p["status"], "route": "", "phase": phase, "tone": "departure",
                "stats": f"{p['provider']}  {p['pad']}".strip(), "dst": p["km"] * NM_PER_KM,
                "photo": p["image"], "photo_credit": "Launch Library 2" if p["image"] else None, "photo_link": p["url"] or None,
                "timer_mode": timer_mode, "timer_epoch": int(p["net"]),
                "details": self._details(p)}

    # Simulation ---------------------------------------------------------------------

    def simulate(self) -> dict:
        """A fake Antares from Wallops lifting off in eight minutes: the tile with
        its countdown now, and the Next up entry on the next poll."""
        net = datetime.now(timezone.utc) + timedelta(minutes=8)
        iso = lambda d: d.strftime("%Y-%m-%dT%H:%M:%SZ")
        self._sim = {
            "_simulated": True, "_net": net.timestamp(),
            "id": f"sim-{int(net.timestamp())}", "name": "Antares 330 | Cygnus NG-99 (simulated)",
            "net": iso(net), "window_start": iso(net), "window_end": iso(net + timedelta(minutes=5)),
            "net_precision": {"name": "Minute"}, "status": {"name": "Go for Launch", "abbrev": "Go"},
            "probability": 80, "image": None, "url": "https://ll.thespacedevs.com/",
            "rocket": {"configuration": {"name": "Antares", "full_name": "Antares 330"}},
            "launch_service_provider": {"name": "Northrop Grumman"},
            "mission": {"name": t("{name} (simulated)", name="Cygnus NG-99"), "type": "Resupply"},
            "pad": {"name": "Pad 0A", "latitude": "37.8337", "longitude": "-75.4881",
                    "location": {"name": "Wallops Flight Facility, Virginia, USA"}},
        }
        self._next_parse = 0.0
        return self._tile(self._parse(self._sim), time.time())
