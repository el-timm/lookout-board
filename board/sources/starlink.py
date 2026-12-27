"""A newly launched Starlink batch crossing the sky as a "train" of lights.

For a week or two after launch the satellites of one batch fly in a line a
few hundred kilometers up, a string of dots that takes a few minutes to
cross; as they climb to their working orbit they dim and spread out. This
source finds the newest batch, computes its visible passes the way
board/satellites.py does, and lists them as `upcoming` entries.

Orbits come from Celestrak's GP service, the "last 30 days' launches"
group, in JSON: `https://celestrak.org/NORAD/elements/gp.php?GROUP=last-30-days&FORMAT=json`.
JSON rather than TLE because objects catalogued since 2026 carry six-digit
catalogue numbers (100000 and up) and Celestrak returns "No GP data found"
for them in TLE format; the `starlink` group and the supplemental
`sup-gp.php?FILE=starlink` set (checked 2026-12-20) stop at the last
five-digit launch, 2026-159 of July, for the same reason. PyEphem wants
TLE lines, so the JSON elements are formatted into two lines here with the
catalogue number folded to five digits (it plays no part in propagation).

The batch is the Starlink objects with the highest launch number in their
international designator (OBJECT_ID, "2026-256A"). Its launch date comes
from Celestrak's SATCAT (`satcat/records.php?INTDES=2026-256&FORMAT=JSON`,
field LAUNCH_DATE), fetched once per designator and cached for good. Only a
batch launched within `max_age_days` is used; the group only covers 30
days, so values above 30 behave as 30.

Rate: the GP file (about 60 KB) at most every 6 h, kept on disk under
enrich.cache_dir and used however old when the fetch fails; passes
recomputed every 30 min. Celestrak asks that element sets not be fetched
more often than every 2 h.
"""

from __future__ import annotations

import json
import logging
import math
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import ephem
import requests

from board.config import Config
from board.i18n import t
from board.satellites import MIN_MAX_ALT, SatelliteSource, _date_label
from board.sun import clock, compass, local_tz, to_local

log = logging.getLogger(__name__)

GP_URL = "https://celestrak.org/NORAD/elements/gp.php"
GP_PARAMS = {"GROUP": "last-30-days", "FORMAT": "json"}
SATCAT_URL = "https://celestrak.org/satcat/records.php"
GP_MAX_AGE_S = 6 * 3600
PASS_REFRESH_S = 1800
LOOKAHEAD_H = 48
TRAIN_WINDOW_S = 20 * 60      # passes of one batch starting within this are one train
MAX_TRAINS = 4
EARTH_R_KM = 6371.0
MU = 398600.4418              # km^3/s^2


# OMM JSON -> TLE lines ------------------------------------------------------

def _checksum(line: str) -> str:
    s = sum(int(c) if c.isdigit() else 1 if c == "-" else 0 for c in line[:68])
    return str(s % 10)


def _exp_field(v: float) -> str:
    """The TLE "assumed decimal point" field: 0.0010654882 -> ' 10655-2'."""
    if not v:
        return " 00000-0"
    sign = "-" if v < 0 else " "
    v, e = abs(v), 0
    while v < 0.1:
        v, e = v * 10, e - 1
    while v >= 1:
        v, e = v / 10, e + 1
    m = round(v * 100000)
    if m >= 100000:
        m, e = m // 10, e + 1
    return f"{sign}{m:05d}{e:+d}"


def omm_to_tle(o: dict) -> tuple[str, str]:
    """Two TLE lines from a Celestrak GP JSON record (OMM fields)."""
    ep = datetime.fromisoformat(o["EPOCH"]).replace(tzinfo=timezone.utc)
    doy = (ep - datetime(ep.year, 1, 1, tzinfo=timezone.utc)).total_seconds() / 86400 + 1
    cat = f"{int(o['NORAD_CAT_ID']) % 100000:05d}"
    oid = o.get("OBJECT_ID") or "00000A"
    intl = (oid[2:4] + oid[5:]) if "-" in oid else oid
    mmdot = f"{float(o.get('MEAN_MOTION_DOT') or 0):+.8f}".replace("+0.", " .").replace("-0.", "-.")
    l1 = (f"1 {cat}U {intl:<8} {ep.year % 100:02d}{doy:012.8f} {mmdot:>10} "
          f"{_exp_field(float(o.get('MEAN_MOTION_DDOT') or 0))} {_exp_field(float(o.get('BSTAR') or 0))} 0 "
          f"{int(o.get('ELEMENT_SET_NO') or 999) % 10000:4d}")
    ecc = f"{float(o['ECCENTRICITY']):.7f}"[2:]
    l2 = (f"2 {cat} {float(o['INCLINATION']):8.4f} {float(o['RA_OF_ASC_NODE']):8.4f} {ecc} "
          f"{float(o['ARG_OF_PERICENTER']):8.4f} {float(o['MEAN_ANOMALY']):8.4f} "
          f"{float(o['MEAN_MOTION']):11.8f}{int(o.get('REV_AT_EPOCH') or 0) % 100000:5d}")
    return l1 + _checksum(l1), l2 + _checksum(l2)


