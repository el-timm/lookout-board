"""Turn raw sightings into board events.

An aircraft event starts when a hex is first seen inside the zone, is updated
every poll while it stays inside, lingers for `linger_s` after it leaves, and
is then dropped. The same hex will not start a new event within `cooldown_s`.
A train event is held for `train_hold_s` after detection. Any number of events
can be active at once; the renderer decides how many to show.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from board.config import Config
from board.i18n import t


@dataclass
class Event:
    kind: str                      # "aircraft" | "train"
    key: str                       # hex for aircraft, detection id for trains
    first_seen: float
    last_seen: float
    data: dict = field(default_factory=dict)      # latest raw sighting
    info: dict = field(default_factory=dict)      # enrichment, filled once
    enriched: bool = False
    min_alt: float | None = None                  # lowest altitude seen in this event
    saw_descent: bool = False                     # descended below 4,000 ft at some point (go-around detection)
    runway: str | None = None                     # runway latched from geometry, e.g. "5L"
    tier: str = "near"                            # near: a tile; soon: heads-up tile before it arrives; high: one-line mention; filler: only when nothing else is on
    ended: float | None = None                    # set when the event leaves the board
    min_dst: float | None = None                  # nearest the location has seen it, in nm, and when:
    min_dst_at: float | None = None               # the observed closest approach, for the "passed ... ago" timer
    trail: list = field(default_factory=list)     # (time, lat, lon, alt_ft) where it has been, for the sheet's map

    def note_altitude(self) -> None:
        alt = self.data.get("alt_baro")
        rate = self.data.get("baro_rate") or self.data.get("geom_rate") or 0
        if isinstance(alt, (int, float)):
            self.min_alt = alt if self.min_alt is None else min(self.min_alt, alt)
            if rate < -250 and alt < 4000:
                self.saw_descent = True
        dst = self.data.get("dst")
        if dst is not None and (self.min_dst is None or dst < self.min_dst):
            self.min_dst, self.min_dst_at = dst, self.last_seen

    TRAIL_MAX = 240                               # points kept; a 1 s radio feed thins itself below

    def note_position(self) -> None:
        """Remember this fix. Aircraft carry lat and lon at the top level; a
        train or ship detection carries them in its `map` block."""
        a = self.data if self.data.get("lat") is not None else (self.data.get("map") or {})
        if a.get("lat") is None or a.get("lon") is None:
            return
        alt = a.get("alt_geom") if isinstance(a.get("alt_geom"), (int, float)) else a.get("alt_baro")
        if not isinstance(alt, (int, float)):
            alt = None
        if self.trail:
            t, lat, lon, _ = self.trail[-1]
            if self.last_seen - t < 4 and abs(lat - a["lat"]) < 0.0005 and abs(lon - a["lon"]) < 0.0005:
                return                        # the same fix again
        self.trail.append((self.last_seen, a["lat"], a["lon"], alt))
        if len(self.trail) > self.TRAIL_MAX:
            self.trail = self.trail[::2]

    def receding(self) -> bool:
        """Past its closest point: it has been getting farther away for a while."""
        return self.min_dst is not None and self.data.get("dst") is not None and \
            self.data["dst"] > self.min_dst + 0.5 and time.time() - self.min_dst_at > 60

    @property
    def age_s(self) -> float:
        return time.time() - self.first_seen


def is_military(a: dict) -> bool:
    """The aggregator feeds set bit 0 of dbFlags for military aircraft."""
    return bool((a.get("dbFlags") or 0) & 1)


def _priority(e: "Event") -> int:
    """-1 is a followed flight (board/flights.py): it keeps its tile whatever
    else is on. 0 leads the rest (military aircraft, and extra sources that
    ask for it); 1 is everything else. A military aircraft that has passed and
    is flying away no longer leads: a live pass overhead outranks it until it
    drops off."""
    if e.kind == "flight":
        return -1
    if e.kind == "aircraft":
        return 0 if is_military(e.data) and not e.receding() else 1
    if e.kind in ("train", "bird"):
        return 1
    return int(e.data.get("priority", 1))


class Tracker:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.active: dict[str, Event] = {}
        self.last: Event | None = None            # most recently ended event, for the idle board
        self._cooldown_until: dict[str, float] = {}
        self._flow_votes: list[tuple[float, int]] = []   # (time, landing heading) from aircraft on final
        self._bird_history: list[Event] = []             # bird reports kept a day for the side column
        # Hexes of followed flights with a tile up (board/flights.py): their
        # aircraft events get no tile, mention or next-up row of their own.
        self.suppress_hex: set[str] = set()
        # Where every aircraft the feed shows has been lately, by hex, so a tile
        # that starts at the zone edge can draw the trail from the first sighting
        # out at the watch radius, not from the zone edge.
        self._recent: dict[str, list] = {}       # hex -> [(time, lat, lon, alt_ft), ...]
        self._recent_pruned = 0.0

    def _suppressed(self, e: Event) -> bool:
        return e.kind == "aircraft" and (e.data.get("hex") or "").lower() in self.suppress_hex

    # Aircraft -----------------------------------------------------------

    def in_zone(self, a: dict) -> bool:
        return self.tier_of(a) == "near"

    def tier_of(self, a: dict) -> str | None:
        """near: inside the radius and under the ceiling (a tile). high: above the
        ceiling within the wider high radius (a mention). None: ignore."""
        alt = a.get("alt_baro")
        if alt == "ground" or alt is None:
            return None
        c = self.cfg.aircraft
        if a["dst"] <= c.radius_nm and (c.max_alt_ft is None or alt <= c.max_alt_ft):
            return "near"
        if c.military_radius_nm and is_military(a) and a["dst"] <= c.military_radius_nm:
            # Military: a tile at any altitude, well out, but only while it is
            # coming this way or near its closest point. A helicopter droning
            # away at 20 nm is over, however long it stays inside the radius.
            ev = self.active.get(a.get("hex"))
            if ev is not None and ev.tier == "near" and ev.receding():
                return None
            from board.frame import closest_approach_s
            cpa = closest_approach_s(a)
            if ev is None and (cpa is None or cpa < -60):
                return None                 # first seen already flying away, or hovering far off
            return "near"
        if c.max_alt_ft is not None and alt > c.max_alt_ft and c.high_radius_nm and a["dst"] <= c.high_radius_nm:
            return "high"
        return None

    def update_aircraft(self, aircraft: list[dict]) -> list[Event]:
        """Returns events that started on this update."""
        now = time.time()
        started = []
        self._remember(aircraft, now)
        for a in aircraft:
            tier = self.tier_of(a)
            if tier is None:
                eta = self._heads_up_eta(a)
                if eta is None:
                    continue
                tier = "soon"
                a["eta_min"] = eta
                a["from_airport"] = self.airport_behind(a)
            key = a["hex"]
            ev = self.active.get(key)
            if ev:
                if ev.tier == "soon" and tier == "soon":
                    ev.last_seen, ev.data = now, a       # still lined up: keep the countdown fresh
                    ev.note_position()                    # the approach belongs on the map too
                    continue
                if tier == "soon":
                    continue                              # an existing near/high event stays what it is
                ev.last_seen, ev.data = now, a
                ev.note_altitude()
                ev.note_position()
                if tier == "near" and ev.tier in ("high", "soon"):
                    if ev.tier == "soon":
                        ev.first_seen = now               # the in-zone timer starts now
                    ev.tier = "near"                      # promoted to a real pass
                continue
            if self._cooldown_until.get(key, 0) > now and "expires" not in a:
                continue        # simulated sightings ("expires") bypass the cooldown
            ev = Event(kind="aircraft", key=key, first_seen=now, last_seen=now, data=a, tier=tier)
            ev.note_altitude()
            ev.trail = [p for p in self._recent.get(key, []) if now - p[0] <= self.RECENT_KEEP_S]
            ev.note_position()
            self.active[key] = ev
            # A heads-up that never arrives gets only a short cooldown, so a
            # go-around or a re-route can come back; a real pass gets the full one.
            self._cooldown_until[key] = now + (60 if tier == "soon" else self.cfg.events.cooldown_s)
            started.append(ev)
        return started

    RECENT_KEEP_S = 20 * 60                       # how far back a new tile's trail reaches
    RECENT_MAX = 240                              # fixes kept per aircraft; thinned like a trail

    def _remember(self, aircraft: list[dict], now: float) -> None:
        """Keep each sighted aircraft's recent fixes, event or not."""
        for a in aircraft:
            key, lat, lon = a.get("hex"), a.get("lat"), a.get("lon")
            if not key or lat is None or lon is None:
                continue
            alt = a.get("alt_geom") if isinstance(a.get("alt_geom"), (int, float)) else a.get("alt_baro")
            pts = self._recent.setdefault(key, [])
            if pts and now - pts[-1][0] < 4 and abs(pts[-1][1] - lat) < 0.0005 and abs(pts[-1][2] - lon) < 0.0005:
                continue
            pts.append((now, lat, lon, alt if isinstance(alt, (int, float)) else None))
            if len(pts) > self.RECENT_MAX:
                self._recent[key] = pts[::2]
        if now - self._recent_pruned > 60:
            self._recent_pruned = now
            for key in [k for k, pts in self._recent.items() if not pts or now - pts[-1][0] > self.RECENT_KEEP_S]:
                del self._recent[key]

    # Flow: which way the main airport is landing -------------------------

    def note_flow(self, sightings: list[dict]) -> None:
        """Vote on the landing direction from aircraft low and slow near the main
        airport: their track is the runway heading. Votes expire after 15 min."""
        from board.geo import haversine_nm
        ap = self._main_airport()
        if ap is None:
            return
        now = time.time()
        for a in sightings:
            alt, gs, track = a.get("alt_baro"), a.get("gs") or 0, a.get("track")
            if alt in (None, "ground") or alt > 3500 or gs < 90 or track is None:
                continue
            if haversine_nm(a["lat"], a["lon"], ap.lat, ap.lon) > 7 or (a.get("baro_rate") or 0) > -200:
                continue
            self._flow_votes.append((now, int(round(track / 10.0)) * 10 % 360))
        self._flow_votes = [v for v in self._flow_votes if now - v[0] < 900][-200:]

    def _main_airport(self):
        """The airport whose flow matters (config.main_airport: the flagged one, else the biggest with runway crossings)."""
        from board.config import main_airport
        return main_airport(self.cfg)

    def flow(self) -> dict | None:
        """{"landing": "23L/23R", "overhead": "departures", "text": ...} or None if unknown."""
        ap = self._main_airport()
        if ap is None or not self._flow_votes or not ap.arrival_runways or not ap.departure_runways:
            return None
        from collections import Counter
        heading = Counter(h for _, h in self._flow_votes).most_common(1)[0][0]
        # Runway number * 10 is its heading; which configured pair matches the landing heading?
        def family_heading(pair: str) -> int:
            num = "".join(ch for ch in pair.split("/")[0] if ch.isdigit())
            return int(num) * 10 % 360 if num else -1
        arr_h, dep_h = family_heading(ap.arrival_runways), family_heading(ap.departure_runways)
        diff = lambda x, y: abs((x - y + 180) % 360 - 180)
        if diff(heading, arr_h) <= 30:
            return {"airport": ap.label, "landing": ap.arrival_runways, "overhead": "arrivals",
                    "text": t("{airport} landing on the {runway}s: arrivals come overhead", airport=ap.label, runway=ap.arrival_runways.split('/')[0].rstrip('LRC'))}
        if diff(heading, dep_h) <= 30:
            # Landing on the pair the location sees departures from: it is departures that come over.
            return {"airport": ap.label, "landing": ap.departure_runways, "overhead": "departures",
                    "text": t("{airport} landing on the {runway}s: departures come overhead", airport=ap.label, runway=ap.departure_runways.split('/')[0].rstrip('LRC'))}
        return None

    def _heads_up_eta(self, a: dict) -> int | None:
        """Minutes until an aircraft lined up on the house reaches the zone, or None.

        Lined up means: within 15 nm, below 12,000 ft, moving, track within 25
        degrees of the bearing to the house, and due within heads_up_min."""
        c = self.cfg.aircraft
        if not c.heads_up_min:
            return None
        alt, gs, track = a.get("alt_baro"), a.get("gs") or 0, a.get("track")
        if alt in (None, "ground") or alt > 12000 or gs < 60 or track is None or not (c.radius_nm < a["dst"] <= 15):
            return None
        from board.geo import bearing_deg
        to_house = bearing_deg(a["lat"], a["lon"], self.cfg.location.lat, self.cfg.location.lon)
        if abs((track - to_house + 180) % 360 - 180) > 25:
            return None
        if self._lands_first(a, track):
            return None
        eta = (a["dst"] - c.radius_nm) / gs * 60
        return max(1, int(round(eta))) if eta <= c.heads_up_min else None

    def _lands_first(self, a: dict, track: float) -> bool:
        """An airport lies between the aircraft and the house along its track, and
        it is low: it lands there before it gets here (an arrival onto the far
        runway seen from the location's side of the airport). Checked whatever
        its vertical rate, because arrivals level off on the way in."""
        alt = a.get("alt_baro")
        if alt in (None, "ground") or alt > 8000:
            return False
        from board.geo import bearing_deg, haversine_nm
        for ap in self.cfg.airports:
            if ap.kind not in ("large_airport", "medium_airport"):
                continue
            d_ap = haversine_nm(a["lat"], a["lon"], ap.lat, ap.lon)
            to_ap = bearing_deg(a["lat"], a["lon"], ap.lat, ap.lon)
            if d_ap < a["dst"] - 1 and abs((track - to_ap + 180) % 360 - 180) <= 25:
                return True
        return False

    def airport_behind(self, a: dict) -> bool:
        """The main airport sits behind the aircraft along its track: it just left there."""
        ap = self._main_airport()
        track = a.get("track")
        if ap is None or track is None:
            return False
        from board.geo import bearing_deg, haversine_nm
        to_ap = bearing_deg(a["lat"], a["lon"], ap.lat, ap.lon)
        return abs(((track + 180) - to_ap + 180) % 360 - 180) <= 35 and haversine_nm(a["lat"], a["lon"], ap.lat, ap.lon) <= 12

    # Trains -------------------------------------------------------------

    def add_bird(self, detection: dict) -> tuple[Event, bool]:
        """A bird sighting: a filler event held for birds.hold_s."""
        now = time.time()
        key = f"bird-{detection.get('key')}"
        ev = self.active.get(key)
        if ev:
            ev.last_seen = now
            return ev, False
        ev = Event(kind="bird", key=key, first_seen=now, last_seen=now, data=detection, tier="filler")
        self.active[key] = ev
        return ev, True

    def add_generic(self, detection: dict) -> tuple[Event, bool]:
        """A detection from an extra source (docs/more-sources.md): the tile's
        words come ready-made in the detection. Keyed by kind and key; a repeat
        refreshes it."""
        now = time.time()
        kind = detection.get("kind") or "thing"
        key = f"{kind}-{detection.get('key', 'x')}"
        ev = self.active.get(key)
        if ev:
            ev.last_seen = now
            ev.data = {**ev.data, **{k: v for k, v in detection.items() if v is not None}}
            ev.enriched = False
            ev.note_position()
            return ev, False
        ev = Event(kind=kind, key=key, first_seen=now, last_seen=now, data=detection, tier=detection.get("tier", "near"))
        ev.note_position()
        self.active[key] = ev
        return ev, True

    def add_train(self, detection: dict) -> tuple[Event, bool]:
        """Same key while the event is active updates it (one train, many pings).

        Returns (event, started).
        """
        now = time.time()
        key = f"train-{detection.get('key', 'local')}"
        tier = detection.get("tier", "near")
        ev = self.active.get(key)
        if ev:
            ev.last_seen = now
            ev.data = {**ev.data, **{k: v for k, v in detection.items() if v is not None}}
            ev.enriched = False
            ev.note_position()
            if ev.tier == "soon" and tier == "near":
                ev.tier, ev.first_seen = "near", now     # it reached the line: the live tile starts now
                ev.data.pop("eta_min", None)
            return ev, False
        ev = Event(kind="train", key=key, first_seen=now, last_seen=now, data=detection, tier=tier)
        ev.note_position()
        self.active[key] = ev
        return ev, True

    # Housekeeping -------------------------------------------------------

    def expire(self) -> list[Event]:
        now = time.time()
        gone = []
        for key, ev in list(self.active.items()):
            hold = self.cfg.events.train_hold_s if ev.kind == "train" else self.cfg.events.linger_s
            if ev.kind not in ("aircraft", "train", "bird"):
                hold = float(ev.data.get("hold_s", 300))     # extra sources say how long they stay
            if ev.tier == "high":
                hold = min(hold, 10)            # mentions drop quickly once out of range
            if ev.tier == "soon":
                # The Amtrak feed updates a position every few minutes, so a train
                # heads-up must survive several polls without a fresh fix.
                hold = 420 if ev.kind == "train" else 15
            if ev.kind == "bird":
                hold = -1                       # birds expire from first_seen, below
                if now - ev.first_seen > self.cfg.birds.hold_s:
                    gone.append(self.active.pop(key))
                    self._bird_history.append(ev)
                continue
            if now - ev.last_seen > hold:
                ev.ended = ev.last_seen
                if ev.tier == "near":
                    self.last = ev              # mentions and fillers are not "the last event"
                gone.append(self.active.pop(key))
        return gone

    def next_up(self, sightings: list[dict], limit: int = 3) -> list[dict]:
        """Aircraft heading for the zone: within 15 nm, below 12,000 ft, track
        pointing within 30 degrees of the house, not already an event. ETA is
        the time to reach the zone edge at current ground speed."""
        from board.geo import bearing_deg, compass
        loc = self.cfg.location
        out = []
        for a in sightings:
            if a["hex"] in self.active or a.get("alt_baro") in (None, "ground") or a["hex"].lower() in self.suppress_hex:
                continue
            alt, gs, track = a["alt_baro"], a.get("gs") or 0, a.get("track")
            if not (self.cfg.aircraft.radius_nm < a["dst"] <= 15) or alt > 12000 or gs < 60 or track is None:
                continue
            to_house = bearing_deg(a["lat"], a["lon"], loc.lat, loc.lon)
            if abs((track - to_house + 180) % 360 - 180) > 30:
                continue
            if self._lands_first(a, track):
                continue
            eta_min = (a["dst"] - self.cfg.aircraft.radius_nm) / gs * 60
            out.append({"hex": a["hex"], "r": a.get("r"), "desc": a.get("desc"), "title": a.get("flight") or a.get("r") or a["hex"].upper(),
                        "subtitle": (a.get("ownOp") or "").title() or (a.get("desc") or ""),
                        "type": a.get("t") or "", "alt": int(alt), "eta_min": max(1, int(round(eta_min))),
                        "eta_epoch": round((time.time() + eta_min * 60) / 10) * 10,   # the screen counts down from this; 10 s steps so it does not change every poll
                        "dir": compass(a["dir"]), "dst": round(a["dst"], 1),
                        "descending": (a.get("baro_rate") or 0) < -200})
        out += self._arrivals_bound(sightings, {o["hex"] for o in out})
        out.sort(key=lambda x: x["eta_min"])
        return out[:limit]

    def _arrivals_bound(self, sightings: list[dict], skip: set[str]) -> list[dict]:
        """Aircraft descending toward the main airport that will come over the
        location because of today's landing direction: the live arrivals board.
        ETA is the flying distance left to the location's point on the approach,
        with a couple of minutes added for an aircraft not yet lined up."""
        from board.geo import bearing_deg, compass, haversine_nm
        c, flow, ap = self.cfg.aircraft, self.flow(), self._main_airport()
        if not c.arrivals_watch_nm or ap is None or not flow or flow.get("overhead") != "arrivals":
            return []
        loc = self.cfg.location
        house_to_ap = haversine_nm(loc.lat, loc.lon, ap.lat, ap.lon)
        out = []
        for a in sightings:
            if a["hex"] in self.active or a["hex"] in skip or a.get("alt_baro") in (None, "ground") or a["hex"].lower() in self.suppress_hex:
                continue
            alt, gs, track = a["alt_baro"], a.get("gs") or 0, a.get("track")
            if alt > 15000 or gs < 100 or track is None:
                continue
            d_ap = haversine_nm(a["lat"], a["lon"], ap.lat, ap.lon)
            if d_ap > c.arrivals_watch_nm or d_ap < house_to_ap:
                continue                        # too far, or already past the location's side
            to_ap = bearing_deg(a["lat"], a["lon"], ap.lat, ap.lon)
            off = abs((track - to_ap + 180) % 360 - 180)
            descending = (a.get("baro_rate") or 0) < -200
            if off > 60 or not (descending or alt < 10000):
                continue                        # not going there, or cruising past
            eta_min = max(1.0, (d_ap - house_to_ap) / gs * 60 + (2 if off > 30 else 0))
            out.append({"hex": a["hex"], "r": a.get("r"), "desc": a.get("desc"), "title": a.get("flight") or a.get("r") or a["hex"].upper(),
                        "subtitle": (a.get("ownOp") or "").title() or (a.get("desc") or ""),
                        "type": a.get("t") or "", "alt": int(alt), "eta_min": max(1, int(round(eta_min))),
                        "eta_epoch": round((time.time() + eta_min * 60) / 10) * 10,
                        "dir": compass(a["dir"]), "dst": round(a["dst"], 1),
                        "descending": descending, "arriving": ap.label})
        return out

    def birds(self) -> list[Event]:
        """Bird reports from the last day, newest first, for the side column:
        the ones still eligible for a tile plus the ones that have aged out."""
        now = time.time()
        self._bird_history = [e for e in self._bird_history if now - e.first_seen < 86400][-30:]
        live = [e for e in self.active.values() if e.kind == "bird"]
        seen, out = set(), []
        for e in sorted(live + self._bird_history, key=lambda e: -(e.data.get("obs_ts") or e.first_seen)):
            if e.key not in seen:
                seen.add(e.key); out.append(e)
        return out

    def mentions(self) -> list[Event]:
        """High fliers to mention in one line each, nearest first."""
        return sorted((e for e in self.active.values() if e.tier == "high" and not self._suppressed(e)), key=lambda e: e.data.get("dst", 0))[:4]

    def visible(self) -> list[Event]:
        """Events to draw, nearest aircraft first, trains last. Rotates if over max_tiles."""
        n = self.cfg.events.max_tiles
        near = sorted((e for e in self.active.values() if e.tier == "near" and not self._suppressed(e)),
                      key=lambda e: (_priority(e), e.data.get("dst", 0)))   # military first; trains, aircraft (and ships) equal, nearest first
        soon = sorted((e for e in self.active.values() if e.tier == "soon" and not self._suppressed(e)),
                      key=lambda e: e.data.get("eta_min", 0))
        if not near and not soon:
            return []                       # birds are reports, not passes: they have their own panel by day
        # Followed flights are pinned: they never take turns. Then real passes
        # keep their tiles; heads-ups rotate through what is left.
        pinned = [e for e in near if _priority(e) < 0][:n]
        shown = pinned + self._rotate([e for e in near if e not in pinned], n - len(pinned))
        room = n - len(shown)
        return shown + (self._rotate(soon, room) if room > 0 else [])

    def _rotate(self, evs: list[Event], n: int, period_s: float = 5) -> list[Event]:
        if len(evs) <= n:
            return evs
        offset = int(time.time() // max(1, period_s)) % len(evs)
        return [evs[(offset + i) % len(evs)] for i in range(n)]
