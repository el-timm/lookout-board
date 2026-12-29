"""Plants, insects, mammals and the rest reported nearby, from iNaturalist.

iNaturalist's API v1 (free, no key) lists recent observations around a point,
each with the observer's own photo. Birds are left out by default because
eBird covers them; the two merge in the screen's Nature panel, by day, ordered
by observation time (docs/more-sources.md, "nature").

One request every poll_s with a User-Agent naming the project, as the API's
recommended practices ask (about one request a second at most, no harvesting).
Place names are kept at the neighborhood grain the birds use: a place_guess
that is a street address or coordinates becomes the OpenStreetMap
neighborhood for the point, never the address.
"""

from __future__ import annotations

import logging
import re
import time
from datetime import date, datetime, timedelta
from datetime import time as dtime

import requests

from board.clock import when_label
from board.config import Config
from board.geo import bearing_deg, compass, haversine_nm
from board.i18n import t

log = logging.getLogger(__name__)

INAT = "https://api.inaturalist.org/v1/observations"
DEFAULT_TAXA = ["Plantae", "Insecta", "Mammalia", "Reptilia", "Amphibia", "Fungi", "Arachnida", "Mollusca"]
# iNaturalist iconic taxon -> (card kind, label on the tap sheet, shown through t()).
KINDS = {
    "Plantae": ("plant", "Plant"), "Insecta": ("insect", "Insect"), "Mammalia": ("mammal", "Mammal"),
    "Reptilia": ("reptile", "Reptile"), "Amphibia": ("amphibian", "Amphibian"), "Fungi": ("fungus", "Fungus"),
    "Arachnida": ("spider", "Spider"), "Mollusca": ("mollusc", "Mollusc"), "Aves": ("bird", "Bird"),
    "Actinopterygii": ("fish", "Fish"), "Animalia": ("animal", "Animal"), "Protozoa": ("protozoan", "Protozoan"),
    "Chromista": ("alga", "Alga"),
}
GRADES = {"research": "Research grade", "needs_id": "Needs identification", "casual": "Casual"}
# Reverse geocodes (one HTTP request each, remembered on disk) allowed per poll,
# so a page of fresh address-grain observations cannot stall the board loop.
MAX_LOOKUPS_PER_POLL = 5
# A place_guess whose first part is a street ("Mills Park Dr", "Abbey View Way",
# "123 Main St") or coordinates: address grain, replaced by the neighborhood.
STREET = re.compile(r"^[-\d]|\b(?:rd|road|dr|drive|st|street|ave|avenue|ln|lane|ct|court|blvd|boulevard|cir|circle|pl|place|"
                    r"pkwy|parkway|hwy|highway|way|ter|terrace|loop|trl|trail|path|row|sq|square|xing|crossing)\.?$", re.I)


