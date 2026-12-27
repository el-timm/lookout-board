"""Weather, forecast, sun and moon for the idle board.

Weather and forecast come from Open-Meteo (free, no key, any location).
The moon phase is computed locally. Fetched every `refresh_s`; the last
good answer is kept if a fetch fails.

Three extras ride along, each on its own timer so one failing source never
holds up the others: National Weather Service alerts (US only, every 5 min),
Open-Meteo air quality and pollen (every 30 min), and, inside the main
fetch, the UV index and the next two hours of 15-minute precipitation.
"""

from __future__ import annotations

import logging
import math
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import requests

from board.config import Config
from board.i18n import t

log = logging.getLogger(__name__)

OPEN_METEO = "https://api.open-meteo.com/v1/forecast"
OPEN_METEO_AIR = "https://air-quality-api.open-meteo.com/v1/air-quality"
NWS_ALERTS = "https://api.weather.gov/alerts/active"
NWS_POINTS = "https://api.weather.gov/points/{lat:.4f},{lon:.4f}"
# NWS icon names (the token in its icon URL) to the WMO codes the screen draws.
NWS_ICON_CODES = {"skc": 0, "few": 1, "sct": 2, "bkn": 3, "ovc": 3, "fog": 45, "haze": 45, "smoke": 45, "dust": 45,
                  "rain": 63, "rain_showers": 80, "rain_showers_hi": 80, "tsra": 95, "tsra_sct": 95, "tsra_hi": 95,
                  "snow": 73, "snow_showers": 85, "rain_snow": 73, "rain_sleet": 66, "snow_sleet": 73, "fzra": 66,
                  "rain_fzra": 66, "snow_fzra": 66, "sleet": 66, "blizzard": 75, "hot": 0, "cold": 0,
                  "tornado": 95, "hurricane": 95, "tropical_storm": 82}
OPEN_METEO_MODELS = ("best_match", "ecmwf_ifs025", "gfs_seamless", "icon_seamless", "gem_seamless")

ALERTS_REFRESH_S = 300
AIR_REFRESH_S = 1800

# Next-2-hours rain: eight 15-minute slots; a slot is wet above this many mm.
RAIN_SLOTS = 8
RAIN_SLOT_MIN = 15
WET_MM = 0.1

# US AQI bands: (upper bound inclusive, category, color). The category is
# translated where it is looked up (_aqi_band), never here.
AQI_BANDS = [
    (50, "Good", "#4caf50"),
    (100, "Moderate", "#ffd54a"),
    (150, "Unhealthy for sensitive groups", "#ff9a3c"),
    (200, "Unhealthy", "#f03c3c"),
    (300, "Very unhealthy", "#9b59b6"),
    (float("inf"), "Hazardous", "#7e0023"),
]
POLLEN = ("alder", "birch", "grass", "mugwort", "olive", "ragweed")
# Most serious first, for sorting NWS alerts.
SEVERITY_RANK = {"Extreme": 0, "Severe": 1, "Moderate": 2, "Minor": 3, "Unknown": 4}

# WMO weather interpretation codes, as Open-Meteo returns them. The words are
# translated where a code is looked up (_wmo_text), never here.
WMO = {
    0: "Clear", 1: "Mostly clear", 2: "Partly cloudy", 3: "Overcast",
    45: "Fog", 48: "Freezing fog",
    51: "Light drizzle", 53: "Drizzle", 55: "Heavy drizzle",
    56: "Freezing drizzle", 57: "Freezing drizzle",
    61: "Light rain", 63: "Rain", 65: "Heavy rain",
    66: "Freezing rain", 67: "Freezing rain",
    71: "Light snow", 73: "Snow", 75: "Heavy snow", 77: "Snow grains",
    80: "Showers", 81: "Showers", 82: "Heavy showers",
    85: "Snow showers", 86: "Snow showers",
    95: "Thunderstorm", 96: "Thunderstorm, hail", 99: "Thunderstorm, hail",
}
# The Moon's phase names, in the source language: moon_phase() answers with
# these so the code can read them (waxing or waning); the screen gets t(name).
# The four principal phases are instants, named within about 0.6 day either
# side; the rest of the time it is one of the in-between names, by quarter.
MOON_PHASE_EXACT = ((0.0, "New moon"), (0.25, "First quarter"), (0.5, "Full moon"), (0.75, "Last quarter"), (1.0, "New moon"))
MOON_PHASE_BETWEEN = ("Waxing crescent", "Waxing gibbous", "Waning gibbous", "Waning crescent")


