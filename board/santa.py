"""Santa's route on Christmas Eve, computed here, no tracker service needed.

The model every tracker uses: Santa leaves the North Pole as the date line
reaches midnight, sweeps westward so that each place gets its presents at
its own local midnight, and returns to the Pole once the last islands west
of the date line have had theirs. Local midnight is taken from longitude
(15 degrees an hour), which lands within an hour of the clock everywhere
and keeps the whole thing a formula: Dec 25 00:00 at longitude 180 is
Dec 24 12:00 UTC, and the sweep runs 26 hours, UTC+14 to UTC-12.

The board's own location is a stop on the route too, timed on its real
clock (midnight in the configured time zone), so "Santa arrives at
12:00am" is the clock on the wall. Stops are famous cities in longitude
order; the sleigh zigzags north and south between them. The kiosk gets the
whole route once and moves the sleigh itself from the clock, like every
other timer on the screen.
"""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo
except ImportError:          # pragma: no cover
    ZoneInfo = None

# (name, country, lat, lon). Longitude order east to west is the route; the
# list is sorted at load so an addition anywhere stays in place.
STOPS = [
    ("Kiritimati", "Kiribati", 1.87, -157.4), ("Nuku'alofa", "Tonga", -21.13, -175.2), ("Auckland", "New Zealand", -36.85, 174.76),
    ("Suva", "Fiji", -18.14, 178.44), ("Sydney", "Australia", -33.87, 151.21), ("Melbourne", "Australia", -37.81, 144.96),
    ("Brisbane", "Australia", -27.47, 153.03), ("Port Moresby", "Papua New Guinea", -9.44, 147.18), ("Tokyo", "Japan", 35.68, 139.69),
    ("Sapporo", "Japan", 43.06, 141.35), ("Seoul", "South Korea", 37.57, 126.98), ("Manila", "Philippines", 14.6, 120.98),
    ("Perth", "Australia", -31.95, 115.86), ("Beijing", "China", 39.9, 116.4), ("Shanghai", "China", 31.23, 121.47),
    ("Hong Kong", "China", 22.32, 114.17), ("Jakarta", "Indonesia", -6.21, 106.85), ("Singapore", "Singapore", 1.35, 103.82),
    ("Bangkok", "Thailand", 13.76, 100.5), ("Hanoi", "Vietnam", 21.03, 105.85), ("Ulaanbaatar", "Mongolia", 47.92, 106.92),
    ("Dhaka", "Bangladesh", 23.81, 90.41), ("Kathmandu", "Nepal", 27.72, 85.32), ("Kolkata", "India", 22.57, 88.36),
    ("Colombo", "Sri Lanka", 6.93, 79.86), ("Delhi", "India", 28.61, 77.21), ("Mumbai", "India", 19.08, 72.88),
    ("Karachi", "Pakistan", 24.86, 67.0), ("Kabul", "Afghanistan", 34.53, 69.17), ("Tashkent", "Uzbekistan", 41.3, 69.24),
    ("Dubai", "United Arab Emirates", 25.2, 55.27), ("Tehran", "Iran", 35.69, 51.39), ("Baghdad", "Iraq", 33.31, 44.37),
    ("Moscow", "Russia", 55.76, 37.62), ("Nairobi", "Kenya", -1.29, 36.82), ("Addis Ababa", "Ethiopia", 9.03, 38.74),
    ("Istanbul", "Turkey", 41.01, 28.98), ("Jerusalem", "Israel", 31.77, 35.21), ("Cairo", "Egypt", 30.04, 31.24),
    ("Kyiv", "Ukraine", 50.45, 30.52), ("Athens", "Greece", 37.98, 23.73), ("Helsinki", "Finland", 60.17, 24.94),
    ("Cape Town", "South Africa", -33.93, 18.42), ("Johannesburg", "South Africa", -26.2, 28.05), ("Stockholm", "Sweden", 59.33, 18.07),
    ("Warsaw", "Poland", 52.23, 21.01), ("Vienna", "Austria", 48.21, 16.37), ("Rome", "Italy", 41.9, 12.5),
    ("Berlin", "Germany", 52.52, 13.41), ("Copenhagen", "Denmark", 55.68, 12.57), ("Lagos", "Nigeria", 6.52, 3.38),
    ("Oslo", "Norway", 59.91, 10.75), ("Amsterdam", "Netherlands", 52.37, 4.9), ("Paris", "France", 48.86, 2.35),
    ("Madrid", "Spain", 40.42, -3.7), ("London", "United Kingdom", 51.51, -0.13), ("Dublin", "Ireland", 53.35, -6.26),
    ("Lisbon", "Portugal", 38.72, -9.14), ("Casablanca", "Morocco", 33.57, -7.59), ("Accra", "Ghana", 5.6, -0.19),
    ("Dakar", "Senegal", 14.72, -17.47), ("Reykjavik", "Iceland", 64.15, -21.94), ("Nuuk", "Greenland", 64.18, -51.72),
    ("Rio de Janeiro", "Brazil", -22.91, -43.17), ("Sao Paulo", "Brazil", -23.55, -46.63), ("Buenos Aires", "Argentina", -34.6, -58.38),
    ("Halifax", "Canada", 44.65, -63.57), ("Caracas", "Venezuela", 10.48, -66.9), ("Santiago", "Chile", -33.45, -70.67),
    ("Montreal", "Canada", 45.5, -73.57), ("Boston", "United States", 42.36, -71.06), ("New York", "United States", 40.71, -74.01),
    ("Lima", "Peru", -12.05, -77.04), ("Washington", "United States", 38.91, -77.04), ("Toronto", "Canada", 43.65, -79.38),
    ("Havana", "Cuba", 23.11, -82.37), ("Atlanta", "United States", 33.75, -84.39), ("Miami", "United States", 25.76, -80.19),
    ("Chicago", "United States", 41.88, -87.63), ("Nashville", "United States", 36.16, -86.78), ("New Orleans", "United States", 29.95, -90.07),
    ("Winnipeg", "Canada", 49.9, -97.14), ("Dallas", "United States", 32.78, -96.8), ("Mexico City", "Mexico", 19.43, -99.13),
    ("Denver", "United States", 39.74, -104.99), ("Calgary", "Canada", 51.05, -114.07), ("Phoenix", "United States", 33.45, -112.07),
    ("Las Vegas", "United States", 36.17, -115.14), ("Los Angeles", "United States", 34.05, -118.24), ("San Francisco", "United States", 37.77, -122.42),
    ("Seattle", "United States", 47.61, -122.33), ("Vancouver", "Canada", 49.28, -123.12), ("Anchorage", "United States", 61.22, -149.9),
    ("Honolulu", "United States", 21.31, -157.86), ("Pago Pago", "American Samoa", -14.28, -170.7),
]
NORTH_POLE = ("North Pole", "", 90.0, 0.0)
WORLD_PEOPLE = 8.1e9


