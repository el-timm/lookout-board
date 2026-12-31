"""Upcoming sky events: meteor shower peaks, full moons and supermoons,
lunar and solar eclipses. Computed locally with PyEphem (no network).

Meteor showers come from a table of the major annual showers (peak dates
drift a day or so year to year; the table is close enough for "peaks
tonight"). Moon events are computed: a full moon is a supermoon when the
Moon is within 360,000 km at the moment of full. Eclipses are found at each
full or new moon by looking at how close the Sun and Moon are to the node:
a lunar eclipse when the full Moon's ecliptic latitude is small enough to
touch Earth's shadow, a solar eclipse as seen from here when the Sun and Moon
overlap in the local sky around new moon while the Sun is up.
"""

from __future__ import annotations

import math
import time
from datetime import date, datetime, timedelta, timezone

import ephem

from board.config import Config
from board.geo import compass
from board.i18n import t

# (name, peak month, peak day, zenithal hourly rate, radiant constellation,
# best viewing time, radiant right ascension in hours and declination in
# degrees (J2000, rounded: a radiant is a region a few degrees across), the
# best hour of the night as a local clock hour). The card shows the best time,
# translated where it is used; the radiant is placed on the sheet's sky chart.
METEOR_SHOWERS = [
    ("Quadrantids", 1, 3, 120, "Bootes", "after midnight", 15.3, 49, 5),
    ("Lyrids", 4, 22, 18, "Lyra", "after midnight", 18.1, 34, 1),
    ("Eta Aquariids", 5, 6, 50, "Aquarius", "before dawn", 22.5, -1, 5),
    ("Delta Aquariids", 7, 30, 25, "Aquarius", "after midnight", 22.7, -16, 1),
    ("Perseids", 8, 12, 100, "Perseus", "after midnight", 3.2, 58, 1),
    ("Draconids", 10, 8, 10, "Draco", "evening", 17.5, 54, 21),
    ("Orionids", 10, 21, 20, "Orion", "after midnight", 6.3, 16, 1),
    ("Taurids", 11, 5, 5, "Taurus", "evening", 3.5, 14, 21),
    ("Leonids", 11, 17, 15, "Leo", "after midnight", 10.1, 22, 1),
    ("Geminids", 12, 14, 150, "Gemini", "all night", 7.5, 33, 0),
    ("Ursids", 12, 22, 10, "Ursa Minor", "after midnight", 14.5, 76, 1),
]
NIGHT_END_HOUR = 7          # the night the sheet describes runs from 6pm to 7am local


def _clock(dt: datetime) -> str:
    return dt.strftime("%-I:%M%p").lower()


def _radiant(ra_h: float, dec: float) -> ephem.FixedBody:
    b = ephem.FixedBody()
    b._ra, b._dec, b._epoch = math.radians(ra_h * 15), math.radians(dec), ephem.J2000
    return b


def _altaz(obs: ephem.Observer, body, when_utc: datetime) -> tuple[float, float]:
    """(altitude, azimuth) in degrees of a body from the observer at a moment."""
    obs.date = when_utc
    body.compute(obs)
    return math.degrees(float(body.alt)), math.degrees(float(body.az))
SUPERMOON_KM = 360_000
AU_KM = 149_597_870.7


