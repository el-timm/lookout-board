"""Satellites over the location: what is crossing the sky right now and the
next passes worth stepping outside for.

Orbits (TLEs) come from Celestrak: the ISS by catalog number and the
"visual" group of naked-eye satellites, of which a handful of well-known
ones are kept (Tiangong, Hubble, Terra, ...). TLEs are fetched once a day
into enrich.cache_dir and the cached file is used, however old, when the
fetch fails. Positions and passes are computed locally with PyEphem.

A pass counts as visible when the satellite is sunlit at its highest point
while the Sun is more than 6 deg below the observer's horizon. Pass start
and end are the 10 deg altitude crossings, the same threshold as the live
list, since a satellite lower than that is lost in trees and haze.
"""

from __future__ import annotations

import logging
import math
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import ephem
import requests

from board.config import Config
from board.i18n import t
from board.sun import clock, compass, local_tz, to_local

log = logging.getLogger(__name__)

CELESTRAK = "https://celestrak.org/NORAD/elements/gp.php"
GROUPS = {"iss": {"CATNR": "25544"}, "visual": {"GROUP": "visual"}}
TLE_MAX_AGE_S = 24 * 3600
PASS_REFRESH_S = 600
LIVE_REFRESH_S = 30
HORIZON_DEG = 10
MIN_MAX_ALT = 15
LOOKAHEAD_H = 48
# Visual-group members worth naming on a board, in order of fame; TLE name -> display name.
FAMOUS = [("CSS (TIANHE)", "Tiangong"), ("HST", "Hubble"), ("TERRA", "Terra"), ("AQUA", "Aqua"),
          ("ENVISAT", "Envisat"), ("AJISAI (EGS)", "Ajisai"), ("XRISM", "XRISM"), ("SPACEMOBILE-003", "BlueBird 3")]
MAX_FAMOUS = 8


def _clean(name: str) -> str:
    """Celestrak names, minus the status tags some lists carry ("[+]", "[B]")."""
    name = name.strip()
    while name.endswith("]") and "[" in name:
        name = name[:name.rfind("[")].strip()
    return name