class INaturalistSource:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.session = requests.Session()
        self.session.headers["User-Agent"] = cfg.enrich.user_agent
        self._next = 0.0
        self._cards: dict[int, dict] = {}       # observation id -> card, built once

    def settings(self) -> dict:
        return self.cfg.sources.get("inaturalist", {})

    def poll(self) -> dict:
        s = self.settings()
        if time.time() < self._next:
            return {}
        self._next = time.time() + float(s.get("poll_s", 900))
        loc = self.cfg.location
        d1 = date.today() - timedelta(days=int(s.get("back_days", 2)))
        taxa = s.get("taxa") or DEFAULT_TAXA
        try:
            r = self.session.get(INAT, params={
                "lat": round(loc.lat, 4), "lng": round(loc.lon, 4), "radius": float(s.get("radius_km", 7)),
                "d1": d1.isoformat(), "photos": "true", "quality_grade": "any", "order_by": "observed_on",
                "per_page": 50, "iconic_taxa": ",".join(taxa),
            }, timeout=20)
            r.raise_for_status()
            results = r.json().get("results") or []
        except (requests.RequestException, ValueError) as e:
            log.warning("inaturalist fetch failed: %s", e)
            return {}
        cards, lookups = [], 0
        for o in results:
            oid = o.get("id")
            card = self._cards.get(oid)
            if card is None:
                try:
                    card = self._card(o, allow_lookup=lookups < MAX_LOOKUPS_PER_POLL)
                except Exception as e:         # one odd record must not cost the rest
                    log.warning("inaturalist observation %s skipped: %s", oid, e)
                    continue
                if card is None:
                    continue
                status = card.pop("_where", "place")
                lookups += status == "looked_up"
                if status != "deferred":        # a deferred lookup is tried again next poll
                    self._cards[oid] = card
            self._refresh(card)                 # "today" becomes "yesterday" while a card is kept
            cards.append({k: v for k, v in card.items() if not k.startswith("_")})
        self._cards = {k: v for k, v in self._cards.items() if k in {o.get("id") for o in results}}
        return {"nature": cards}

    def _refresh(self, card: dict) -> None:
        """The parts of a card that depend on what day it is now: the caption,
        the phase line and the When row of the detail sheet."""
        if card.get("obs_ts") is None:
            return
        when = when_label(card["obs_ts"], self.cfg, card.get("_clock", True))
        card["when"] = when
        card["phase"] = t("Seen {when}, {dist}", when=when, dist=card["_dist"]) if card.get("_dist") else t("Seen {when}", when=when)
        card["details"] = [[k, v] for k, v in card["_head"] + [[t("When"), when]] + card["_tail"] if v]

    # One observation -> one card ------------------------------------------

    def _card(self, o: dict, allow_lookup: bool = True) -> dict | None:
        coords = ((o.get("geojson") or {}).get("coordinates")) or []
        if o.get("obscured") or len(coords) < 2 or coords[0] is None:
            return None                         # obscured or private: no honest place or distance
        lon, lat = float(coords[0]), float(coords[1])
        taxon = o.get("taxon") or {}
        kind, label = KINDS.get(taxon.get("iconic_taxon_name") or "", ("sighting", "Sighting"))
        sci = taxon.get("name") or ""
        name = (taxon.get("preferred_common_name") or sci or t("Something")).strip()
        name = name[:1].upper() + name[1:]      # iNaturalist writes common names in lower case
        obs_ts, when, clock = self._when(o)
        dist = self._distance(lat, lon)
        where, where_status = self._where(o, lat, lon, allow_lookup)
        photo = (o.get("photos") or [{}])[0]
        url = (photo.get("url") or "").replace("/square.", "/medium.")
        login = (o.get("user") or {}).get("login") or t("an observer")
        lic = self._licence(photo.get("license_code"))
        link = o.get("uri") or f"https://www.inaturalist.org/observations/{o.get('id')}"
        grade = o.get("quality_grade") or ""
        head = [[t("Species"), name]]
        if sci and sci != name:
            head.append([t("Scientific name"), sci])
        if taxon.get("rank") and taxon["rank"] != "species":
            head.append([t("Identified to"), taxon["rank"]])
        head.append([t("Observer"), login])
        tail = [[t("Where"), where], [t("From here"), dist],
                [t("Position"), f"{lat:.3f}, {lon:.3f}"],
                [t("Quality grade"), t(GRADES[grade]) if grade in GRADES else grade],
                [t("Photo license"), lic], [t("Reported on"), "iNaturalist"], [t("Observation"), link]]
        card = {
            "kind": kind, "kind_label": t(label), "key": f"inat-{o.get('id')}",
            "title": name, "subtitle": sci if sci != name else "",
            "phase": t("Seen {when}, {dist}", when=when, dist=dist), "when": when, "where": where, "obs_ts": obs_ts,
            "lat": lat, "lon": lon,
            "photo": url or None, "photo_credit": t("iNaturalist, {observer} ({license})", observer=login, license=lic), "photo_link": link,
            "details": [[k, v] for k, v in head + [[t("When"), when]] + tail if v],
            # kept with the card, never sent: what _refresh needs to redo the day words later
            "_where": where_status, "_dist": dist, "_clock": clock, "_head": head, "_tail": tail,
        }
        return card

    def _tz(self):
        if self.cfg.location.timezone:
            try:
                from zoneinfo import ZoneInfo
                return ZoneInfo(self.cfg.location.timezone)
            except Exception:
                return None
        return None

    def _when(self, o: dict) -> tuple[float | None, str, bool]:
        """(unix time, "today 10:40am", whether a clock time is known); a
        date-only observation is placed at noon and captioned by day alone."""
        tz = self._tz()
        iso = o.get("time_observed_at")
        try:
            if iso:
                dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
                dt = dt.astimezone(tz) if tz else dt.astimezone()
                clock = True
            else:
                d = date.fromisoformat(o.get("observed_on") or "")
                dt = datetime.combine(d, dtime(12)).replace(tzinfo=tz) if tz else datetime.combine(d, dtime(12)).astimezone()
                clock = False
        except ValueError:
            return None, o.get("observed_on_string") or t("recently"), True
        ts = dt.timestamp()
        return ts, when_label(ts, self.cfg, clock), clock

    def _distance(self, lat: float, lon: float) -> str:
        loc = self.cfg.location
        nm = haversine_nm(loc.lat, loc.lon, lat, lon)
        if nm < 0.15:
            return t("right here")
        dist = f"{nm * 1.852:.1f} km" if self.cfg.weather.units == "metric" else f"{nm * 1.1508:.1f} mi"
        return f"{dist} {compass(bearing_deg(loc.lat, loc.lon, lat, lon))}"

    def _where(self, o: dict, lat: float, lon: float, allow_lookup: bool) -> tuple[str, str]:
        """The place at neighborhood grain, and how it was found: "place" (the
        guess's first part), "looked_up" (a reverse geocode was spent) or
        "deferred" (the lookup budget was used up; the town for now).

        place_guess is usually a town ("Springfield") or a park and its town
        ("Riverside Park, Springfield, IL"); the first part is the place. A street or coordinates (STREET) is address grain and
        becomes the OpenStreetMap neighborhood instead.
        """
        parts = [p.strip() for p in (o.get("place_guess") or "").split(",") if p.strip()]
        first = parts[0] if parts else ""
        if first and not STREET.search(first):
            return first, "place"
        if not allow_lookup:
            return (parts[1] if len(parts) > 1 else t("nearby")), "deferred"
        from board.locate import place_name
        return (place_name(lat, lon) or (parts[1] if len(parts) > 1 else t("nearby"))), "looked_up"

    @staticmethod
    def _licence(code: str | None) -> str:
        if not code:
            return t("all rights reserved")
        code = code.upper()                     # cc-by-nc -> CC BY-NC, cc0 -> CC0
        return "CC " + code[3:] if code.startswith("CC-") else code

    # Debugging ---------------------------------------------------------------

    def simulate(self) -> dict:
        """One fake plant card. POST /simulate/inaturalist injects it through
        the tracker as a tile (kind "plant"), so it also carries tile fields."""
        from board.config import place_name
        now = time.time()
        loc = self.cfg.location
        card = self._card({
            "id": f"sim-{int(now)}", "obscured": False,
            "geojson": {"coordinates": [loc.lon + 0.012, loc.lat + 0.015]},
            "taxon": {"name": "Cercis canadensis", "preferred_common_name": "eastern redbud", "iconic_taxon_name": "Plantae", "rank": "species"},
            "time_observed_at": datetime.fromtimestamp(now - 300).astimezone().isoformat(),
            "place_guess": t("{name} (simulated)", name=place_name(self.cfg)), "quality_grade": "research",
            "user": {"login": "lookout"}, "photos": [{"url": "", "license_code": "cc-by-nc"}],
        }, allow_lookup=False)
        from board import wiki
        card.pop("_where", None)
        pic = wiki.lead_image(self.session, "Cercis canadensis") or {}
        # The thumbnail: Wikimedia serves it to any client, the original not always.
        card.update({"photo": pic.get("photo_fallback") or pic.get("photo"),
                     "photo_credit": t("Wikipedia (simulated sighting)"), "hold_s": 120, "tone": "info",
                     "subtitle": t("{name} (simulated)", name="Cercis canadensis")})
        return card