def _nws_code(icon_url: str, pop) -> int | None:
    """The WMO code for an NWS icon URL such as .../day/snow,30/few?size=medium.
    A split icon (morning, afternoon) takes the wetter half when rain is
    likely and the drier half when it is only a chance, so a day that is a
    flurry at dawn and sun after reads as sun."""
    try:
        path = icon_url.split("/icons/land/", 1)[1].split("?", 1)[0]
    except IndexError:
        return None
    parts = path.split("/")[1:]        # drop day|night
    halves = []
    for part in parts:
        name, _, pct = part.partition(",")
        name = name.replace("wind_", "")
        halves.append((NWS_ICON_CODES.get(name), int(pct) if pct.isdigit() else None))
    halves = [h for h in halves if h[0] is not None]
    if not halves:
        return None
    if len(halves) == 1:
        return halves[0][0]
    wet = max(halves, key=lambda h: (h[1] or 0))
    dry = min(halves, key=lambda h: (h[1] or 0))
    return wet[0] if (wet[1] or 0) >= 50 else dry[0]


def moon_phase(when: datetime | None = None) -> tuple[str, int]:
    """(phase name in the source language, percent illuminated) for a UTC datetime."""
    when = when or datetime.now(timezone.utc)
    known_new = datetime(2000, 1, 6, 18, 14, tzinfo=timezone.utc)
    synodic = 29.530588853
    age = ((when - known_new).total_seconds() / 86400) % synodic
    frac = age / synodic
    lit = int(round((1 - math.cos(2 * math.pi * frac)) / 2 * 100))
    for exact, name in MOON_PHASE_EXACT:
        if abs(frac - exact) < 0.02:
            return name, lit
    return MOON_PHASE_BETWEEN[int(frac * 4)], lit


