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
from datetime import datetime, timezone

import ephem

from board.config import Config
from board.i18n import t

# (name, peak month, peak day, zenithal hourly rate, radiant constellation,
# best viewing time, note). The card shows the best time, translated where it
# is used; the note (where to look, what to expect) is kept for the record.
METEOR_SHOWERS = [
    ("Quadrantids", 1, 3, 120, "Bootes", "after midnight", "low in the north-east"),
    ("Lyrids", 4, 22, 18, "Lyra", "after midnight", ""),
    ("Eta Aquariids", 5, 6, 50, "Aquarius", "before dawn", "low in the east"),
    ("Delta Aquariids", 7, 30, 25, "Aquarius", "after midnight", "south"),
    ("Perseids", 8, 12, 100, "Perseus", "after midnight", "north-east"),
    ("Draconids", 10, 8, 10, "Draco", "evening", "north"),
    ("Orionids", 10, 21, 20, "Orion", "after midnight", "south-east"),
    ("Taurids", 11, 5, 5, "Taurus", "evening", "slow bright fireballs"),
    ("Leonids", 11, 17, 15, "Leo", "after midnight", "east"),
    ("Geminids", 12, 14, 150, "Gemini", "all night", "best after 10pm"),
    ("Ursids", 12, 22, 10, "Ursa Minor", "after midnight", "north"),
]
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

        # Meteor showers: within the horizon, including last night's peak (still active).
        for name, mon, day, zhr, radiant, best, _note in METEOR_SHOWERS:
            for year in (today.year, today.year + 1):
                try:
                    peak = today.replace(year=year, month=mon, day=day)
                except ValueError:
                    continue
                delta = (peak - today).days
                if -1 <= delta <= horizon_days:
                    events.append({"kind": "meteor", "name": name, "date": peak.isoformat(),
                                   "days": delta, "when": self._peaks(delta),
                                   "detail": t("meteors, {zhr}/hr, {best}", zhr=zhr, best=t(best)), "radiant": radiant, "icon": "meteor"})

        # Moon: full moons (supermoon or not), lunar eclipses; new moons: solar eclipses.
        obs = ephem.Observer()
        obs.lat, obs.lon = str(self.cfg.location.lat), str(self.cfg.location.lon)
        obs.pressure = 0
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
            if lunar:
                events.append({"kind": "lunar_eclipse", "name": lunar, "date": when_local.date().isoformat(),
                               "days": delta, "when": self._when(delta, when_local), "detail": self._lunar_visibility(obs, full),
                               "icon": "lunar_eclipse"})
            elif km <= SUPERMOON_KM:
                events.append({"kind": "supermoon", "name": t("Supermoon"), "date": when_local.date().isoformat(), "days": delta,
                               "when": self._when(delta, when_local), "detail": t("full moon at its closest, {km} km", km=km_text),
                               "icon": "fullmoon"})
            elif delta <= 7:
                events.append({"kind": "full_moon", "name": t("Full moon"), "date": when_local.date().isoformat(), "days": delta,
                               "when": self._when(delta, when_local), "detail": t("rises around sunset, {km} km", km=km_text), "icon": "fullmoon"})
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
                events.append({"kind": "solar_eclipse", "name": t("Solar eclipse"), "date": when_local.date().isoformat(), "days": delta,
                               "when": self._when(delta, when_local),
                               "detail": t("about {pct}% of the Sun covered here, greatest at {time}. Eye protection needed.",
                                           pct=solar["coverage"], time=when_local.strftime("%-I:%M%p").lower()),
                               "icon": "solar_eclipse"})
            cursor = new + 1

        events.sort(key=lambda e: (e["days"], e["kind"]))
        return events

    # ------------------------------------------------------------------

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
