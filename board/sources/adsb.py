"""Aircraft positions: from the local ADS-B receiver first, from the public
aggregator feeds (adsb.fi, adsb.lol) when there is no receiver or it is down,
and from both when the feed is allowed to add aircraft the antenna cannot hear.

Every path produces the same readsb-style dicts (hex, flight, r, t, desc,
ownOp, lat, lon, alt_baro, gs, track, baro_rate, ...), with `dst` (nm from
the configured location), `dir` (bearing from the location) and `src`
("local" or "api", where the position came from) filled in.

The receiver is the primary source whenever `ReceiverManager.healthy("adsb")`
says it is listening (board/receivers). Then the public feed is only asked
every `aircraft.api_supplement_s` seconds, and only while `arrivals_watch_nm`
is on, because the arrivals watch is the one consumer that wants aircraft
beyond a windowsill antenna's range; its answer is kept between calls so the
far-off aircraft do not flicker. For an aircraft both saw, the radio record
wins and the feed only fills in database fields the radio lacks. The moment
the receiver stops listening the feed is asked every poll, as before radios.

The older `aircraft.source: local` setting (an external readsb writing
`local_json_path`) still works as a receiver the board does not manage, and
now falls back to the feed too when that file goes stale.
"""

from __future__ import annotations

import json
import logging
import statistics
import time
from collections import deque
from pathlib import Path

import requests

from board.config import Config
from board.geo import bearing_deg, haversine_nm

log = logging.getLogger(__name__)

PUBLIC_APIS = [
    "https://opendata.adsb.fi/api/v2/lat/{lat}/lon/{lon}/dist/{nm}",
    "https://api.adsb.lol/v2/point/{lat}/{lon}/{nm}",
]
# Fields the feed may add to a radio record: they come from the aggregator's
# aircraft database, not from the air, and the radio lacks them until the
# board has downloaded its own copy of that database.
DB_KEYS = ("dbFlags", "r", "t", "desc", "ownOp")
# An external readsb file older than this is a dead receiver.
QUIET_POLL_S = 300              # the public feed while nobody watches and no radio covers the zone
EXTERNAL_STALE_S = 15
# How long aircraft that only the feed reported stay in the sightings between
# supplement calls, so a slow cadence does not make them come and go.
SUPPLEMENT_KEEP_S = 90
COMPARE_WINDOW_S = 3600