def _year_for(now: datetime) -> int:
    """The Christmas this run belongs to: the one just gone until the 26th."""
    return now.year if now.month == 12 else now.year - 1 if now.month == 1 else now.year


def route(cfg, now: float | None = None) -> dict:
    """The whole route with a time at every stop, for the kiosk to animate.

    Longitude east of the date line (Kiritimati at -157 but on UTC+14) is
    handled by the sort key: a stop's "route longitude" is where its local
    midnight falls in the sweep, so the Pacific islands west of the date line
    come first and American Samoa, on the other side of it, last.
    """
    t = datetime.fromtimestamp(now or time.time(), tz=timezone.utc)
    year = _year_for(t)
    midnight_utc = datetime(year, 12, 25, 0, 0, tzinfo=timezone.utc)
    start = midnight_utc - timedelta(hours=14)        # midnight at UTC+14, Kiritimati: the first place in the world
    end = midnight_utc + timedelta(hours=12)          # midnight at UTC-12, the last
    loc = cfg.location
    stops = []
    for name, country, lat, lon in STOPS:
        route_lon = lon
        if name == "Kiritimati":
            route_lon = 210                                           # UTC+14: a day ahead of its longitude
        elif name == "Nuku'alofa":
            route_lon = 195                                           # UTC+13
        stops.append((route_lon, name, country, lat, lon))
    # Home, at midnight on its own clock, slotted where that falls in the sweep.
    home_at = None
    try:
        tz = ZoneInfo(loc.timezone) if ZoneInfo and loc.timezone else None
        home_midnight = datetime(year, 12, 25, 0, 0, tzinfo=tz) if tz else None
        if home_midnight:
            home_at = home_midnight.astimezone(timezone.utc)
    except Exception:
        home_at = None
    if home_at is None:
        home_at = start + timedelta(hours=(180 - loc.lon) / 15)
    home_route_lon = -(home_at - midnight_utc).total_seconds() / 3600 * 15
    stops.append((home_route_lon, loc.label or "Home", "", loc.lat, loc.lon))
    stops.sort(key=lambda s: -s[0])
    out = [{"name": NORTH_POLE[0], "country": "", "lat": 90.0, "lon": 0.0, "at_epoch": int(start.timestamp()), "pole": True}]
    for route_lon, name, country, lat, lon in stops:
        at = midnight_utc - timedelta(hours=route_lon / 15)       # local midnight by longitude
        if name == (loc.label or "Home"):
            at = home_at
        out.append({"name": name, "country": country, "lat": lat, "lon": lon, "at_epoch": int(at.timestamp()),
                    "home": name == (loc.label or "Home")})
    out.append({"name": NORTH_POLE[0], "country": "", "lat": 90.0, "lon": 0.0, "at_epoch": int(end.timestamp()), "pole": True})
    return {"year": year, "start_epoch": int(start.timestamp()), "end_epoch": int(end.timestamp()),
            "home_epoch": int(home_at.timestamp()), "home": [loc.lat, loc.lon], "home_label": loc.label or "Home",
            "people": WORLD_PEOPLE, "stops": out}


class SantaSource:
    """One route a year, rebuilt only when the year changes or the board moves."""

    def __init__(self, cfg):
        self.cfg = cfg
        self._route = None
        self._key = None

    def get(self) -> dict | None:
        if not self.cfg.display.santa:
            return None
        now = time.time()
        t = datetime.fromtimestamp(now, tz=timezone.utc)
        if not (t.month == 12 and t.day in (24, 25, 26)):
            return None                          # nothing to push for most of the year
        key = (_year_for(t), self.cfg.location.lat, self.cfg.location.lon, self.cfg.location.timezone)
        if self._key != key:
            self._route = route(self.cfg, now)
            self._key = key
        return self._route