class WeatherSource:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.session = requests.Session()
        self.session.headers["User-Agent"] = cfg.enrich.user_agent
        self.data: dict | None = None
        self._next = 0.0
        # Each extra keeps its last good value and its own next-fetch time.
        self.alerts: list[dict] = []
        self._alerts_next = 0.0
        self._alerts_warned = False
        self.air: dict | None = None
        self._air_next = 0.0
        # The NWS forecast URL for the location, looked up once per location.
        self._nws_url: str | None = None
        self._nws_for: tuple | None = None
        self._nws_failed_at = 0.0

    def get(self) -> dict | None:
        now = time.time()
        if now >= self._next:
            self._next = now + self.cfg.weather.refresh_s
            fresh = self._fetch()
            if fresh:
                self.data = fresh
        if now >= self._alerts_next:
            self._alerts_next = now + ALERTS_REFRESH_S
            alerts = self._fetch_alerts()
            if alerts is not None:
                self.alerts = alerts
        if now >= self._air_next:
            self._air_next = now + AIR_REFRESH_S
            air = self._fetch_air()
            if air is not None:
                self.air = air
        if self.data is None:
            return None
        return {**self.data, "alerts": self.alerts, "air": self.air}

    def _fetch(self) -> dict | None:
        loc = self.cfg.location
        imperial = self.cfg.weather.units == "imperial"
        params = {
            "latitude": loc.lat, "longitude": loc.lon, "timezone": loc.timezone or "auto",
            "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m,wind_direction_10m,is_day,uv_index",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,sunrise,sunset,precipitation_probability_max,uv_index_max",
            "minutely_15": "precipitation,precipitation_probability",
            "forecast_minutely_15": RAIN_SLOTS,
            "hourly": "temperature_2m,precipitation_probability,precipitation",
            "precipitation_unit": "inch" if imperial else "mm",
            "forecast_hours": 36,
            "past_hours": 24,          # so the graph covers the whole of today, not just from now
            "forecast_days": 7,
            "temperature_unit": "fahrenheit" if imperial else "celsius",
            "wind_speed_unit": "mph" if imperial else "kmh",
        }
        choice = (self.cfg.weather.forecast or "auto").lower()
        if choice in OPEN_METEO_MODELS and choice != "best_match":
            params["models"] = choice
        try:
            r = self.session.get(OPEN_METEO, params=params, timeout=15)
            r.raise_for_status()
            j = r.json()
        except (requests.RequestException, ValueError) as e:
            log.warning("weather fetch failed: %s", e)
            return None
        cur, daily = j.get("current", {}), j.get("daily", {})
        unit = "°F" if imperial else "°C"
        wind_unit = "mph" if imperial else "km/h"
        days = []
        for i, date in enumerate(daily.get("time", [])):
            d = datetime.fromisoformat(date)
            days.append({
                "day": t("Today") if i == 0 else d.strftime("%a"), "date": date,
                "text": _wmo_text(daily["weather_code"][i]),
                "hi": int(round(daily["temperature_2m_max"][i])),
                "lo": int(round(daily["temperature_2m_min"][i])),
                "rain": daily.get("precipitation_probability_max", [None] * 9)[i],
            })
        phase, lit = moon_phase()
        waxing = "axing" in phase or phase in ("New moon", "First quarter")
        for d, code in zip(days, daily.get("weather_code", [])):
            d["code"] = code
        if choice in ("auto", "best_match"):
            source = t("Open-Meteo best match")
        else:
            source = t("Open-Meteo, {model} model", model=choice.split("_")[0].upper())
        if choice in ("auto", "nws"):
            nws_days = self._fetch_nws_days(days)
            if nws_days:
                days, source = nws_days, t("the National Weather Service")
            elif choice == "nws":
                source = t("Open-Meteo best match (the Weather Service did not answer)")
        temp = cur.get("temperature_2m", 0)
        cold = temp <= (34 if imperial else 1)
        uv_max = daily.get("uv_index_max", [None])[0]
        return {
            "uv": _as_int(cur.get("uv_index")),
            "uv_max": _as_int(uv_max),
            "rain_soon": _rain_soon(j.get("minutely_15", {}), cur.get("time"), snow=cold),
            "temp": int(round(cur.get("temperature_2m", 0))),
            "feels": int(round(cur.get("apparent_temperature", 0))),
            "unit": unit,
            "code": cur.get("weather_code"),
            "is_day": bool(cur.get("is_day", 1)),
            "text": _wmo_text(cur.get("weather_code")),
            "humidity": cur.get("relative_humidity_2m"),
            "wind": int(round(cur.get("wind_speed_10m", 0))),
            "wind_unit": wind_unit,
            "wind_dir": _compass(cur.get("wind_direction_10m")),
            "wind_deg": cur.get("wind_direction_10m"),
            "sunrise": _hhmm(daily.get("sunrise", [None])[0]),
            "sunset": _hhmm(daily.get("sunset", [None])[0]),
            "days": days,
            "forecast_source": source,
            # Today's hourly temperature and rain chance, for the small graph.
            "hourly": _hourly_today(j.get("hourly", {}), cur.get("time")),
            "moon": t(phase),
            "moon_lit": lit,
            "moon_waxing": waxing,
            "fetched": time.time(),
        }

    def _fetch_nws_days(self, fallback: list[dict]) -> list[dict] | None:
        """The National Weather Service's day-by-day forecast for the location:
        one entry per date with the day period's high, wording and chance of
        rain and the night period's low. None outside the US or when it does
        not answer (then the caller keeps Open-Meteo's days). A failed lookup
        is not retried for an hour."""
        loc = self.cfg.location
        now = time.time()
        if now - self._nws_failed_at < 3600:
            return None
        key = (round(loc.lat, 4), round(loc.lon, 4))
        try:
            if self._nws_url is None or self._nws_for != key:
                r = self.session.get(NWS_POINTS.format(lat=loc.lat, lon=loc.lon), headers={"Accept": "application/geo+json"}, timeout=15)
                if r.status_code == 404:
                    self._nws_failed_at = now          # outside the NWS grid: not a US location
                    return None
                r.raise_for_status()
                self._nws_url, self._nws_for = r.json()["properties"]["forecast"], key
            r = self.session.get(self._nws_url, headers={"Accept": "application/geo+json"}, timeout=15)
            r.raise_for_status()
            periods = r.json()["properties"]["periods"]
        except (requests.RequestException, ValueError, KeyError) as e:
            log.warning("NWS forecast failed: %s", e)
            self._nws_failed_at = now
            return None
        imperial = self.cfg.weather.units == "imperial"
        by_date: dict[str, dict] = {}
        order: list[str] = []
        for p in periods:
            date = (p.get("startTime") or "")[:10]
            if not date:
                continue
            if date not in by_date:
                by_date[date] = {}
                order.append(date)
            temp = p.get("temperature")
            if temp is not None and p.get("temperatureUnit") == "F" and not imperial:
                temp = (temp - 32) * 5 / 9
            elif temp is not None and p.get("temperatureUnit") == "C" and imperial:
                temp = temp * 9 / 5 + 32
            pop = (p.get("probabilityOfPrecipitation") or {}).get("value")
            entry = by_date[date]
            if p.get("isDaytime"):
                entry.update({"hi": int(round(temp)) if temp is not None else None, "text": p.get("shortForecast") or "",
                              "rain": pop, "code": _nws_code(p.get("icon") or "", pop)})
            else:
                entry.setdefault("lo", int(round(temp)) if temp is not None else None)
                entry.setdefault("night_text", p.get("shortForecast") or "")
                entry.setdefault("night_code", _nws_code(p.get("icon") or "", pop))
                entry.setdefault("night_rain", pop)
        fb = {d.get("date"): d for d in fallback if d.get("date")}
        days = []
        for i, date in enumerate(order[:7]):
            e = by_date[date]
            f = fb.get(date, {})
            d = datetime.fromisoformat(date)
            # The first entry can be tonight only (the day period has passed):
            # take today's high and wording from Open-Meteo so the card is whole.
            days.append({
                "day": t("Today") if i == 0 else d.strftime("%a"), "date": date,
                "text": e.get("text") or e.get("night_text") or f.get("text", ""),
                "hi": e.get("hi") if e.get("hi") is not None else f.get("hi"),
                "lo": e.get("lo") if e.get("lo") is not None else f.get("lo"),
                "rain": e.get("rain") if e.get("rain") is not None else (e.get("night_rain") if e.get("night_rain") is not None else f.get("rain")),
                "code": e.get("code") if e.get("code") is not None else (e.get("night_code") if e.get("night_code") is not None else f.get("code")),
                "night_text": e.get("night_text"),
            })
        return days or None

    def _fetch_alerts(self) -> list[dict] | None:
        """Active NWS alerts for the point, most serious first. None on failure.

        The API only covers the US: anywhere else answers 400 "out of bounds",
        which is logged once and otherwise treated as no alerts.
        """
        loc = self.cfg.location
        try:
            r = self.session.get(NWS_ALERTS, params={"point": f"{loc.lat},{loc.lon}"},
                                 headers={"Accept": "application/geo+json"}, timeout=15)
            r.raise_for_status()
            features = r.json().get("features", [])
        except (requests.RequestException, ValueError) as e:
            if not self._alerts_warned:
                log.warning("NWS alerts unavailable (non-US location, or the service is down): %s", e)
                self._alerts_warned = True
            return None
        alerts = []
        for f in features:
            p = f.get("properties", {})
            alerts.append({
                "event": p.get("event") or "",
                "severity": p.get("severity") or "Unknown",
                "headline": p.get("headline") or "",
                "ends": self._local_hhmm(p.get("ends") or p.get("expires")),
                "urgency": p.get("urgency") or "Unknown",
            })
        alerts.sort(key=lambda a: SEVERITY_RANK.get(a["severity"], 9))
        return alerts

    def _fetch_air(self) -> dict | None:
        """Current US AQI and pollutants; pollen when the API has it. None on failure."""
        loc = self.cfg.location
        base = {"latitude": loc.lat, "longitude": loc.lon, "timezone": "auto"}
        try:
            r = self.session.get(OPEN_METEO_AIR, params={**base, "current": "us_aqi,pm2_5,pm10,ozone"}, timeout=15)
            r.raise_for_status()
            cur = r.json().get("current", {})
            aqi = int(round(cur["us_aqi"]))
        except (requests.RequestException, ValueError, KeyError, TypeError) as e:
            log.warning("air quality fetch failed: %s", e)
            return None
        category, color = _aqi_band(aqi)
        return {
            "aqi": aqi, "category": category, "color": color,
            "pm25": cur.get("pm2_5"), "pm10": cur.get("pm10"), "ozone": cur.get("ozone"),
            "pollen": self._fetch_pollen(base),
        }

    def _fetch_pollen(self, base: dict) -> dict | None:
        """Pollen counts by plant, non-null entries only. Open-Meteo only has
        pollen for Europe; elsewhere every value is null, giving None."""
        try:
            r = self.session.get(OPEN_METEO_AIR, params={**base, "current": ",".join(f"{p}_pollen" for p in POLLEN)}, timeout=15)
            r.raise_for_status()
            cur = r.json().get("current", {})
        except (requests.RequestException, ValueError) as e:
            log.debug("pollen fetch failed: %s", e)
            return None
        pollen = {p: cur[f"{p}_pollen"] for p in POLLEN if cur.get(f"{p}_pollen") is not None}
        return pollen or None

    def _local_hhmm(self, iso: str | None) -> str:
        """An ISO timestamp with offset as "5:00pm" in the board's time zone."""
        if not iso:
            return ""
        try:
            when = datetime.fromisoformat(iso)
            if self.cfg.location.timezone:
                when = when.astimezone(ZoneInfo(self.cfg.location.timezone))
            return when.strftime("%-I:%M%p").lower()
        except (ValueError, KeyError):
            return ""


