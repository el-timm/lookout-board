"""The sky over the location: planets up right now, bright stars, the
constellations overhead, the Moon. Computed locally with PyEphem, no API.

In daylight the tile looks ahead to this evening (21:00 local) so it says
what will be up tonight instead of "nothing, the Sun is out".
"""

from __future__ import annotations

import math
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import ephem

from board.config import Config
from board.i18n import t

PLANETS = ["Mercury", "Venus", "Mars", "Jupiter", "Saturn"]
BRIGHT_STARS = ["Sirius", "Canopus", "Arcturus", "Vega", "Capella", "Rigel", "Procyon", "Betelgeuse",
                "Altair", "Aldebaran", "Antares", "Spica", "Pollux", "Fomalhaut", "Deneb", "Regulus",
                "Castor", "Polaris", "Bellatrix", "Alnilam", "Alioth", "Dubhe", "Mirfak", "Algol"]
COMPASS = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]


def _compass(az_rad: float) -> str:
    return COMPASS[int((math.degrees(az_rad) + 22.5) // 45) % 8]


class SkySource:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.data: dict | None = None
        self._next = 0.0

    def get(self) -> dict | None:
        # Local computation only (no network); the sky turns slowly, so every 5 min is plenty.
        if time.time() >= self._next:
            self._next = time.time() + 300
            try:
                self.data = self._compute()
            except Exception:   # never let the sky take the board down
                pass
        return self.data


    def _compute(self) -> dict:
        loc = self.cfg.location
        obs = ephem.Observer()
        obs.lat, obs.lon = str(loc.lat), str(loc.lon)
        obs.pressure = 0
        tz = None
        if self.cfg.location.timezone:
            from zoneinfo import ZoneInfo
            try:
                tz = ZoneInfo(self.cfg.location.timezone)
            except Exception:
                tz = None
        now_local = datetime.now(tz) if tz else datetime.now().astimezone()
        obs.date = datetime.now(timezone.utc)
        sun = ephem.Sun(obs)
        daytime = math.degrees(float(sun.alt)) > -6
        when_label = t("Now")
        if daytime:
            # Look ahead to 21:00 local tonight (or tomorrow if that is past).
            evening = now_local.replace(hour=21, minute=0, second=0, microsecond=0)
            if evening < now_local:
                evening += timedelta(days=1)
            obs.date = evening.astimezone(timezone.utc)
            when_label = t("Tonight 9pm")

        planets = []
        for name in PLANETS:
            body = getattr(ephem, name)(obs)
            alt = math.degrees(float(body.alt))
            if alt > 5:
                try:
                    con = ephem.constellation(body)[1]
                except Exception:
                    con = None
                planets.append({"name": name, "alt": int(alt), "az": math.degrees(float(body.az)),
                                "dir": _compass(float(body.az)), "mag": float(body.mag), "image": _planet_image(name),
                                "distance_km": float(body.earth_distance) * 149_597_870.7, "con": con})
        planets.sort(key=lambda p: p["mag"])

        moon = ephem.Moon(obs)
        moon_alt = math.degrees(float(moon.alt))
        moon_up = moon_alt > 0

        stars, constellations, abbr_of = [], {}, {}
        for name in BRIGHT_STARS:
            try:
                st = ephem.star(name)
            except KeyError:
                continue
            st.compute(obs)
            alt = math.degrees(float(st.alt))
            if alt > 20:
                abbr, con = ephem.constellation(st)
                abbr_of[con] = abbr
                stars.append({"name": name, "alt": int(alt), "dir": _compass(float(st.az)), "con": con, "mag": float(st.mag)})
                if alt > 45:
                    constellations[con] = max(constellations.get(con, 0), alt)
        stars.sort(key=lambda s: s["mag"])
        ra, dec = obs.radec_of(0, math.pi / 2)
        zabbr, zenith = ephem.constellation((ra, dec))
        abbr_of[zenith] = zabbr
        constellations[zenith] = 90
        overhead = [c for c, _ in sorted(constellations.items(), key=lambda x: -x[1])]
        # Figures drawn as they sit in the sky now, with the horizon, ecliptic
        # and any planets in frame. The Moon and planets are passed in as bodies.
        from board.constellations import sky_figure
        bodies = [{"name": p["name"], "alt": p["alt"], "az": p["az"]} for p in planets]
        if moon_up:
            bodies.append({"name": "Moon", "alt": moon_alt, "az": math.degrees(float(moon.az))})
        figures, overhead_images = {}, []
        for c in overhead[:5]:
            fig = sky_figure(abbr_of[c], obs, bodies)
            if fig:
                figures[abbr_of[c]] = fig["svg"]
                overhead_images.append({"name": c, "abbr": abbr_of[c], "image": f"/constellation/{abbr_of[c]}.svg",
                                        "where": t("{dir} {alt}° up", dir=fig["dir"], alt=fig["alt"]),
                                        "az": fig["az"], "alt": fig["alt"], "dir": fig["dir"]})   # for the sheet's sky chart

        return {
            "when": when_label,
            "daytime": daytime,
            "planets": planets,
            "moon_up": moon_up,
            "moon_alt": int(moon_alt),
            "moon_dir": _compass(float(moon.az)),
            "moon_az": int(math.degrees(float(moon.az))),
            "moon_phase": float(moon.phase),
            "moon_image": _planet_image("Moon"),
            "stars": stars[:6],
            "overhead": overhead[:5],
            "overhead_images": overhead_images,
            "figures": figures,          # abbr -> svg, served at /constellation/<abbr>.svg
            "zenith": zenith,
        }


STATIC = Path(__file__).parent / "static"


def _planet_image(name: str) -> str | None:
    """URL (served by this board) of the bundled NASA image of a planet, if present."""
    f = STATIC / "planets" / f"{name.lower()}.jpg"
    return f"/static/planets/{f.name}" if f.is_file() else None


def sky_tile(s: dict, cfg: Config) -> dict:
    """Display-neutral tile content for the sky, same shape as an event tile."""
    if s["planets"]:
        planets = ", ".join(f"{p['name']} {p['dir']} {p['alt']}°" for p in s["planets"])
    else:
        planets = t("No planets up")
    stars = ", ".join(f"{st['name']} ({st['con']})" for st in s["stars"][:4])
    if s["moon_up"]:
        moon = t("Moon {dir} {alt}°, {lit}% lit", dir=s["moon_dir"], alt=s["moon_alt"], lit=int(round(s["moon_phase"])))
    else:
        moon = t("Moon below the horizon")
    # The brightest planet up (or the Moon) is the tile's picture.
    lead = s["planets"][0]["name"] if s["planets"] else ("Moon" if s["moon_up"] else None)
    photo = _planet_image(lead) if lead else None
    return {
        "kind": "sky", "key": "sky", "live": True, "age_s": 0, "timer": None, "ago": None,
        "photo": photo, "photo_credit": "NASA" if photo else None, "photo_link": None,
        "photo_path": str(STATIC / "planets" / f"{lead.lower()}.jpg") if photo else None,
        "title": s["when"] if s["daytime"] else t("Sky now"),
        "subtitle": planets,
        "detail": t("Overhead: {names}", names=", ".join(s["overhead"])),
        "detail2": stars,
        "route": moon,
        "route_known": True,
        "phase": t("Straight up: {name}", name=s["zenith"]),
        "tone": "info",
        "stats": "",
        "stats_short": "",
    }
