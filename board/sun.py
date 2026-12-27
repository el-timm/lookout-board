"""The Sun today: where it is now, when it rose and sets, the twilight and
golden-hour times, and its arc across the sky for drawing on the board.

Computed locally with PyEphem, no network. Recomputed every 60 s; the last
good answer is kept if a computation fails.

Horizons: sunrise and sunset use the upper limb at -0:34 (standard
refraction, the almanac convention); civil twilight is the Sun's center at
-6 deg; golden hour is the center at +6 deg.
"""

from __future__ import annotations

import logging
import math
import time
from datetime import datetime, timedelta, timezone, tzinfo

import ephem

from board.config import Config
from board.i18n import t

log = logging.getLogger(__name__)

COMPASS = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]


def compass(deg: float) -> str:
    return COMPASS[int((deg + 22.5) // 45) % 8]


def local_tz(cfg: Config) -> tzinfo:
    """The board's time zone: the configured IANA zone, else the system's."""
    if cfg.location.timezone:
        from zoneinfo import ZoneInfo
        try:
            return ZoneInfo(cfg.location.timezone)
        except Exception:
            log.warning("unknown time zone %r, using the system zone", cfg.location.timezone)
    return datetime.now().astimezone().tzinfo


def to_local(d: ephem.Date, tz: tzinfo) -> datetime:
    """An ephem date (UTC) as an aware local datetime."""
    return d.datetime().replace(tzinfo=timezone.utc).astimezone(tz)


def clock(dt: datetime | None) -> str:
    """7:20am style, no leading zero, lowercase am/pm."""
    return dt.strftime("%-I:%M%p").lower() if dt else ""


def _event(obs: ephem.Observer, body, horizon: str, which: str, use_center: bool) -> datetime | None:
    """A rising/setting of `body` after obs.date, or None where it never happens."""
    obs.horizon = horizon
    try:
        return getattr(obs, which)(body, use_center=use_center).datetime().replace(tzinfo=timezone.utc)
    except (ephem.AlwaysUpError, ephem.NeverUpError):
        return None


class SunSource:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.data: dict | None = None
        self._next = 0.0

    def get(self) -> dict | None:
        if time.time() >= self._next:
            self._next = time.time() + 60
            try:
                self.data = self._compute()
            except Exception as e:   # never let the Sun take the board down
                log.warning("sun compute failed: %s", e)
        return self.data

    def _observer(self) -> ephem.Observer:
        obs = ephem.Observer()
        obs.lat, obs.lon = str(self.cfg.location.lat), str(self.cfg.location.lon)
        obs.pressure = 0
        return obs

    def _compute(self) -> dict:
        tz = local_tz(self.cfg)
        now = datetime.now(tz)
        midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
        obs = self._observer()
        sun = ephem.Sun()

        # Where it is right now.
        obs.date = now.astimezone(timezone.utc)
        sun.compute(obs)
        alt, az = math.degrees(float(sun.alt)), math.degrees(float(sun.az))

        # Today's events: start the search at local midnight so next_* finds today's.
        obs.date = midnight.astimezone(timezone.utc)
        sunrise = _event(obs, sun, "-0:34", "next_rising", False)
        sunset = _event(obs, sun, "-0:34", "next_setting", False)
        try:
            noon = obs.next_transit(sun).datetime().replace(tzinfo=timezone.utc)
        except Exception:
            noon = None
        civil_dawn = _event(obs, sun, "-6", "next_rising", True)
        civil_dusk = _event(obs, sun, "-6", "next_setting", True)
        golden_am_end = _event(obs, sun, "6", "next_rising", True)
        golden_pm_start = _event(obs, sun, "6", "next_setting", True)

        day_length = int((sunset - sunrise).total_seconds()) if sunrise and sunset else 0
        daylight_left = int((sunset - now).total_seconds()) if sunset and sunrise and sunrise <= now < sunset else 0

        # The next of sunrise/sunset after now; past today's pair, it is tomorrow's sunrise.
        nxt = None
        for name, at in (("sunrise", sunrise), ("sunset", sunset)):
            if at and at > now:
                nxt = (name, at)
                break
        if nxt is None:
            obs.date = now.astimezone(timezone.utc)
            at = _event(obs, sun, "-0:34", "next_rising", False)
            nxt = ("sunrise", at) if at else None
        # "name" is the key the kiosk compares (sunrise or sunset); "label" is the word to show.
        next_event = None
        if nxt:
            name, at = nxt
            next_event = {"name": name, "label": t("sunrise") if name == "sunrise" else t("sunset"),
                          "at": clock(at.astimezone(tz)), "in_s": int((at - now).total_seconds()), "at_epoch": int(at.timestamp())}

        # The arcs: alt/az every 15 min from local 0:00 to 24:00, for drawing.
        moon = ephem.Moon()
        path, moon_path = [], []
        for i in range(97):
            hour = i * 0.25
            obs.date = (midnight + timedelta(hours=hour)).astimezone(timezone.utc)
            sun.compute(obs)
            path.append([hour, int(round(math.degrees(float(sun.alt)))), int(round(math.degrees(float(sun.az))))])
            moon.compute(obs)
            moon_path.append([hour, int(round(math.degrees(float(moon.alt)))), int(round(math.degrees(float(moon.az))))])

        # The Moon now and its rise/set today (a day can have none of one or the other).
        obs.date = now.astimezone(timezone.utc)
        moon.compute(obs)
        moon_alt, moon_az = math.degrees(float(moon.alt)), math.degrees(float(moon.az))
        obs.date = midnight.astimezone(timezone.utc)
        end_of_day = (midnight + timedelta(days=1)).astimezone(timezone.utc)
        moonrise = _event(obs, moon, "-0:34", "next_rising", False)
        obs.date = midnight.astimezone(timezone.utc)
        moonset = _event(obs, moon, "-0:34", "next_setting", False)
        if moonrise and moonrise > end_of_day:
            moonrise = None
        if moonset and moonset > end_of_day:
            moonset = None

        local = lambda d: clock(d.astimezone(tz)) if d else ""   # noqa: E731
        return {
            "alt": int(round(alt)),
            "az": int(round(az)),
            "dir": compass(az),
            "is_up": alt > 0,
            "sunrise": local(sunrise),
            "sunset": local(sunset),
            "solar_noon": local(noon),
            "civil_dawn": local(civil_dawn),
            "civil_dusk": local(civil_dusk),
            "golden_am_end": local(golden_am_end),
            "golden_pm_start": local(golden_pm_start),
            "day_length_s": day_length,
            "daylight_left_s": max(0, daylight_left),
            "next_event": next_event,
            "path": path,
            "now_t": now.hour + now.minute / 60 + now.second / 3600,
            "moon": {
                "alt": int(round(moon_alt)), "az": int(round(moon_az)), "dir": compass(moon_az),
                "is_up": moon_alt > 0, "moonrise": local(moonrise), "moonset": local(moonset),
                "path": moon_path,
            },
        }


if __name__ == "__main__":
    import json
    from board import config
    logging.basicConfig(level=logging.INFO)
    d = SunSource(config.load("config.yaml")).get()
    p = d.pop("path")
    print(json.dumps(d, indent=1))
    print("path points:", len(p), "first:", p[0], "noon-ish:", p[48], "last:", p[-1])
    print("path above horizon:", [x for x in p if x[1] > 0][0], "to", [x for x in p if x[1] > 0][-1])