def mean_altitude_km(o: dict) -> float:
    n = float(o["MEAN_MOTION"]) * 2 * math.pi / 86400
    return (MU / (n * n)) ** (1 / 3) - EARTH_R_KM


def _launch_key(intdes: str) -> tuple[int, int]:
    """"2026-256" -> (2026, 256) for ordering."""
    try:
        y, n = intdes.split("-")
        return int(y), int(n[:3])
    except ValueError:
        return (0, 0)


class StarlinkSource:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.session = requests.Session()
        self.session.headers["User-Agent"] = cfg.enrich.user_agent
        self._sky = SatelliteSource(cfg)     # observer, sunlit/dark test and the 10 deg crossing finder
        self._next_gp = 0.0
        self._next_pass = 0.0
        self.batch: dict | None = None       # {intdes, launch_date, count, alt_km, sats: [(name, EarthSatellite)]}
        self.trains: list[dict] = []
        self._sim: list[dict] = []

    def _settings(self) -> dict:
        return self.cfg.sources.get("starlink", {}) or {}

    def poll(self) -> dict:
        now = time.time()
        out: dict = {}
        try:
            if now >= self._next_gp:
                self._next_gp = now + 3600          # retry hourly; the cache file holds the 6 h clock
                objects = self._load_gp()
                if objects is not None:
                    self.batch = self._newest_batch(objects)
                    self._next_pass = 0.0
            if now >= self._next_pass:
                self._next_pass = now + PASS_REFRESH_S
                self.trains = self._compute_trains() if self.batch else []
                out["upcoming"] = list(self.trains)
        except Exception as e:      # never let a satellite take the board down
            log.warning("starlink update failed: %s", e)
        if self._sim:
            out["upcoming"] = list(out.get("upcoming") or []) + self._sim
            self._sim = []
        return out

    # Data -------------------------------------------------------------------

    def _cache(self, name: str) -> Path:
        return Path(self.cfg.enrich.cache_dir) / name

    def _load_gp(self) -> list[dict] | None:
        """Celestrak's last-30-days GP records, from the cache if under 6 h old."""
        f = self._cache("gp-last-30-days.json")
        if f.is_file() and time.time() - f.stat().st_mtime < GP_MAX_AGE_S:
            try:
                return json.loads(f.read_text())
            except ValueError:
                pass
        try:
            r = self.session.get(GP_URL, params=GP_PARAMS, timeout=20)
            r.raise_for_status()
            text = r.text
            data = json.loads(text) if text.strip().startswith("[") else []
            if not text.strip().startswith("[") and "No GP data" not in text:
                raise ValueError(text.strip()[:80] or "empty response")
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps(data))
            return data
        except (requests.RequestException, ValueError, OSError) as e:
            log.warning("starlink: GP fetch failed: %s", e)
            if f.is_file():
                try:
                    return json.loads(f.read_text())      # stale beats nothing
                except ValueError:
                    return None
            return None

    def _launch_date(self, intdes: str) -> datetime | None:
        f = self._cache(f"satcat-{intdes}.json")
        data = None
        if f.is_file():
            try:
                data = json.loads(f.read_text())
            except ValueError:
                data = None
        if data is None:
            try:
                r = self.session.get(SATCAT_URL, params={"INTDES": intdes, "FORMAT": "JSON"}, timeout=20)
                r.raise_for_status()
                data = r.json()
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text(json.dumps(data))
            except (requests.RequestException, ValueError, OSError) as e:
                log.warning("starlink: SATCAT lookup for %s failed: %s", intdes, e)
                return None
        for rec in data or []:
            if rec.get("LAUNCH_DATE"):
                try:
                    return datetime.strptime(rec["LAUNCH_DATE"], "%Y-%m-%d").replace(tzinfo=timezone.utc)
                except ValueError:
                    continue
        return None

    def _newest_batch(self, objects: list[dict]) -> dict | None:
        """The most recently launched Starlink batch in the GP records, within max_age_days."""
        groups: dict[str, list[dict]] = {}
        for o in objects:
            if not str(o.get("OBJECT_NAME", "")).upper().startswith("STARLINK"):
                continue
            intdes = str(o.get("OBJECT_ID") or "")[:8]
            if intdes:
                groups.setdefault(intdes, []).append(o)
        if not groups:
            log.info("starlink: no Starlink launch in Celestrak's last 30 days")
            return None
        intdes = max(groups, key=_launch_key)
        recs = groups[intdes]
        launched = self._launch_date(intdes)
        max_age = float(self._settings().get("max_age_days", 10))   # the group itself covers 30 days at most
        if launched and datetime.now(timezone.utc) - launched > timedelta(days=max_age):
            log.info("starlink: newest batch %s launched %s, older than %g days", intdes, launched.date(), max_age)
            return None
        sats = []
        for o in sorted(recs, key=lambda o: o.get("OBJECT_ID", "")):
            try:
                l1, l2 = omm_to_tle(o)
                sats.append((o["OBJECT_NAME"], ephem.readtle(o["OBJECT_NAME"], l1, l2)))
            except (KeyError, ValueError) as e:
                log.warning("starlink: bad elements for %s: %s", o.get("OBJECT_NAME"), e)
        alts = [mean_altitude_km(o) for o in recs if o.get("MEAN_MOTION")]
        batch = {"intdes": intdes, "launch_date": launched, "count": len(recs),
                 "alt_km": int(round(sum(alts) / len(alts))) if alts else None, "sats": sats}
        log.info("starlink: batch %s, %d satellites at %s km, launched %s", intdes, len(recs), batch["alt_km"],
                 launched.date() if launched else "within 30 days")
        return batch

    # Passes -------------------------------------------------------------------

    def _passes(self, sat: ephem.EarthSatellite, now: datetime, until: datetime) -> list[dict]:
        """Visible passes of one satellite in the window, as satellites.py defines them."""
        obs = self._sky._observer(now)
        out = []
        try:
            for _ in range(80):
                rise, _, peak, max_alt, fall, _ = obs.next_pass(sat, singlepass=True)
                if rise is None or fall is None or peak is None:
                    break
                if rise.datetime().replace(tzinfo=timezone.utc) > until:
                    break
                obs.date = fall + ephem.minute
                if math.degrees(float(max_alt)) < MIN_MAX_ALT:
                    continue
                obs_peak = self._sky._observer(peak.datetime().replace(tzinfo=timezone.utc))
                sunlit, dark = self._sky._sunlit_and_dark(obs_peak, sat)
                if not (sunlit and dark):
                    continue
                max_az = math.degrees(float(sat.az))
                t_start, start_az = self._sky._crossing(sat, rise, peak)
                t_end, end_az = self._sky._crossing(sat, peak, fall)
                out.append({"start": t_start, "end": t_end, "max_alt": math.degrees(float(max_alt)),
                            "start_az": start_az, "max_az": max_az, "end_az": end_az})
        except (RuntimeError, ValueError) as e:     # never up, decayed, or ephem could not converge
            log.debug("starlink pass search: %s", e)
        return out

    def _compute_trains(self) -> list[dict]:
        b = self.batch
        now = datetime.now(timezone.utc)
        until = now + timedelta(hours=LOOKAHEAD_H)
        passes = []
        for _, sat in b["sats"]:
            passes += self._passes(sat, now, until)
        passes.sort(key=lambda p: p["start"])
        trains: list[list[dict]] = []
        for p in passes:
            if trains and (p["start"] - trains[-1][0]["start"]) * 86400 <= TRAIN_WINDOW_S:
                trains[-1].append(p)
            else:
                trains.append([p])
        return [self._train_entry(t) for t in trains[:MAX_TRAINS]]

    def _train_entry(self, group: list[dict]) -> dict:
        b, tz = self.batch, local_tz(self.cfg)
        first, last = group[0], max(group, key=lambda p: p["end"])
        best = max(group, key=lambda p: p["max_alt"])
        start, end = to_local(first["start"], tz), to_local(last["end"], tz)
        peak = to_local(ephem.Date((best["start"] + best["end"]) / 2), tz)
        at_epoch, end_epoch = int(start.timestamp()), int(end.timestamp())
        n, alt = len(group), int(round(best["max_alt"]))
        launched = b["launch_date"]
        age = (datetime.now(timezone.utc) - launched).days if launched else None
        if launched:
            launch_text = t("{date} ({days} days ago), launch {id}", date=launched.strftime("%-d %b %Y"), days=age, id=b["intdes"])
        else:
            launch_text = t("within the last 30 days, launch {id}", id=b["intdes"])
        rises, sets = compass(first["start_az"]), compass(last["end_az"])
        rows = [
            [t("What"), t("A newly launched batch of Starlink satellites, {n} of them, still flying in a line a few seconds apart.", n=b["count"])],
            [t("Launch"), launch_text],
            [t("Satellites"), t("{count} in the batch, {n} of them high enough to see on this pass", count=b["count"], n=n)],
            [t("Altitude"), t("about {km} km, climbing to a working orbit near 500 km", km=b["alt_km"]) if b.get("alt_km") else ""],
            [t("Rises"), t("{time} in the {dir} ({day})", time=clock(start), dir=rises, day=_date_label(start, datetime.now(tz)))],
            [t("Peaks"), t("about {time}, {alt}° up in the {dir}", time=clock(peak), alt=alt, dir=compass(best["max_az"]))],
            [t("Sets"), t("{time} in the {dir}", time=clock(end), dir=sets)],
            [t("Lasts"), t("{min} min {sec} s from first to last", min=int((end_epoch - at_epoch) // 60), sec=int((end_epoch - at_epoch) % 60))],
            [t("Brightness"), t("About as bright as the Big Dipper's stars in the first days, a line of steady dots that do not blink; fainter and more spread out each week as they climb.")],
            [t("Orbit data"), t("Celestrak GP (last 30 days' launches), computed here")],
        ]
        return {
            "kind": "starlink", "key": f"starlink-{b['intdes']}-{at_epoch // 600 * 600}",
            "title": t("Starlink train ({n} satellites)", n=n),
            "sub": t("{start} to {end}, up to {alt}°, a string of lights", start=rises, end=sets, alt=alt),
            "at_epoch": at_epoch, "end_epoch": end_epoch, "icon": "sat", "strip": True, "image": None,
            "details": [r for r in rows if r[1]],
        }

    def simulate(self) -> dict:
        """A fake train 6 minutes from now: queued as an upcoming entry for the
        next poll, and returned as a tile so POST /simulate/starlink shows
        something on the board at once."""
        tz = local_tz(self.cfg)
        at = int(time.time()) + 360
        end = at + 300
        start, finish = datetime.fromtimestamp(at, tz), datetime.fromtimestamp(end, tz)
        rows = [
            [t("What"), t("A newly launched batch of Starlink satellites, 26 of them, still flying in a line a few seconds apart (simulated).")],
            [t("Launch"), t("{days} days ago, launch {id}", days=3, id="2026-999")],
            [t("Satellites"), t("{count} in the batch, {n} of them high enough to see on this pass", count=26, n=24)],
            [t("Altitude"), t("about {km} km, climbing to a working orbit near 500 km", km=300)],
            [t("Rises"), t("{time} in the {dir}", time=clock(start), dir="SW")],
            [t("Peaks"), t("about {time}, {alt}° up in the {dir}", time=clock(datetime.fromtimestamp((at + end) // 2, tz)), alt=48, dir="NW")],
            [t("Sets"), t("{time} in the {dir}", time=clock(finish), dir="NE")],
            [t("Lasts"), t("{min} min {sec} s from first to last", min=5, sec=0)],
            [t("Brightness"), t("About as bright as the Big Dipper's stars, a line of steady dots that do not blink.")],
            [t("Orbit data"), t("simulated")],
        ]
        title = t("Starlink train ({n} satellites)", n=24)
        sub = t("{start} to {end}, up to {alt}°, a string of lights", start="SW", end="NE", alt=48)
        self._sim.append({
            "kind": "starlink", "key": f"starlink-sim-{at}", "title": title,
            "sub": sub, "at_epoch": at, "end_epoch": end,
            "icon": "sat", "strip": True, "image": None, "details": rows,
        })
        photo = Path(__file__).resolve().parent.parent / "static" / "sources" / "starlink.jpg"
        return {
            "kind": "starlink", "key": f"sim-{at}", "hold_s": 600, "priority": 1,
            "title": title, "subtitle": sub,
            "detail": t("rises {time} in the {dir}", time=clock(start), dir="SW"), "detail2": t("launched {days} days ago", days=3),
            "route": "", "phase": t("Rises in {min} min", min=6), "tone": "info", "stats": "", "dst": 0,
            "photo": "/static/sources/starlink.jpg" if photo.is_file() else None, "photo_credit": "", "photo_link": "",
            "timer_mode": "eta", "timer_epoch": at, "kind_label": "Starlink", "details": rows,
        }


if __name__ == "__main__":
    from board import config
    logging.basicConfig(level=logging.INFO)
    src = StarlinkSource(config.load("config.yaml"))
    t0 = time.time()
    out = src.poll()
    b = src.batch
    print(f"computed in {time.time() - t0:.1f}s; batch: " + (f"{b['intdes']} {b['count']} sats at {b['alt_km']} km, launched {b['launch_date']}" if b else "none within max_age_days"))
    print(json.dumps(out, indent=1))