class AircraftSource:
    def __init__(self, cfg: Config, receivers=None):
        self.cfg = cfg
        self.receivers = receivers
        self.session = requests.Session()
        self.session.headers["User-Agent"] = cfg.enrich.user_agent
        self._api_index = 0
        self._api_next = 0.0            # when the feed may be asked again while supplementing
        self._api_last: list[dict] = [] # the feed's last answer, reused between supplement calls
        self._api_last_ts = 0.0
        self.mode = "feed"              # what the last fetch used: radio | radio+feed | feed | none
        self.quiet = False              # nobody watching: the feed is asked every QUIET_POLL_S at most, never as a supplement
        # Radio versus feed over the last hour: when each hex was last seen by
        # each path, and how far behind the radio the feed's positions were.
        self._seen: dict[str, dict] = {}
        self._lags: deque = deque()

    # The one public call -------------------------------------------------

    def fetch(self) -> list[dict]:
        now = time.time()
        local = self._local()
        if local is None:
            if self.quiet and now < self._api_next:
                raw = self._api_last                 # quiet: the last answer stands until the slow poll is due
            else:
                raw = self._fetch_api()
                self._api_last, self._api_last_ts = raw, now
                if self.quiet:
                    self._api_next = now + QUIET_POLL_S
            self.mode = "feed"
            out = [self._annotate(a, "api") for a in raw if a.get("lat") is not None]
        else:
            local_out = [self._annotate(a, "local") for a in local if a.get("lat") is not None]
            api_out = self._supplement(now)
            out = self._merge(local_out, api_out)
            self.mode = "radio+feed" if api_out else "radio"
        self._note(out, now)
        return out

    # Sources -------------------------------------------------------------

    def _local(self) -> list[dict] | None:
        """The receiver's aircraft when it is listening, else None (fall back)."""
        if self.receivers is not None and self.receivers.state_of("adsb") is not None:
            return self.receivers.adsb_aircraft() if self.receivers.healthy("adsb") else None
        if self.cfg.aircraft.source == "local":
            return self._fetch_external()
        return None

    def _fetch_external(self) -> list[dict] | None:
        """An aircraft.json written by a readsb the board does not manage."""
        path = Path(self.cfg.aircraft.local_json_path)
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError) as e:
            log.warning("local aircraft.json unreadable: %s", e)
            return None
        if time.time() - float(data.get("now") or 0) > EXTERNAL_STALE_S:
            return None                 # the file is there but nobody is writing it
        return data.get("aircraft", [])

    def _supplement(self, now: float) -> list[dict]:
        """The feed's aircraft while the radio is up: asked slowly, kept between asks."""
        c = self.cfg.aircraft
        if c.api_supplement == "off" or not c.arrivals_watch_nm or self.quiet:
            self._api_last = []
            return []
        if now >= self._api_next:
            self._api_next = now + max(5.0, float(c.api_supplement_s))
            raw = self._fetch_api()
            if raw:
                self._api_last, self._api_last_ts = raw, now
        if now - self._api_last_ts > SUPPLEMENT_KEEP_S:
            return []
        age = now - self._api_last_ts
        out = []
        for a in self._api_last:
            if a.get("lat") is None:
                continue
            a = dict(a)
            if isinstance(a.get("seen"), (int, float)):
                a["seen"] = a["seen"] + age         # honest position age between asks
            out.append(self._annotate(a, "api"))
        return out

    def _fetch_api(self) -> list[dict]:
        loc = self.cfg.location
        # Ask for a bit more than the zone so we see things approaching.
        # Wide enough for everything the tracker looks at: the zone, high fliers,
        # the 15 nm heads-up search and the military radius.
        c = self.cfg.aircraft
        nm = int(max(5, c.radius_nm * 3, c.high_radius_nm, c.military_radius_nm, c.arrivals_watch_nm + 10, 15))
        for attempt in range(len(PUBLIC_APIS)):
            url = PUBLIC_APIS[self._api_index].format(lat=loc.lat, lon=loc.lon, nm=nm)
            try:
                r = self.session.get(url, timeout=10)
                r.raise_for_status()
                data = r.json()
                return data.get("aircraft") or data.get("ac") or []
            except (requests.RequestException, ValueError) as e:
                log.warning("aircraft API %s failed: %s", url, e)
                self._api_index = (self._api_index + 1) % len(PUBLIC_APIS)
        return []

    # Merging and bookkeeping ---------------------------------------------

    @staticmethod
    def _merge(local: list[dict], api: list[dict]) -> list[dict]:
        """Radio records as they are; the feed fills database fields the radio
        lacks for the same hex and adds the aircraft only it reported."""
        by_hex = {a["hex"]: a for a in local if a.get("hex")}
        out = list(local)
        for a in api:
            hit = by_hex.get(a.get("hex"))
            if hit is None:
                out.append(a)
                continue
            for k in DB_KEYS:
                if hit.get(k) in (None, "", 0) and a.get(k) not in (None, ""):
                    hit[k] = a[k]
            if isinstance(a.get("seen"), (int, float)) and isinstance(hit.get("seen"), (int, float)):
                hit["_feed_lag_s"] = a["seen"] - hit["seen"]
        return out

    def _annotate(self, a: dict, src: str) -> dict:
        loc = self.cfg.location
        a["dst"] = haversine_nm(loc.lat, loc.lon, a["lat"], a["lon"])
        a["dir"] = bearing_deg(loc.lat, loc.lon, a["lat"], a["lon"])
        a["flight"] = (a.get("flight") or "").strip()
        a["src"] = src
        return a

    def _note(self, out: list[dict], now: float) -> None:
        for a in out:
            h = a.get("hex")
            if not h:
                continue
            rec = self._seen.setdefault(h, {})
            rec[a["src"]] = now
            lag = a.pop("_feed_lag_s", None)
            if lag is not None:
                rec["api"] = now
                self._lags.append((now, lag))
        cutoff = now - COMPARE_WINDOW_S
        for h in [h for h, rec in self._seen.items() if max(rec.values()) < cutoff]:
            self._seen.pop(h)
        while self._lags and self._lags[0][0] < cutoff:
            self._lags.popleft()

    def comparison(self) -> dict:
        """Radio versus feed over the last hour, for the Receivers page: how many
        aircraft only the radio heard, only the feed reported, or both, and the
        feed's typical lag behind the radio for the ones both saw."""
        cutoff = time.time() - COMPARE_WINDOW_S
        radio_only = feed_only = both = 0
        for rec in self._seen.values():
            r, f = rec.get("local", 0) >= cutoff, rec.get("api", 0) >= cutoff
            if r and f:
                both += 1
            elif r:
                radio_only += 1
            elif f:
                feed_only += 1
        lags = [l for _, l in self._lags]
        return {"mode": self.mode, "radio_only": radio_only, "feed_only": feed_only, "both": both,
                "feed_lag_s": round(statistics.median(lags)) if lags else None, "window_s": COMPARE_WINDOW_S}
