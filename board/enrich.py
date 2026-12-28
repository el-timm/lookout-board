"""Look up who an aircraft is and where it is going. Cached on disk.

Order: fields already in the sighting (readsb / aggregator) -> adsbdb route
and aircraft (free) -> planespotters photo (free) -> AeroAPI (paid, optional,
only when the route is still unknown).
"""

from __future__ import annotations

import json
import re
import logging
import os
import random
import time
from pathlib import Path

import requests

from board.config import Config
from board.geo import haversine_nm
from board.i18n import t
from board.tracker import Event

log = logging.getLogger(__name__)
LOOKUP_CACHE_DAYS = 30      # JSON lookup files untouched this long are deleted by purge()

ADSBDB = "https://api.adsbdb.com/v0"
PLANESPOTTERS = "https://api.planespotters.net/pub/photos/hex/{hex}"
CACHE_TTL_S = 24 * 3600


class Enricher:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.cache_dir = Path(cfg.enrich.cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.session = requests.Session()
        self.session.headers["User-Agent"] = cfg.enrich.user_agent
        # One door to FlightAware, shared with the followed flights, so the
        # monthly count on the Lookups page covers every call.
        from board.flights import AeroApi
        self.aero = AeroApi(cfg, self.session)
        self._sighting_photos: dict[str, tuple[float, dict]] = {}
        self._next_purge = 0.0

    # Cache ----------------------------------------------------------------

    def _cached(self, name: str, fetch, ttl: float = CACHE_TTL_S):
        p = self.cache_dir / f"{name}.json"
        if p.exists() and time.time() - p.stat().st_mtime < ttl:
            return json.loads(p.read_text())
        try:
            val = fetch()
        except (requests.RequestException, ValueError) as e:
            log.warning("lookup %s failed: %s", name, e)
            return None
        p.write_text(json.dumps(val))
        return val

    def _get_json(self, url: str, **kw):
        r = self.session.get(url, timeout=10, **kw)
        if r.status_code == 404:
            return {}
        r.raise_for_status()
        return r.json()

    # Lookups --------------------------------------------------------------

    def route(self, callsign: str) -> dict:
        d = self._cached(f"route-{callsign}", lambda: self._get_json(f"{ADSBDB}/callsign/{callsign}"))
        fr = (d or {}).get("response", {})
        fr = fr.get("flightroute") if isinstance(fr, dict) else None
        if not fr:
            return {}
        return {
            "airline": (fr.get("airline") or {}).get("name"),
            "flight_iata": fr.get("callsign_iata"),      # DL1119: the marketed flight, as a passenger knows it
            "origin": _airport(fr.get("origin")),
            "destination": _airport(fr.get("destination")),
            "route_source": "adsbdb",
        }

    def aircraft(self, reg: str) -> dict:
        d = self._cached(f"aircraft-{reg}", lambda: self._get_json(f"{ADSBDB}/aircraft/{reg}"))
        ac = (d or {}).get("response", {})
        ac = ac.get("aircraft") if isinstance(ac, dict) else None
        if not ac:
            return {}
        return {
            "type_name": ac.get("type"),
            "manufacturer": ac.get("manufacturer"),
            "owner": ac.get("registered_owner"),
            "photo_fallback": ac.get("url_photo_thumbnail"),
        }

    def photo(self, hex_: str) -> dict:
        d = self._cached(f"photo-{hex_}", lambda: self._get_json(PLANESPOTTERS.format(hex=hex_)))
        photos = (d or {}).get("photos") or []
        if not photos:
            return {}
        p = photos[0]
        return {
            "photo": p["thumbnail_large"]["src"],
            "photo_link": p["link"],
            "photographer": p.get("photographer"),
        }

    def _main_airport(self):
        from board.config import main_airport
        return main_airport(self.cfg)

    def _direction(self, ev: Event) -> str | None:
        """'dep' if the aircraft is leaving the main airport, 'arr' if going to it, else None.

        Flight numbers run several legs a day (out to the main airport, then
        back), so the route must agree with what the aircraft is doing right now."""
        from board.phase import classify
        a = ev.data
        if a.get("from_airport"):
            return "dep"
        # The tone, not the text: the text is worded in the active language.
        _, tone = classify(ev, self.cfg)
        if tone == "departure":
            return "dep"
        if tone == "arrival":
            return "arr"
        return None

    def _route_fits(self, route: dict, direction: str | None) -> bool:
        """A route whose main-airport end is the wrong end for the aircraft's direction is a different leg."""
        ap = self._main_airport()
        if not ap or not direction:
            return True
        o, d = (route.get("origin") or {}).get("icao"), (route.get("destination") or {}).get("icao")
        if direction == "dep" and d == ap.icao and o != ap.icao:
            return False
        if direction == "arr" and o == ap.icao and d != ap.icao:
            return False
        return True

    def aeroapi_route(self, ident: str, direction: str | None = None) -> dict:
        if not self.aero.enabled():
            return {}

        def fetch():
            d = self.aero.get(f"/flights/{ident}", {"max_pages": 1})
            if d is None:
                raise requests.RequestException("AeroAPI did not answer")
            return d

        # Legs change through the day, so this cache is short and keyed by direction.
        d = self._cached(f"aeroapi-{ident}-{direction or 'any'}", fetch, ttl=3 * 3600)
        flights = (d or {}).get("flights") or []
        ap = self._main_airport()
        here = ap.icao if ap else None
        if direction == "dep" and here:
            # The leg that starts here: in the air already, else the one about to.
            legs = [f for f in flights if (f.get("origin") or {}).get("code_icao") == here]
            legs = [f for f in legs if f.get("actual_off") and not f.get("actual_on")] or \
                   [f for f in legs if not f.get("actual_on")] or legs
        elif direction == "arr" and here:
            legs = [f for f in flights if (f.get("destination") or {}).get("code_icao") == here]
            legs = [f for f in legs if f.get("actual_off") and not f.get("actual_on")] or \
                   [f for f in legs if not f.get("actual_on")] or legs
        else:
            legs = []
        live = legs or [f for f in flights if f.get("actual_off") and not f.get("actual_on")] or flights
        if not live:
            return {}
        f = live[0]
        log.info("route from aeroapi for %s: %s -> %s", ident,
                 (f.get("origin") or {}).get("code_iata"), (f.get("destination") or {}).get("code_iata"))
        # AeroAPI names the airline only by code; the name comes from the other sources.
        return {
            "flight_iata": f.get("ident_iata"),
            "codeshares": [c for c in (f.get("codeshares_iata") or []) if c],
            "origin": _aeroapi_airport(f.get("origin")),
            "destination": _aeroapi_airport(f.get("destination")),
            "route_source": "aeroapi",
        }

    # Entry point ----------------------------------------------------------

    def enrich(self, ev: Event) -> None:
        if ev.enriched or ev.kind != "aircraft":
            if ev.kind == "train" and not ev.enriched:
                ev.info = self._train_info(ev)
                ev.enriched = True
            elif ev.kind == "bird" and not ev.enriched:
                ev.info = self._bird_info(ev)
                ev.enriched = True
            elif not ev.enriched:
                ev.info = self._generic_info(ev)
                ev.enriched = True
            return
        a = ev.data
        info = {
            "callsign": a.get("flight") or None,
            "registration": a.get("r"),
            "type": a.get("t"),
            "type_name": a.get("desc"),
            "owner": a.get("ownOp"),
            # Feed flag bit 0 marks military aircraft (Coast Guard, Air Force,
            # Army); they often have no operator in the free databases.
            "military": bool((a.get("dbFlags") or 0) & 1),
        }
        if a.get("r"):
            info.update({k: v for k, v in self.aircraft(a["r"]).items() if v})
        if a.get("flight"):
            direction = self._direction(ev)
            route = self.route(a["flight"])
            if route.get("origin") and (not self._route_plausible(route) or not self._route_fits(route, direction)):
                # Airlines reuse flight numbers: a stale or wrong-leg database route
                # (no endpoint near here, or the main airport at the wrong end
                # for what the aircraft is doing) cannot be this flight.
                log.info("adsbdb route for %s does not fit (direction %s), ignoring", a["flight"], direction)
                route = {k: v for k, v in route.items() if k in ("airline", "flight_iata")}   # the name is right even when the leg is not
            info.update(route)
            if not info.get("origin"):
                info.update(self.aeroapi_route(a["flight"], direction))
        if ev.tier != "high":                   # a mention has no picture: save the lookups
            info.update(self.photo(a["hex"]))
        if not info.get("photo") and info.get("photo_fallback") and ev.tier != "high":
            info["photo"] = info["photo_fallback"]
        if not info.get("photo") and ev.tier != "high":
            # No photo of this airframe (military and many helicopters): a
            # picture of the type from Wikipedia, marked as such.
            info.update(self._type_photo(info.get("manufacturer"), info.get("type_name") or a.get("desc"), a.get("t")))
        if info.get("photo"):
            info["photo_src"] = info["photo"]
            key = info.get("photo_key") or a["hex"]            # type pictures are cached once per type
            path = self.photo_file(key, info["photo"]) or (self.photo_file(key, info["photo_fallback"]) if info.get("photo_fallback") else None)
            if path:
                info["photo_path"] = path
                info["photo"] = f"/photo/{Path(path).name}"     # served from this board
        ev.info = info
        ev.enriched = True

    def _type_photo(self, manufacturer: str | None, type_name: str | None, type_code: str | None) -> dict:
        """Wikipedia's lead image for the aircraft type, found once per type:
        by the type name ("MH-65E Dolphin") when the databases gave one, else
        by the ICAO code ("E55P"), which Wikipedia's search resolves for most
        types. Credited as a picture of the type, not this aircraft."""
        if not type_name and not type_code:
            return {}
        query = f"{manufacturer or ''} {type_name}".strip() if type_name else None
        slug = "".join(c if c.isalnum() else "-" for c in (type_code or type_name).lower())
        found = self._cached(f"type-photo-{slug}", lambda: self._type_photo_lookup(query, type_code) or {"none": True})
        if not found or found.get("none"):
            return {}
        return {"photo": found["photo"], "photo_fallback": found.get("photo_fallback"),
                "photo_link": found.get("photo_link"), "photographer": t("Wikipedia, a {title}", title=found["title"]), "photo_is_type": True,
                "photo_key": f"type-{slug}"}

    def _type_photo_lookup(self, query: str | None, type_code: str | None = None) -> dict | None:
        from board import wiki
        # With a type name, search for it; with only the ICAO code (the databases
        # knew the registration but not the model), search by the code.
        title = wiki.search_title(self.session, query) if query else (wiki.search_type_by_code(self.session, type_code) if type_code else None)
        img = wiki.lead_image(self.session, title) if title else None
        if not img:
            return None
        return dict(img, title=title)

    def photo_file(self, key: str, url: str, max_width: int | None = None) -> str | None:
        """Fetch a photo into the local cache (once), downscaled, and return its path.

        A cache hit touches the file so its expiry clock restarts; see purge().
        The LED composer reads the file and the screen loads it from /photo/.
        """
        p = self.cache_dir / f"photo-{key}.jpg"
        if p.exists():
            if p.stat().st_size > 0:
                os.utime(p, None)
                return str(p)
            p.unlink(missing_ok=True)        # an empty file: a power cut caught an earlier write; fetch again
        max_width = max_width or self.cfg.enrich.photo_max_width
        try:
            r = self.session.get(url, timeout=20)
            r.raise_for_status()
            data = r.content
            from io import BytesIO
            from PIL import Image
            im = Image.open(BytesIO(data)).convert("RGB")
            if im.width > max_width:
                im.thumbnail((max_width, max_width * 10))
            buf = BytesIO()
            im.save(buf, "JPEG", quality=85)
            tmp = p.with_suffix(".jpg.tmp")
            with open(tmp, "wb") as fp:        # written whole, flushed, then renamed: never a half file under the name
                fp.write(buf.getvalue())
                fp.flush()
                os.fsync(fp.fileno())
            os.replace(tmp, p)
            return str(p)
        except (requests.RequestException, OSError) as e:
            log.warning("photo download failed for %s: %s", key, e)
            return None

    def purge(self) -> None:
        """Delete cached photos nobody has used for photo_cache_days. Runs hourly."""
        now = time.time()
        if now < self._next_purge:
            return
        self._next_purge = now + 3600
        cutoff = now - self.cfg.enrich.photo_cache_days * 86400
        removed = 0
        for p in self.cache_dir.glob("photo-*.jpg"):
            try:
                if p.stat().st_mtime < cutoff:
                    p.unlink()
                    removed += 1
            except OSError:
                pass
        if removed:
            log.info("photo cache: removed %d photos unused for %g days", removed, self.cfg.enrich.photo_cache_days)
        # The lookup caches (routes, aircraft, photo records, one small JSON file
        # per callsign or hex) are reused for a day at most, so a file nobody has
        # touched in a month is dead weight; a busy approach makes thousands.
        cutoff = now - LOOKUP_CACHE_DAYS * 86400
        stale = 0
        for p in self.cache_dir.glob("*.json"):
            try:
                if p.stat().st_mtime < cutoff:
                    p.unlink()
                    stale += 1
            except OSError:
                pass
        if stale:
            log.info("lookup cache: removed %d files untouched for %d days", stale, LOOKUP_CACHE_DAYS)

    def _route_plausible(self, route: dict) -> bool:
        loc = self.cfg.location
        for k in ("origin", "destination"):
            ap = route.get(k) or {}
            if ap.get("lat") is not None and \
                    haversine_nm(loc.lat, loc.lon, ap["lat"], ap["lon"]) <= self.cfg.enrich.route_sanity_nm:
                return True
        return False

    def _train_info(self, ev: Event) -> dict:
        d = ev.data
        if d.get("railroad"):
            # The detector knows the train (Amtrak feed): use its details.
            status = []
            if d.get("next_stop"):
                status.append(t("next {stop}", stop=d["next_stop"]))
            if d.get("delay_min") is not None:
                status.append(t("on time") if d["delay_min"] <= 0 else t("{m} min late", m=d["delay_min"]))
            info = {
                "railroad": d["railroad"], "symbol": d.get("symbol"), "line": d.get("route"),
                "direction": d.get("direction"), "origin_name": d.get("origin"),
                "destination_name": d.get("destination"), "status": ", ".join(status),
                "speed_mph": d.get("speed_mph"),
            }
            photos = self.cfg.rail.route_photos
            src = photos.get(d.get("route") or "") or photos.get("default")
            slug = f"route-{d.get('route')}" if photos.get(d.get("route") or "") else "route-default"
            info.update(self._stock_photo(src, slug))
            return info
        # A local detection on the nearest line: fall back to the known-trains table.
        trains = self.cfg.rail.known_trains
        lines = self.cfg.rail.lines
        info = {
            "railroad": lines[0]["operator"] if lines else None,
            "line": lines[0]["name"] if lines else None,
            "direction": d.get("direction"),
        }
        if d.get("source") == "eot":
            # The rear-end device says whether the train is rolling.
            info["status"] = (t("Passing now") if d.get("moving") else t("Stopped on the line")) if ev.tier == "near" else ""
        if trains:
            train = trains[0]
            info.update({"symbol": train.get("symbol"), "description": train.get("description"),
                         "typical_power": train.get("typical_power")})
            info.update(self._stock_photo(train, f"train-{train.get('symbol')}"))
        return info

    def _generic_info(self, ev: Event) -> dict:
        """An extra source's detection: cache its picture like every other."""
        d = ev.data
        info = {"photographer": d.get("photo_credit"), "photo_link": d.get("photo_link")}
        photo = d.get("photo")
        if photo and photo.startswith("/"):
            info["photo"] = photo                       # bundled under board/static
        elif photo:
            slug = "".join(c if c.isalnum() else "-" for c in f"{ev.kind}-{d.get('photo_key') or d.get('key') or 'x'}".lower())
            path = self.photo_file(slug, photo)
            if path:
                info.update({"photo": f"/photo/{Path(path).name}", "photo_path": path})
        return info

    def _bird_info(self, ev: Event) -> dict:
        d = ev.data
        info = {"name": d.get("name"), "sci_name": d.get("sci_name"), "count": d.get("count"),
                "where": d.get("where"), "when": d.get("when"), "link": d.get("link")}
        if d.get("lat") is not None and d.get("lon") is not None:
            from board.geo import bearing_deg, compass
            loc = self.cfg.location
            nm = haversine_nm(loc.lat, loc.lon, d["lat"], d["lon"])
            if nm < 0.15:
                info["distance"] = t("right here")
            else:
                direction = compass(bearing_deg(loc.lat, loc.lon, d["lat"], d["lon"]))
                if self.cfg.weather.units == "metric":
                    info["distance"] = t("{n} km {direction}", n=f"{nm * 1.852:.1f}", direction=direction)
                else:
                    info["distance"] = t("{n} mi {direction}", n=f"{nm * 1.1508:.1f}", direction=direction)
        if d.get("photo"):
            slug = "bird-" + "".join(c if c.isalnum() else "-" for c in (d.get("name") or "bird").lower())
            path = self.photo_file(slug, d["photo"]) or (self.photo_file(slug, d["photo_fallback"]) if d.get("photo_fallback") else None)
            if path:
                info.update({"photo": f"/photo/{Path(path).name}", "photo_path": path,
                             "photographer": d.get("credit"), "photo_link": d.get("photo_link")})
        return info

    def sighting_photo(self, a: dict) -> dict:
        """Photo and credit for an aircraft that is not an event (next up): the
        tile's chain, by hex then registration then type, remembered per hex
        for ten minutes so the polling loop does not repeat the lookups."""
        hex_ = a.get("hex") or ""
        hit = self._sighting_photos.get(hex_)
        if hit and time.time() - hit[0] < 600:
            return hit[1]
        info = self.photo(hex_) if hex_ else {}
        ac = self.aircraft(a["r"]) if a.get("r") else {}
        if not info.get("photo") and ac.get("photo_fallback"):
            info["photo"] = ac["photo_fallback"]
        if not info.get("photo"):
            info.update(self._type_photo(ac.get("manufacturer"), ac.get("type_name") or a.get("desc"), a.get("t")))
        out = {}
        if info.get("photo"):
            key = info.get("photo_key") or hex_
            path = self.photo_file(key, info["photo"]) or (self.photo_file(key, info["photo_fallback"]) if info.get("photo_fallback") else None)
            if path:
                out = {"photo": f"/photo/{Path(path).name}", "photo_credit": info.get("photographer")}
        self._sighting_photos[hex_] = (time.time(), out)
        return out

    def route_photo(self, route: str | None) -> dict:
        """The stock photo for a train route (or the default), as the tile uses."""
        photos = self.cfg.rail.route_photos
        src = photos.get(route or "") or photos.get("default")
        slug = f"route-{route}" if photos.get(route or "") else "route-default"
        out = self._stock_photo(src, slug)
        return {"photo": out["photo"], "photo_credit": out.get("photographer")} if out.get("photo") else {}

    def _stock_photo(self, src: dict | None, slug: str) -> dict:
        """A configured stock photo (or one of a list, chosen per event).

        The image is cached and downscaled once; the LED tile reads the file
        and the screen loads it from this server's /photo/ route, so the
        tablet never fetches a multi-megabyte original from a third party.
        """
        if not src:
            return {}
        choices = src.get("photos") or ([src] if src.get("photo") else [])
        choices = [c for c in choices if c.get("photo")]
        if not choices:
            return {}
        pick = random.choice(choices)
        key = slug.replace("/", "-").replace(" ", "-") + f"-{choices.index(pick)}"
        out = {"photo": pick["photo"], "photo_src": pick["photo"], "photographer": pick.get("credit"), "photo_link": pick.get("link")}
        path = self.photo_file(key, pick["photo"])
        if path:
            out["photo_path"] = path
            out["photo"] = f"/photo/{Path(path).name}"
        return out


def _airport(ap: dict | None) -> dict | None:
    if not ap:
        return None
    return {"iata": ap.get("iata_code"), "icao": ap.get("icao_code"),
            "city": ap.get("municipality"), "name": ap.get("name"),
            "lat": ap.get("latitude"), "lon": ap.get("longitude")}


def marketed(code: str | None) -> str | None:
    """"DL1119" as a passenger reads it: "DL 1119". The two-character IATA
    airline code (letters or digits: DL, B6, 9E) and the flight number apart.
    Anything else (a callsign, a registration) comes back unchanged."""
    if not code:
        return None
    m = re.match(r"^([A-Z0-9]{2})(\d{1,4}[A-Z]?)$", code.strip().upper())
    return f"{m.group(1)} {m.group(2)}" if m else code.strip()


def flight_name(info: dict) -> str | None:
    """The tile's name for an airline flight: the marketed form when a lookup
    supplied one, else nothing (the caller falls back to the callsign)."""
    return marketed(info.get("flight_iata")) if info.get("flight_iata") else None


def _aeroapi_airport(ap: dict | None) -> dict | None:
    if not ap:
        return None
    return {"iata": ap.get("code_iata"), "icao": ap.get("code_icao"),
            "city": ap.get("city"), "name": ap.get("name")}