class SkyEventsSource:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.data: list[dict] | None = None
        self._next = 0.0

    def get(self) -> list[dict] | None:
        if time.time() >= self._next:
            self._next = time.time() + 3600
            try:
                self.data = self._compute()
            except Exception:
                pass
        return self.data

    # ------------------------------------------------------------------

    def _now_local(self) -> datetime:
        tz = None
        if self.cfg.location.timezone:
            from zoneinfo import ZoneInfo
            try:
                tz = ZoneInfo(self.cfg.location.timezone)
            except Exception:
                tz = None
        return datetime.now(tz) if tz else datetime.now().astimezone()

    def _compute(self, horizon_days: int = 90) -> list[dict]:
        now = self._now_local()
        today = now.date()
        events: list[dict] = []
        obs = ephem.Observer()
        obs.lat, obs.lon = str(self.cfg.location.lat), str(self.cfg.location.lon)
        obs.pressure = 0

        # Meteor showers: within the horizon, including last night's peak (still active).
        for name, mon, day, zhr, radiant, best, ra_h, dec, best_hour in METEOR_SHOWERS:
            for year in (today.year, today.year + 1):
                try:
                    peak = today.replace(year=year, month=mon, day=day)
                except ValueError:
                    continue
                delta = (peak - today).days
                if -1 <= delta <= horizon_days:
                    ev = {"kind": "meteor", "name": name, "date": peak.isoformat(),
                          "days": delta, "when": self._peaks(delta),
                          "detail": t("meteors, {zhr}/hr, {best}", zhr=zhr, best=t(best)), "radiant": radiant, "icon": "meteor"}
                    try:
                        ev.update(self._meteor_sky(obs, _radiant(ra_h, dec), max(peak, today), best_hour, now))
                    except Exception:
                        pass                    # the card still shows without a chart
                    events.append(ev)

        # Moon: full moons (supermoon or not), lunar eclipses; new moons: solar eclipses.
        d = ephem.Date(datetime.now(timezone.utc))
        end = ephem.Date(d + horizon_days)
        cursor = d
        while True:
            full = ephem.next_full_moon(cursor)
            if full > end:
                break
            moon = ephem.Moon(full)
            km = float(moon.earth_distance) * AU_KM
            km_text = f"{int(km):,}"
            when_local = self._to_local(full)
            delta = (when_local.date() - today).days
            lunar = self._lunar_eclipse(full)
            ev = None
            if lunar:
                ev = {"kind": "lunar_eclipse", "name": lunar, "date": when_local.date().isoformat(),
                      "days": delta, "when": self._when(delta, when_local), "detail": self._lunar_visibility(obs, full),
                      "icon": "lunar_eclipse"}
            elif km <= SUPERMOON_KM:
                ev = {"kind": "supermoon", "name": t("Supermoon"), "date": when_local.date().isoformat(), "days": delta,
                      "when": self._when(delta, when_local), "detail": t("full moon at its closest, {km} km", km=km_text),
                      "icon": "fullmoon"}
            elif delta <= 7:
                ev = {"kind": "full_moon", "name": t("Full moon"), "date": when_local.date().isoformat(), "days": delta,
                      "when": self._when(delta, when_local), "detail": t("rises around sunset, {km} km", km=km_text), "icon": "fullmoon"}
            if ev:
                try:
                    ev.update(self._moon_sky(obs, when_local, full if lunar else None))
                except Exception:
                    pass
                events.append(ev)
            cursor = full + 1
        cursor = d
        while True:
            new = ephem.next_new_moon(cursor)
            if new > end:
                break
            solar = self._solar_eclipse_here(obs, new)
            if solar:
                when_local = self._to_local(ephem.Date(solar["max_at"]))
                delta = (when_local.date() - today).days
                ev = {"kind": "solar_eclipse", "name": t("Solar eclipse"), "date": when_local.date().isoformat(), "days": delta,
                      "when": self._when(delta, when_local),
                      "detail": t("about {pct}% of the Sun covered here, greatest at {time}. Eye protection needed.",
                                  pct=solar["coverage"], time=when_local.strftime("%-I:%M%p").lower()),
                      "icon": "solar_eclipse"}
                try:
                    alt, az = _altaz(obs, ephem.Sun(), when_local.astimezone(timezone.utc))
                    ev["look"] = {"az": int(round(az)), "alt": int(round(alt)), "dir": compass(az), "at": _clock(when_local), "label": "Sun"}
                except Exception:
                    pass
                events.append(ev)
            cursor = new + 1

        events.sort(key=lambda e: (e["days"], e["kind"]))
        return events

    # ------------------------------------------------------------------
    # Where to look: numbers for the sheet's all-sky chart and its rows. All
    # local times are the board's zone; the night runs 6pm to 7am.

    def _meteor_sky(self, obs: ephem.Observer, body: ephem.FixedBody, night: date, best_hour: int, now: datetime) -> dict:
        """The radiant on the event night: where it is at the best hour (or now,
        if it is dark now and the radiant is up), when it rises, when it is
        highest, and what the Moon does that night."""
        tz = now.tzinfo
        evening = datetime.combine(night, datetime.min.time(), tz).replace(hour=18)
        best = evening.replace(hour=best_hour) + (timedelta(days=1) if best_hour < 18 else timedelta(0))
        out: dict = {}
        # The moment to show.
        moment, at = best, _clock(best)
        if night == now.date() or (night == (now - timedelta(hours=NIGHT_END_HOUR)).date()):
            sun_alt, _ = _altaz(obs, ephem.Sun(), now.astimezone(timezone.utc))
            r_alt, _ = _altaz(obs, body, now.astimezone(timezone.utc))
            if sun_alt < -6 and r_alt > 0:
                moment, at = now, "now"
        alt, az = _altaz(obs, body, moment.astimezone(timezone.utc))
        if alt > 0:
            out["look"] = {"az": int(round(az)), "alt": int(round(alt)), "dir": compass(az), "at": at, "label": "radiant"}
        else:
            out["look_below"] = {"at": at}
        # Rising and highest point, from the start of the night.
        obs.date = evening.astimezone(timezone.utc)
        try:
            rise = obs.next_rising(body)
            rise_local = self._to_local(rise)
            if rise_local <= evening.replace(hour=NIGHT_END_HOUR) + timedelta(days=1):
                _, raz = _altaz(obs, body, rise_local.astimezone(timezone.utc))
                out["radiant_rise"] = {"time": _clock(rise_local), "dir": compass(raz)}
            else:
                out["radiant_rise"] = {"never": True}            # rises after dawn: not up in the dark this night
        except ephem.AlwaysUpError:
            out["radiant_rise"] = {"always": True}
        except ephem.NeverUpError:
            out["radiant_rise"] = {"never": True}
        try:
            obs.date = evening.astimezone(timezone.utc)
            transit = self._to_local(obs.next_transit(body))
            talt, taz = _altaz(obs, body, transit.astimezone(timezone.utc))
            out["radiant_high"] = {"time": _clock(transit), "alt": int(round(talt)), "dir": compass(taz),
                                   "daylight": transit > evening.replace(hour=NIGHT_END_HOUR) + timedelta(days=1)}
        except Exception:
            pass
        # The Moon that night, at the moment shown.
        moon = ephem.Moon()
        malt, _ = _altaz(obs, moon, moment.astimezone(timezone.utc))
        lit = int(round(float(moon.phase)))
        m: dict = {"lit": lit}
        try:
            if malt > 0:
                m["up_until"] = _clock(self._to_local(obs.next_setting(moon)))
            else:
                rise_local = self._to_local(obs.next_rising(moon))
                if rise_local <= evening.replace(hour=NIGHT_END_HOUR) + timedelta(days=1):
                    m["rises"] = _clock(rise_local)
                else:
                    m["down"] = True
        except Exception:
            pass
        out["moon"] = m
        return out

    def _moon_sky(self, obs: ephem.Observer, when_local: datetime, eclipse_at: ephem.Date | None) -> dict:
        """The Moon's arc on the event night (rise, highest, set), as the chart
        draws a satellite pass; for a lunar eclipse also where the Moon is at
        greatest eclipse, when it is up here."""
        tz = when_local.tzinfo
        night = when_local.date() if when_local.hour >= 12 else when_local.date() - timedelta(days=1)
        noon = datetime.combine(night, datetime.min.time(), tz).replace(hour=12)
        moon = ephem.Moon()
        out: dict = {}
        obs.date = noon.astimezone(timezone.utc)
        rise = self._to_local(obs.next_rising(moon))
        _, raz = _altaz(obs, moon, rise.astimezone(timezone.utc))
        obs.date = rise.astimezone(timezone.utc)
        transit = self._to_local(obs.next_transit(moon))
        talt, taz = _altaz(obs, moon, transit.astimezone(timezone.utc))
        obs.date = transit.astimezone(timezone.utc)
        sett = self._to_local(obs.next_setting(moon))
        _, saz = _altaz(obs, moon, sett.astimezone(timezone.utc))
        out["path"] = {"start": _clock(rise), "start_dir": compass(raz), "max_alt": int(round(talt)), "max_dir": compass(taz),
                       "max_time": _clock(transit), "end": _clock(sett), "end_dir": compass(saz)}
        if eclipse_at is not None:
            mid = self._to_local(eclipse_at)
            alt, az = _altaz(obs, moon, mid.astimezone(timezone.utc))
            if alt > 0:
                out["look"] = {"az": int(round(az)), "alt": int(round(alt)), "dir": compass(az), "at": _clock(mid), "label": "Moon"}
            else:
                out["look_below"] = {"at": _clock(mid)}
        return out

    def _to_local(self, when: ephem.Date) -> datetime:
        dt = when.datetime().replace(tzinfo=timezone.utc)
        return dt.astimezone(self._now_local().tzinfo)

    # The "when" lines are whole sentences per case, with the time of day as
    # a placeholder, so a language pack can order each one its own way.

    @staticmethod
    def _peaks(delta: int) -> str:
        """When a meteor shower peaks, as its card says it (no time of day)."""
        if delta < 0:
            return t("peaks last night, still active")
        if delta == 0:
            return t("peaks tonight")
        if delta == 1:
            return t("peaks tomorrow")
        return t("peaks in {n} days", n=delta)

    @staticmethod
    def _when(delta: int, at: datetime) -> str:
        """When a Moon event falls, as its card says it, with the local time of day."""
        time_of_day = at.strftime("%-I:%M%p").lower()
        if delta < 0:
            return t("last night, still active")
        if delta == 0:
            return t("tonight {time}", time=time_of_day)
        if delta == 1:
            return t("tomorrow {time}", time=time_of_day)
        if delta < 7:
            return t("{weekday} {time}", weekday=at.strftime("%A"), time=time_of_day)
        return t("in {n} days ({date})", n=delta, date=at.strftime("%b %-d"))

    @staticmethod
    def _lunar_eclipse(full: ephem.Date) -> str | None:
        """The name of the lunar eclipse at a full moon, by type, from the
        Moon's ecliptic latitude; None when there is none.

        Earth's umbra is about 0.7 deg across at the Moon's distance and the
        penumbra about 1.4 deg; the Moon is about 0.26 deg in radius.
        """
        moon = ephem.Moon(full)
        lat = abs(math.degrees(float(ephem.Ecliptic(moon, epoch=full).lat)))
        if lat < 0.45:
            return t("Total lunar eclipse")
        if lat < 0.95:
            return t("Partial lunar eclipse")
        if lat < 1.55:
            return t("Penumbral lunar eclipse")
        return None

    def _lunar_visibility(self, obs: ephem.Observer, full: ephem.Date) -> str:
        obs.date = full
        moon = ephem.Moon(obs)
        alt = math.degrees(float(moon.alt))
        if alt > 0:
            return t("Moon above the horizon here at mid-eclipse")
        return t("Moon below the horizon here at mid-eclipse; look for the start or end")

    @staticmethod
    def _solar_eclipse_here(obs: ephem.Observer, new: ephem.Date) -> dict | None:
        """Sample 6 hours either side of new moon; report the best overlap seen with the Sun up."""
        best = None
        for minutes in range(-360, 361, 4):
            obs.date = ephem.Date(new + minutes / 1440.0)
            sun, moon = ephem.Sun(obs), ephem.Moon(obs)
            if float(sun.alt) <= 0:
                continue
            sep = math.degrees(float(ephem.separation(sun, moon)))
            rs, rm = math.degrees(float(sun.radius)), math.degrees(float(moon.radius))
            if sep >= rs + rm:
                continue
            # Overlap fraction of the Sun's diameter, a rough coverage figure.
            coverage = min(100, int(round((rs + rm - sep) / (2 * rs) * 100)))
            if best is None or coverage > best["coverage"]:
                best = {"coverage": coverage, "max_at": float(obs.date)}
        return best


def event_card(e: dict) -> dict:
    """Display-neutral card content for a sky event (same shape the Sky panel uses)."""
    return {"name": e["name"], "when": e["when"], "where": e["detail"], "icon": e["icon"], "days": e["days"], "kind": e["kind"]}