class SatelliteSource:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.session = requests.Session()
        self.session.headers["User-Agent"] = cfg.enrich.user_agent
        self.sats: list[tuple[str, ephem.EarthSatellite]] = []
        self.data: dict = {"live": [], "next": [], "updated": ""}
        self._next_tle = 0.0
        self._next_pass = 0.0
        self._next_live = 0.0
        self._passes: list[dict] = []

    def get(self) -> dict:
        now = time.time()
        try:
            if now >= self._next_tle:
                self._next_tle = now + 3600          # retry hourly; the cache file holds the daily clock
                sats = self._load_tles()
                if sats:
                    self.sats, self._next_pass = sats, 0.0
            if now >= self._next_pass:
                self._next_pass = now + PASS_REFRESH_S
                self._passes = self._compute_passes()
            if now >= self._next_live:
                self._next_live = now + LIVE_REFRESH_S
                self.data = {"live": self._compute_live(), "next": self._passes,
                             "updated": datetime.now(local_tz(self.cfg)).isoformat(timespec="seconds")}
        except Exception as e:   # never let the satellites take the board down
            log.warning("satellite update failed: %s", e)
        return self.data

    # TLEs -----------------------------------------------------------------

    def _fetch_group(self, group: str) -> str | None:
        """The group's TLE text, from the cache if fresh, else from Celestrak."""
        f = Path(self.cfg.enrich.cache_dir) / f"tle-{group}.txt"
        if f.is_file() and time.time() - f.stat().st_mtime < TLE_MAX_AGE_S:
            return f.read_text()
        try:
            r = self.session.get(CELESTRAK, params={**GROUPS[group], "FORMAT": "tle"}, timeout=20)
            r.raise_for_status()
            text = r.text
            if "\n2 " not in text:
                raise ValueError(text.strip()[:80] or "empty response")
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(text)
            return text
        except (requests.RequestException, ValueError, OSError) as e:
            log.warning("TLE fetch for %s failed: %s", group, e)
            return f.read_text() if f.is_file() else None   # stale beats nothing

    def _load_tles(self) -> list[tuple[str, ephem.EarthSatellite]]:
        sats, seen = [], set()
        for group in GROUPS:
            text = self._fetch_group(group)
            lines = [ln.rstrip() for ln in (text or "").splitlines() if ln.strip()]
            for i in range(0, len(lines) - 2, 3):
                name = _clean(lines[i])
                shown = "ISS" if group == "iss" else dict(FAMOUS).get(name)
                if not shown or shown in seen:   # the visual list's ISS (ZARYA) is not in FAMOUS; ISS has its own list
                    continue
                try:
                    sats.append((shown, ephem.readtle(name, lines[i + 1], lines[i + 2])))
                    seen.add(shown)
                except ValueError as e:
                    log.warning("bad TLE for %s: %s", name, e)
        order = ["ISS"] + [shown for _, shown in FAMOUS]
        sats.sort(key=lambda s: order.index(s[0]))
        return sats[:MAX_FAMOUS + 1]

    # Computation ------------------------------------------------------------

    def _observer(self, when: datetime | None = None) -> ephem.Observer:
        obs = ephem.Observer()
        obs.lat, obs.lon = str(self.cfg.location.lat), str(self.cfg.location.lon)
        obs.pressure = 0
        obs.date = (when or datetime.now(timezone.utc)).astimezone(timezone.utc)
        return obs

    @staticmethod
    def _sunlit_and_dark(obs: ephem.Observer, sat: ephem.EarthSatellite) -> tuple[bool, bool]:
        """(satellite sunlit, observer in darkness) at obs.date."""
        sat.compute(obs)
        sun = ephem.Sun(obs)
        return (not sat.eclipsed, math.degrees(float(sun.alt)) < -6)

    def _compute_live(self) -> list[dict]:
        obs = self._observer()
        live = []
        for name, sat in self.sats:
            try:
                sunlit, dark = self._sunlit_and_dark(obs, sat)
            except RuntimeError as e:   # decayed or unusable element set
                log.warning("%s: %s", name, e)
                continue
            alt, az = math.degrees(float(sat.alt)), math.degrees(float(sat.az))
            visible = sunlit and dark
            if alt > HORIZON_DEG and (visible or name == "ISS"):
                live.append({"name": name, "alt": int(round(alt)), "az": int(round(az)), "dir": compass(az),
                             "sunlit": sunlit, "visible": visible})
        live.sort(key=lambda s: -s["alt"])
        return live

    def _crossing(self, sat: ephem.EarthSatellite, lo: ephem.Date, hi: ephem.Date) -> tuple[ephem.Date, float]:
        """(time, azimuth deg) where the satellite crosses HORIZON_DEG between lo and hi,
        one of which is above it. ephem's next_pass only knows a 0 deg horizon."""
        obs = self._observer()

        def above(t: ephem.Date) -> bool:
            obs.date = t
            sat.compute(obs)
            return math.degrees(float(sat.alt)) >= HORIZON_DEG

        lo_above = above(lo)
        for _ in range(20):   # bisection: a pass is ~10 min, so this lands within a second
            mid = ephem.Date((lo + hi) / 2)
            if above(mid) == lo_above:
                lo = mid
            else:
                hi = mid
        above(hi)
        return hi, math.degrees(float(sat.az))

    def _compute_passes(self) -> list[dict]:
        tz = local_tz(self.cfg)
        now = datetime.now(timezone.utc)
        until = now + timedelta(hours=LOOKAHEAD_H)
        obs = self._observer()
        passes = []
        for name, sat in self.sats:
            obs.date = now
            try:
                for _ in range(80):   # a low orbit manages about 16 passes a day
                    rise, _, peak, max_alt, fall, _ = obs.next_pass(sat, singlepass=True)
                    if rise is None or fall is None or peak is None:
                        break
                    if rise.datetime().replace(tzinfo=timezone.utc) > until:
                        break
                    obs.date = fall + ephem.minute
                    if math.degrees(float(max_alt)) < MIN_MAX_ALT:
                        continue
                    obs_peak = self._observer(peak.datetime().replace(tzinfo=timezone.utc))
                    sunlit, dark = self._sunlit_and_dark(obs_peak, sat)
                    if not (sunlit and dark):
                        continue
                    max_az = math.degrees(float(sat.az))
                    t_start, start_az = self._crossing(sat, rise, peak)
                    t_end, end_az = self._crossing(sat, peak, fall)
                    start = to_local(t_start, tz)
                    passes.append({
                        "name": name, "start": clock(start), "start_in_s": int((start - now).total_seconds()),
                        "end": clock(to_local(t_end, tz)), "duration_s": int((t_end - t_start) * 86400),
                        "start_epoch": int(start.timestamp()), "end_epoch": int(to_local(t_end, tz).timestamp()),
                        "max_alt": int(round(math.degrees(float(max_alt)))),
                        "start_dir": compass(start_az), "max_dir": compass(max_az), "end_dir": compass(end_az),
                        "date_label": _date_label(start, datetime.now(tz)), "visible": True,
                    })
            except (RuntimeError, ValueError) as e:   # never up, decayed, or ephem could not converge
                log.warning("passes for %s: %s", name, e)
        passes.sort(key=lambda p: (p["name"] != "ISS", p["start_in_s"]))
        iss = [p for p in passes if p["name"] == "ISS"][:1]
        rest = sorted((p for p in passes if p not in iss), key=lambda p: p["start_in_s"])
        return (iss + rest)[:5]


def _date_label(start: datetime, now: datetime) -> str:
    days = (start.date() - now.date()).days
    if days == 0:
        return t("tonight") if start.hour >= 12 else t("this morning")
    if days == 1:
        return t("tomorrow")
    return start.strftime("%A")


if __name__ == "__main__":
    import json
    from board import config
    logging.basicConfig(level=logging.INFO)
    src = SatelliteSource(config.load("config.yaml"))
    t0 = time.time()
    d = src.get()
    print(f"computed in {time.time() - t0:.2f}s, tracking: {[n for n, _ in src.sats]}")
    print(json.dumps(d, indent=1))
    if not any(p["name"] == "ISS" for p in d["next"]):
        # Show the ISS passes the visibility rule dropped, so the machinery is seen to work.
        obs, sat = src._observer(), dict(src.sats)["ISS"]
        for _ in range(8):
            rise, _, _, max_alt, fall, _ = obs.next_pass(sat, singlepass=True)
            print("ISS non-visible pass:", clock(to_local(rise, local_tz(src.cfg))), f"max {math.degrees(float(max_alt)):.0f} deg")
            obs.date = fall + ephem.minute
