"""Train detectors.

Freight railroads publish no real-time positions, so a freight train is a
local detection (radio, audio, camera) plus a lookup table of known trains on
the line. Amtrak does publish positions, so passenger trains on a nearby line
come from its tracker. Every detector returns a list of detections, dicts
with at least `key` (same key = same train, updates the existing event) and
`source`; Amtrak detections also carry the train's details.

Implemented: AmtrakDetector (api-v3.amtraker.com, polled every 30 s) and
EotDetector (end-of-train radio telemetry on 457.9375 MHz, decoded by
traintap on a dongle with `listen: eot`, board/receivers). Audio detection
was considered and rejected: no warning, and the horn only carries to the
house on cold days. Logging passes by hand was removed when the radio came.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime

import requests

from board.config import Config
from board.geo import bearing_deg, compass, haversine_nm
from board.i18n import t
from board.receivers.tail import CsvTail

log = logging.getLogger(__name__)

AMTRAK_URL = "https://api-v3.amtraker.com/v3/trains"
# The tracker gives a heading as a compass point.
COMPASS_DEG = {"N": 0, "NNE": 22.5, "NE": 45, "ENE": 67.5, "E": 90, "ESE": 112.5, "SE": 135, "SSE": 157.5, "S": 180,
               "SSW": 202.5, "SW": 225, "WSW": 247.5, "W": 270, "WNW": 292.5, "NW": 315, "NNW": 337.5}



class AmtrakDetector:
    """Any Amtrak train within `amtrak_radius_nm` of the location."""

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.radius_nm = cfg.rail.amtrak_radius_nm
        self.poll_s = cfg.rail.amtrak_poll_s
        self.session = requests.Session()
        self.session.headers["User-Agent"] = cfg.enrich.user_agent
        self._next = 0.0
        self.data: dict = {}
        self._last_dist: dict[str, float] = {}     # trainID -> distance at the previous poll

    def poll(self) -> list[dict]:
        if time.time() < self._next:
            return []
        self._next = time.time() + self.poll_s
        try:
            r = self.session.get(AMTRAK_URL, timeout=20)
            r.raise_for_status()
            data = r.json()
            self.data = data
        except (requests.RequestException, ValueError) as e:
            log.warning("amtrak feed failed: %s", e)
            return []
        return self._detections_from(data)

    def _detections_from(self, data: dict) -> list[dict]:
        """Trains on the line now (within the radius) and trains approaching
        (within the heads-up distance and getting closer), with an ETA."""
        loc = self.cfg.location
        out = []
        for runs in data.values():
            for tr in runs:
                if tr.get("trainState") != "Active" or tr.get("lat") is None:
                    continue
                d = haversine_nm(loc.lat, loc.lon, tr["lat"], tr["lon"])
                tid = str(tr.get("trainID"))
                prev = self._last_dist.get(tid)
                self._last_dist[tid] = d
                if d <= self.radius_nm:
                    out.append(self._detection(tr, d))
                    continue
                speed = float(tr.get("velocity") or 0)
                approaching = prev is not None and d < prev - 0.05
                if d <= self.cfg.rail.amtrak_heads_up_nm and speed > 5 and approaching:
                    det = self._detection(tr, d)
                    det["tier"] = "soon"
                    det["eta_min"] = max(1, int(round((d - self.radius_nm) / speed * 60)))
                    out.append(det)
        return out

    def _detection(self, tr: dict, dist_nm: float) -> dict:
        loc = self.cfg.location
        next_stop = next((s for s in tr.get("stations", []) if s.get("code") == tr.get("eventCode")), None)
        delay_min = None
        if next_stop and next_stop.get("schArr") and next_stop.get("arr"):
            try:
                delay_min = int((datetime.fromisoformat(next_stop["arr"]) -
                                 datetime.fromisoformat(next_stop["schArr"])).total_seconds() // 60)
            except ValueError:
                pass
        heading_deg = COMPASS_DEG.get(str(tr.get("heading") or "").upper())
        return {
            "key": f"amtrak-{tr.get('trainID')}",
            "source": "amtrak",
            "map": {"lat": tr["lat"], "lon": tr["lon"], "track": heading_deg, "gs": round(float(tr.get("velocity") or 0) / 1.15078, 1)},
            "railroad": "Amtrak",
            "symbol": f"{tr.get('routeName')} {tr.get('trainNum')}",
            "route": tr.get("routeName"),
            "train_num": tr.get("trainNum"),
            "origin": tr.get("origName"),
            "destination": tr.get("destName"),
            "next_stop": tr.get("eventName"),
            "delay_min": delay_min,
            "direction": t("heading {dir}", dir=tr["heading"]) if tr.get("heading") else None,
            "speed_mph": int(tr.get("velocity") or 0),
            "dist_nm": round(dist_nm, 1),
            "bearing": compass(bearing_deg(loc.lat, loc.lon, tr["lat"], tr["lon"])),
        }


    def upcoming(self, station: str, limit: int = 2) -> list[dict]:
        """Active trains due at `station` (Amtrak code) in the next 3 hours."""
        if not station or not self.data:
            return []
        now = datetime.now().astimezone()
        out = []
        for runs in self.data.values():
            for tr in runs:
                if tr.get("trainState") != "Active":
                    continue
                for s in tr.get("stations", []):
                    if s.get("code") != station or s.get("status") != "Enroute":
                        continue
                    when = s.get("arr") or s.get("dep") or s.get("schArr") or s.get("schDep")
                    if not when:
                        continue
                    try:
                        due = datetime.fromisoformat(when)
                    except ValueError:
                        continue
                    secs = (due - now).total_seconds()
                    if 0 < secs < 3 * 3600:
                        out.append({"symbol": f"{tr.get('routeName')} {tr.get('trainNum')}",
                                    "origin": tr.get("origName"), "destination": tr.get("destName"),
                                    "due": due.strftime("%-I:%M%p").lower(), "in_min": int(secs // 60),
                                    "due_epoch": int(due.timestamp()),
                                    "direction": t("heading {dir}", dir=tr["heading"]) if tr.get("heading") else ""})
        out.sort(key=lambda x: x["in_min"])
        return out[:limit]



class EotDetector:
    """Freight trains from their end-of-train radio (the `eot` receiver).

    traintap, run by the receiver manager, appends one row per BCH-valid
    packet to a CSV (unit address, brake pipe pressure, motion, marker
    light, battery) and one row per carrier burst to a signal CSV (level in
    dB over the noise floor). A rear-end device transmits about once a
    minute, so a train is a unit address heard again and again while it
    passes: each packet refreshes the event keyed `eot-<unit>`.

    Tiers: a packet at or above `rail.eot_near_db`, or one with no level to
    judge by, means the train is here (near). Weaker packets from a unit
    getting louder are a heads-up (soon). A unit standing still that keeps
    sending the same weak packet is a parked device somewhere in range, not
    a passing train, and is suppressed after three such packets.

    Without an eot receiver the detector returns nothing. The identity of the
    train (symbol, usual power, photo) comes from the known-trains table as
    for any local detection; mapping unit addresses to specific jobs is a
    later refinement once passes have been logged.
    """

    PACKET_SIGNAL_MATCH_S = 20.0
    DPU_WITH_S = 600
    MAX_PACKET_AGE_S = 300          # older rows are history (a board restart re-reads the file), not a train now

    def __init__(self, cfg: Config, receivers=None):
        self.cfg = cfg
        self.receivers = receivers
        self._packets: CsvTail | None = None
        self._signal: CsvTail | None = None
        self._paths: dict | None = None
        self._bursts: list[tuple[float, float]] = []       # (epoch, activity_db), recent
        self._units: dict[int, dict] = {}                   # unit_addr -> state
        self._last_dpu = 0.0

    def poll(self) -> list[dict]:
        paths = self.receivers.paths_of("eot") if self.receivers is not None else None
        if not paths:
            return []
        if paths != self._paths:
            self._paths = paths
            self._packets, self._signal = CsvTail(paths["csv"]), CsvTail(paths["signal_csv"])
        try:
            return self._poll(time.time())
        except Exception as e:              # never take the loop down over a malformed row
            log.warning("eot detector: %s", e)
            return []

    def _poll(self, now: float) -> list[dict]:
        for row in self._signal.rows():
            try:
                self._bursts.append((float(row["epoch"]), float(row["activity_db"])))
            except (KeyError, ValueError):
                pass
        self._bursts = [b for b in self._bursts if now - b[0] < 120]
        out = []
        for row in self._packets.rows():
            det = self._detection(row, now)
            if det:
                out.append(det)
        return out

    def _level_for(self, epoch: float) -> float | None:
        """The carrier burst this packet rode in on: the latest one logged in the
        window before the packet's decode time (a burst is logged when it starts)."""
        before = [(ts, db) for ts, db in self._bursts if -2 <= epoch - ts <= self.PACKET_SIGNAL_MATCH_S]
        return max(before)[1] if before else None

    def _detection(self, row: dict, now: float) -> dict | None:
        if row.get("valid") not in ("1", "True", "true"):
            return None
        source = row.get("source") or "EOT"
        try:
            epoch = float(row.get("epoch") or now)
            unit = int(row["unit_addr"])
        except (KeyError, ValueError):
            return None
        if now - epoch > self.MAX_PACKET_AGE_S:
            return None                     # replayed from the file after a restart; the pass is over
        if source == "DPU":
            self._last_dpu = epoch          # a mid-train locomotive: noted on the train's sheet
            return None
        if source != "EOT":
            return None
        level = self._level_for(epoch)
        moving = row.get("motion") == "1"
        pressure = int(row["pressure_psig"]) if row.get("pressure_psig", "").isdigit() else None
        u = self._units.setdefault(unit, {"packets": 0, "levels": [], "same": 0, "last": None})
        u["packets"] += 1
        fingerprint = (moving, pressure, row.get("marker_light"))
        u["same"] = u["same"] + 1 if fingerprint == u["last"] else 0
        u["last"] = fingerprint
        if level is not None:
            u["levels"].append((epoch, level))
            u["levels"] = u["levels"][-6:]
        strong = level is None or level >= self.cfg.rail.eot_near_db
        louder = len(u["levels"]) >= 2 and u["levels"][-1][1] > u["levels"][-2][1]
        if not moving and not strong and u["same"] >= 3:
            if u["same"] == 3:
                log.info("eot: unit %d standing still and weak, %d packets; not a passing train", unit, u["packets"])
            return None
        tier = "near" if strong else ("soon" if louder else None)
        if tier is None:
            return None
        charge = row.get("batt_charge_pct") or ""
        battery = " ".join(x for x in (row.get("batt_cond"), f"{charge}%" if charge.isdigit() and int(charge) >= 20 else None) if x)
        return {"key": f"eot-{unit}", "source": "eot", "tier": tier, "unit_addr": unit,
                "pressure_psig": pressure, "moving": moving, "marker_light": row.get("marker_light") == "1",
                "battery": battery or None, "signal_db": level, "packets": u["packets"],
                "dpu": now - self._last_dpu < self.DPU_WITH_S, "direction": None}


DETECTORS = {"amtrak": AmtrakDetector, "eot": EotDetector}


def make_detectors(cfg: Config, receivers=None) -> list:
    out = []
    for name in cfg.rail.detectors:
        if name not in DETECTORS:
            raise SystemExit(f"rail detector '{name}' not implemented yet (see docs/BUILD-PLAN.md section 4)")
        out.append(DETECTORS[name](cfg, receivers) if name == "eot" else DETECTORS[name](cfg))
    return out