def weather_tile(w: dict, cfg: Config) -> dict:
    """Display-neutral tile content for the weather, same shape as an event tile."""
    forecast = "  ".join(f"{d['day']} {d['hi']}/{d['lo']}" for d in w["days"][:4])
    return {
        "kind": "weather", "key": "weather", "live": True, "age_s": 0, "timer": None, "ago": None,
        "photo": None, "photo_credit": None, "photo_link": None, "photo_path": None,
        "title": f"{w['temp']}{w['unit']}",
        "subtitle": w["text"],
        "detail": t("Feels {feels}{unit}  Wind {wind} {wind_unit} {wind_dir}  Humidity {humidity}%", feels=w["feels"], unit=w["unit"],
                    wind=w["wind"], wind_unit=w["wind_unit"], wind_dir=w["wind_dir"], humidity=w["humidity"]),
        "detail2": t("Sunrise {sunrise}  Sunset {sunset}", sunrise=w["sunrise"], sunset=w["sunset"]),
        "route": forecast,
        "route_known": True,
        "phase": t("{phase}, {lit}% lit", phase=w["moon"], lit=w["moon_lit"]),
        "tone": "info",
        "stats": "",
        "stats_short": "",
        "days": w["days"],
        "moon_lit": w["moon_lit"],
        "moon": w["moon"],
    }


def _compass(deg) -> str:
    if deg is None:
        return ""
    names = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
    return names[int((deg + 22.5) // 45) % 8]


def _hhmm(iso: str | None) -> str:
    if not iso:
        return ""
    try:
        return datetime.fromisoformat(iso).strftime("%-I:%M").lower()
    except ValueError:
        return ""


def _as_int(value) -> int | None:
    return None if value is None else int(round(value))


def _wmo_text(code) -> str:
    """The weather words for a WMO code, in the active language; "?" for a code the table lacks."""
    text = WMO.get(code)
    return t(text) if text else "?"


def _aqi_band(aqi: int) -> tuple[str, str]:
    """(category in the active language, color) for a US AQI value."""
    for upper, category, color in AQI_BANDS:
        if aqi <= upper:
            break
    return t(category), color


def _hourly_today(hourly: dict, now_iso: str | None) -> list[list]:
    """[[hour (0..23 as float), temperature, rain chance %], ...] for the current local day."""
    times = hourly.get("time") or []
    temps = hourly.get("temperature_2m") or []
    rain = hourly.get("precipitation_probability") or []
    amount = hourly.get("precipitation") or [None] * len(times)
    day = (now_iso or "")[:10]
    out = []
    for when, temp, pr, am in zip(times, temps, rain, amount):
        if when[:10] == day and temp is not None:
            out.append([float(when[11:13]) + float(when[14:16]) / 60, round(float(temp)),
                        int(pr) if pr is not None else None, round(float(am), 2) if am is not None else None])
    return out


def _rain_soon(minutely: dict, now_iso: str | None, snow: bool = False) -> dict | None:
    """Precipitation over the next two hours from Open-Meteo's 15-minute series.

    `minutely` is the raw minutely_15 block (local ISO times, mm). Only slots
    at or after `now_iso` (the current-conditions time, on the same grid)
    count. None when the series is missing or empty.
    """
    times = minutely.get("time") or []
    precip = minutely.get("precipitation") or []
    # Same ISO format on both sides, so string order is time order.
    slots = [(t, p) for t, p in zip(times, precip) if not now_iso or t >= now_iso][:RAIN_SLOTS]
    if not slots:
        return None
    wet = [p is not None and p > WET_MM for _, p in slots]
    hours = RAIN_SLOTS * RAIN_SLOT_MIN // 60
    if not any(wet):
        return {"state": "dry", "in_min": None, "for_min": 0, "text": t("dry next {h} h", h=hours), "snow": snow}
    first = wet.index(True)
    run = 0
    for w in wet[first:]:
        if not w:
            break
        run += 1
    in_min, for_min = first * RAIN_SLOT_MIN, run * RAIN_SLOT_MIN
    # Whole sentences per case (snow or rain, the full two hours or a run of
    # minutes), so a language pack can order each one its own way.
    if first == 0:
        if first + run >= RAIN_SLOTS:
            text = t("snow for next {h} h", h=hours) if snow else t("rain for next {h} h", h=hours)
        else:
            text = t("snow for next {m} min", m=for_min) if snow else t("rain for next {m} min", m=for_min)
        return {"state": "raining", "in_min": 0, "for_min": for_min, "text": text, "snow": snow}
    text = t("snow in {m} min", m=in_min) if snow else t("rain in {m} min", m=in_min)
    return {"state": "starting", "in_min": in_min, "for_min": for_min, "text": text, "snow": snow}
