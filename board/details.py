"""Everything the board knows about a thing, as rows for the tap-for-detail
sheet on the screen: a list of [label, value] pairs, decided here once so the
page only renders them.

One builder per kind of thing: the events (aircraft, train, bird), the
environment (weather, sun and moon), the sky (planets, the Moon, satellite
passes, sky events, constellations) and the next-up entries. Values are
display text; labels are short.
"""

from __future__ import annotations

from datetime import datetime, timezone

from board.config import Config
from board.geo import compass

Rows = list[list[str]]

PLANET_NOTES = {
    "Mercury": "Closest planet to the Sun; only ever seen low in twilight.",
    "Venus": "Brightest thing in the sky after the Sun and Moon; the evening or morning star.",
    "Mars": "Distinctly orange-red to the eye. A small telescope shows a disc and a polar cap.",
    "Jupiter": "Largest planet. Binoculars show its four big moons as dots in a line.",
    "Saturn": "The rings show in any small telescope at about 25x.",
    "Uranus": "Just visible to the naked eye from a dark site; a faint green-blue star in binoculars.",
    "Neptune": "Needs binoculars or a telescope; a faint blue point.",
}
SATELLITE_NOTES = {
    "ISS": "The International Space Station, about 400 km up, with a crew of seven. As bright as Venus at best, moving steadily with no blinking lights.",
    "Tiangong": "China's space station, about 390 km up, usually with three crew. Nearly as bright as the ISS.",
    "Hubble": "The Hubble Space Telescope, 540 km up, in orbit since 1990.",
    "XRISM": "A Japanese X-ray astronomy satellite launched in 2023, about 575 km up.",
    "Ajisai": "A Japanese laser-ranging satellite from 1986: a mirrored ball 2 m across that flashes as it tumbles.",
}
CHART_NOTE = "the dot is where it sits: the centre is straight overhead, the rim is the horizon, north at the top"
EVENT_NOTES = {
    "meteor": "Meteor showers are the dust trails of comets. Look away from the Moon and streetlights, give your eyes 20 minutes, and no telescope: the streaks are fast and wide.",
    "supermoon": "A full Moon near its closest point to Earth: about 7% larger and 15% brighter than an average full Moon.",
    "full_moon": "The Moon opposite the Sun, rising at sunset and up all night.",
    "lunar_eclipse": "The Moon passes through Earth's shadow. Safe to watch with the naked eye; the Moon often turns copper-red.",
    "solar_eclipse": "The Moon passes in front of the Sun. Never look without eclipse glasses or a projection.",
}


def _clock(ts: float | None, cfg: Config) -> str:
    if not ts:
        return ""
    tz = None
    if cfg.location.timezone:
        try:
            from zoneinfo import ZoneInfo
            tz = ZoneInfo(cfg.location.timezone)
        except Exception:
            tz = None
    d = datetime.fromtimestamp(ts, tz) if tz else datetime.fromtimestamp(ts).astimezone()
    return d.strftime("%-I:%M:%S%p").lower()


def _add(rows: Rows, label: str, value) -> None:
    if value is None or value == "" or value == []:
        return
    rows.append([label, str(value)])


def _airport(ap: dict | None) -> str:
    if not ap:
        return ""
    name, city, code = ap.get("name") or "", ap.get("city") or "", ap.get("iata") or ap.get("icao") or ""
    out = name
    if city and city.lower() not in name.lower():
        out = f"{name}, {city}"
    return f"{out} ({code})" if code else out


# Events ----------------------------------------------------------------------

def event_details(ev, cfg: Config, model: dict | None = None) -> Rows:
    if ev.kind == "aircraft":
        return _aircraft(ev, cfg, model or {})
    if ev.kind == "train":
        return _train(ev, cfg, model or {})
    if ev.kind == "bird":
        return _bird(ev, cfg)
    return []


def _aircraft(ev, cfg: Config, m: dict) -> Rows:
    a, i, rows = ev.data, ev.info, []
    _add(rows, "Callsign", (i.get("callsign") or a.get("flight") or "").strip())
    _add(rows, "Registration", i.get("registration") or a.get("r"))
    t_name, t_code = i.get("type_name") or a.get("desc"), i.get("type") or a.get("t")
    _add(rows, "Aircraft", f"{t_name} ({t_code})" if t_name and t_code and t_code not in t_name else (t_name or t_code))
    _add(rows, "Manufacturer", i.get("manufacturer"))
    _add(rows, "Operator", i.get("airline") or i.get("owner"))
    if i.get("military"):
        _add(rows, "Military", "yes (flagged in the aircraft database)")
    _add(rows, "From", _airport(i.get("origin")))
    _add(rows, "To", _airport(i.get("destination")))
    if i.get("origin"):
        _add(rows, "Route from", {"adsbdb": "the free route database", "aeroapi": "FlightAware AeroAPI"}.get(i.get("route_source"), i.get("route_source")))
    _add(rows, "Doing", m.get("phase"))
    if getattr(ev, "runway", None):
        _add(rows, "Runway", ev.runway)
    alt = a.get("alt_baro")
    if isinstance(alt, (int, float)):
        rate = a.get("baro_rate") or a.get("geom_rate") or 0
        trend = f", climbing {int(rate):,} ft/min" if rate > 100 else f", descending {int(-rate):,} ft/min" if rate < -100 else ", level"
        _add(rows, "Altitude", f"{int(alt):,} ft{trend}")
    elif alt == "ground":
        _add(rows, "Altitude", "on the ground")
    gs = a.get("gs")
    if gs:
        _add(rows, "Ground speed", f"{int(gs)} kt ({int(gs * 1.15078)} mph)")
    if a.get("track") is not None:
        _add(rows, "Heading", f"{int(a['track'])}° ({compass(a['track'])})")
    if a.get("dst") is not None:
        _add(rows, "Distance", f"{a['dst']:.1f} nm ({a['dst'] * 1.15078:.1f} mi) to the {compass(a['dir'])}" if a.get("dir") is not None else f"{a['dst']:.1f} nm")
    if a.get("lat") is not None:
        _add(rows, "Position", f"{a['lat']:.3f}, {a['lon']:.3f}")
    look = (m.get("map") or {}).get("look")
    if look:
        _add(rows, "Where to look", f"{look['dir']}, {look['alt']}° up" + (" (nearly overhead)" if look["alt"] > 70 else " (low on the horizon)" if look["alt"] < 10 else ""))
    _add(rows, "Squawk", a.get("squawk"))
    _add(rows, "Category", a.get("category"))
    if a.get("emergency") and a["emergency"] != "none":
        _add(rows, "Emergency", a["emergency"])
    if a.get("seen") is not None:
        _add(rows, "Position age", f"{a['seen']:.0f} s")
    if a.get("rssi") is not None:
        _add(rows, "Signal", f"{a['rssi']} dBFS")
    _add(rows, "First seen here", _clock(ev.first_seen, cfg))
    _add(rows, "Last update", _clock(ev.last_seen, cfg))
    tier = {"soon": "heads-up, lined up on the location", "near": "in the zone", "high": "high flier, above the ceiling"}.get(ev.tier)
    _add(rows, "Why it is shown", tier)
    _add(rows, "ICAO hex", a.get("hex"))
    _add(rows, "Positions from", {"local": "the local ADS-B receiver", "api": "a public ADS-B feed (adsb.fi, adsb.lol)"}.get(a.get("src"))
         or ("the local receiver" if cfg.aircraft.source == "local" else "a public ADS-B feed (adsb.fi, adsb.lol)"))
    if i.get("photo"):
        _add(rows, "Photo", (i.get("photographer") or "") + (" (a picture of the type, not this aircraft)" if i.get("photo_is_type") else ""))
    return rows


def _train(ev, cfg: Config, m: dict) -> Rows:
    d, i, rows = ev.data, ev.info, []
    _add(rows, "Train", i.get("symbol") or d.get("symbol"))
    _add(rows, "Railroad", i.get("railroad"))
    _add(rows, "Line", i.get("line"))
    _add(rows, "Train number", d.get("train_num"))
    _add(rows, "From", i.get("origin_name"))
    _add(rows, "To", i.get("destination_name"))
    _add(rows, "Next stop", d.get("next_stop"))
    if d.get("delay_min") is not None:
        _add(rows, "Running", "on time" if d["delay_min"] <= 0 else f"{d['delay_min']} min late")
    if i.get("speed_mph"):
        _add(rows, "Speed", f"{i['speed_mph']} mph")
    _add(rows, "Direction", i.get("direction"))
    if d.get("dist_nm") is not None:
        _add(rows, "Distance", f"{d['dist_nm']} nm ({d['dist_nm'] * 1.15078:.1f} mi) to the {d.get('bearing', '')}".strip())
    if d.get("eta_min"):
        _add(rows, "Due here", f"in about {d['eta_min']} min")
    _add(rows, "About", i.get("description"))
    _add(rows, "Usual power", i.get("typical_power"))
    if d.get("source") == "eot":
        _add(rows, "End-of-train unit", d.get("unit_addr"))
        if d.get("pressure_psig") is not None:
            _add(rows, "Brake pipe", f"{d['pressure_psig']} psi")
        if d.get("moving") is not None:
            _add(rows, "Rear of train", "moving" if d["moving"] else "standing still")
        if d.get("marker_light") is not None:
            _add(rows, "Marker light", "on" if d["marker_light"] else "off")
        _add(rows, "Battery", d.get("battery"))
        if d.get("signal_db") is not None:
            _add(rows, "Signal", f"{d['signal_db']:.0f} dB over the noise floor")
        if d.get("packets"):
            _add(rows, "Packets heard", d["packets"])
        if d.get("dpu"):
            _add(rows, "Distributed power", "yes, a mid-train locomotive was heard too")
    _add(rows, "Known from", {"amtrak": "the Amtrak tracker (api-v3.amtraker.com)",
                              "eot": "end-of-train radio telemetry on 457.9375 MHz", "simulated": "a simulation"}.get(d.get("source"), d.get("source")))
    _add(rows, "First seen here", _clock(ev.first_seen, cfg))
    _add(rows, "Last update", _clock(ev.last_seen, cfg))
    if i.get("photo"):
        _add(rows, "Photo", (i.get("photographer") or "") + " (stock photo of the route)")
    return rows


def _bird(ev, cfg: Config) -> Rows:
    d, i, rows = ev.data, ev.info, []
    _add(rows, "Species", i.get("name"))
    _add(rows, "Scientific name", i.get("sci_name"))
    _add(rows, "How many", i.get("count"))
    _add(rows, "Where", i.get("where"))
    _add(rows, "When", i.get("when"))
    _add(rows, "From here", i.get("distance"))
    if d.get("lat") is not None:
        _add(rows, "Position", f"{d['lat']:.3f}, {d['lon']:.3f}")
    _add(rows, "Reported on", "eBird, by a birder's checklist")
    _add(rows, "Checklist", i.get("link"))
    _add(rows, "First shown here", _clock(ev.first_seen, cfg))
    if i.get("photo"):
        _add(rows, "Photo", f"{i.get('photographer') or 'Wikipedia'} (a picture of the species)")
    return rows


# Environment -----------------------------------------------------------------

def weather_details(w: dict | None, cfg: Config) -> Rows:
    if not w:
        return []
    rows: Rows = []
    u = w.get("unit", "")
    _add(rows, "Now", f"{w.get('text', '')}, {w.get('temp')}{u}, feels like {w.get('feels')}{u}")
    for d in (w.get("days") or [])[1:4]:
        if d.get("text"):
            _add(rows, d.get("day", ""), f"{d['text']}, {d.get('hi')}{u} / {d.get('lo')}{u}" + (f", {d['rain']}% chance of rain" if d.get("rain") is not None else ""))
    _add(rows, "Forecast from", w.get("forecast_source"))
    _add(rows, "Humidity", f"{w.get('humidity')}%")
    if w.get("wind") is not None:
        _add(rows, "Wind", f"{w['wind']} {w.get('wind_unit', '')} from the {w.get('wind_dir', '')} ({w.get('wind_deg')}°)")
    days = w.get("days") or []
    if days:
        t = days[0]
        _add(rows, "Today", f"{t.get('text')}, high {t.get('hi')}{u}, low {t.get('lo')}{u}, {t.get('rain')}% chance of rain")
    if w.get("rain_soon"):
        _add(rows, "Next two hours", w["rain_soon"].get("text"))
    if w.get("uv") is not None:
        _add(rows, "UV index", f"{w['uv']} now, {w.get('uv_max')} at its highest today" if w.get("uv_max") is not None else str(w["uv"]))
    air = w.get("air")
    if air:
        parts = [f"AQI {air.get('aqi')} ({air.get('category')})"]
        if air.get("pm25") is not None:
            parts.append(f"PM2.5 {air['pm25']}")
        if air.get("pm10") is not None:
            parts.append(f"PM10 {air['pm10']}")
        if air.get("ozone") is not None:
            parts.append(f"ozone {air['ozone']}")
        _add(rows, "Air quality", ", ".join(parts))
    for al in w.get("alerts") or []:
        _add(rows, f"Alert: {al.get('event')}", f"{al.get('severity')}{', ' + al['headline'] if al.get('headline') else ''}{' (until ' + al['ends'] + ')' if al.get('ends') else ''}")
    for d in days[1:]:
        _add(rows, d.get("day", ""), f"{d.get('text')}, {d.get('hi')}{u} / {d.get('lo')}{u}, rain {d.get('rain')}%")
    _add(rows, "Sunrise, sunset", f"{w.get('sunrise')}, {w.get('sunset')}")
    if w.get("moon_lit") is not None:
        _add(rows, "Moon", f"{w['moon_lit']}% lit, {'waxing' if w.get('moon_waxing') else 'waning'}")
    _add(rows, "Source", "Open-Meteo (forecast, air quality) and the National Weather Service (alerts)")
    if w.get("fetched"):
        _add(rows, "Fetched", _clock(w["fetched"], cfg) if isinstance(w["fetched"], (int, float)) else str(w["fetched"]))
    return rows


def _hms(seconds: float | None) -> str:
    if seconds is None:
        return ""
    s = int(seconds)
    return f"{s // 3600} h {(s % 3600) // 60} min"


def sun_details(sun: dict | None, w: dict | None) -> Rows:
    if not sun:
        return []
    rows: Rows = []
    _add(rows, "Sunrise", sun.get("sunrise"))
    _add(rows, "Sunset", sun.get("sunset"))
    _add(rows, "First light", sun.get("civil_dawn"))
    _add(rows, "Last light", sun.get("civil_dusk"))
    _add(rows, "Golden hour", f"until {sun['golden_am_end']} and from {sun['golden_pm_start']}" if sun.get("golden_am_end") and sun.get("golden_pm_start") else None)
    _add(rows, "Solar noon", sun.get("solar_noon"))
    _add(rows, "Day length", _hms(sun.get("day_length_s")))
    if sun.get("is_up"):
        _add(rows, "Sun now", f"{sun.get('dir')} {sun.get('alt')}° up, {_hms(sun.get('daylight_left_s'))} of daylight left")
    elif sun.get("next_event"):
        _add(rows, "Sun now", f"below the horizon, {sun['next_event']['name']} in {_hms(sun['next_event']['in_s'])}")
    rows += moon_details(sun, w, with_header=True)
    return rows


def moon_details(sun: dict | None, w: dict | None, with_header: bool = False) -> Rows:
    rows: Rows = []
    mo = (sun or {}).get("moon") or {}
    lit, waxing = (w or {}).get("moon_lit"), (w or {}).get("moon_waxing")
    if lit is not None:
        name = _phase_name(lit, waxing)
        trend = "" if name.startswith(("wax", "wan")) else f", {'waxing' if waxing else 'waning'}"
        _add(rows, "Moon phase" if with_header else "Phase", f"{name}, {lit}% lit{trend}")
    if mo.get("is_up"):
        _add(rows, "Moon now" if with_header else "Now", f"up, {mo.get('dir')} {mo.get('alt')}° above the horizon")
    elif mo:
        _add(rows, "Moon now" if with_header else "Now", "below the horizon")
    _add(rows, "Moonrise", mo.get("moonrise"))
    _add(rows, "Moonset", mo.get("moonset"))
    if not with_header:                 # the Moon's own sheet has the chart; the Sun sheet reuses these rows without one
        _add(rows, "Chart", CHART_NOTE)
    try:
        import ephem
        now = ephem.Date(datetime.now(timezone.utc))
        full, new = ephem.next_full_moon(now).datetime(), ephem.next_new_moon(now).datetime()
        _add(rows, "Next full moon", full.replace(tzinfo=timezone.utc).astimezone().strftime("%A %b %-d"))
        _add(rows, "Next new moon", new.replace(tzinfo=timezone.utc).astimezone().strftime("%A %b %-d"))
        moon = ephem.Moon(now)
        _add(rows, "Moon distance" if with_header else "Distance", f"{int(float(moon.earth_distance) * 149_597_870.7):,} km")
    except Exception:
        pass
    return rows


def _phase_name(lit: float, waxing: bool) -> str:
    if lit < 3:
        return "new moon"
    if lit > 97:
        return "full moon"
    if 45 <= lit <= 55:
        return "first quarter" if waxing else "last quarter"
    if lit < 50:
        return "waxing crescent" if waxing else "waning crescent"
    return "waxing gibbous" if waxing else "waning gibbous"


# Sky -------------------------------------------------------------------------

def planet_details(p: dict, sky: dict) -> Rows:
    rows: Rows = []
    _add(rows, "Where", f"{p.get('dir')} ({int(p.get('az', 0))}°), {p.get('alt')}° above the horizon" + (" tonight at 9pm" if sky.get("daytime") else " now"))
    if p.get("mag") is not None:
        m = p["mag"]
        how = "brighter than any star" if m < -1 else "as bright as the brightest stars" if m < 1 else "an ordinary star to the eye" if m < 4 else "needs binoculars"
        _add(rows, "Brightness", f"magnitude {m:+.1f}, {how}")
    if p.get("distance_km"):
        _add(rows, "Distance", f"{p['distance_km'] / 1e6:,.0f} million km, {p['distance_km'] / 17_987_547.48:.0f} light-minutes away")
    _add(rows, "In", p.get("con"))
    _add(rows, "About", PLANET_NOTES.get(p.get("name", "")))
    _add(rows, "Chart", CHART_NOTE)
    _add(rows, "Picture", "NASA")
    return rows


def satellite_details(n: dict) -> Rows:
    rows: Rows = []
    _add(rows, "What", SATELLITE_NOTES.get(n.get("name", ""), "An artificial satellite bright enough to see with the naked eye."))
    if n.get("dir") and n.get("alt") is not None:
        _add(rows, "Now", f"look {n['dir']}, {n['alt']}° up")
    if n.get("start"):
        _add(rows, "Pass", f"{n.get('date_label', '')} {n['start']} to {n.get('end', '')}".strip())
    if n.get("duration_s"):
        _add(rows, "Lasts", f"{int(n['duration_s'] // 60)} min {int(n['duration_s'] % 60)} s")
    if n.get("start_dir"):
        _add(rows, "Path", f"rises in the {n['start_dir']}, peaks {n.get('max_alt')}° up in the {n.get('max_dir')}, sets in the {n.get('end_dir')}")
    _add(rows, "Looks like", "a steady bright point moving across the sky; no blinking (aircraft blink)")
    _add(rows, "Orbit data", "Celestrak TLEs, computed here")
    return rows


def sky_event_details(x: dict) -> Rows:
    rows: Rows = []
    _add(rows, "When", x.get("when"))
    _add(rows, "Date", x.get("date"))
    _add(rows, "Details", x.get("detail"))
    _add(rows, "Radiant", f"constellation {x['radiant']}" if x.get("radiant") else None)
    _add(rows, "About", EVENT_NOTES.get(x.get("kind", "")))
    return rows


def constellation_details(c: dict, sky: dict) -> Rows:
    rows: Rows = []
    _add(rows, "Where", f"look {c.get('where')}" + (" tonight at 9pm" if sky.get("daytime") else " now"))
    _add(rows, "Abbreviation", c.get("abbr"))
    stars = [s for s in sky.get("stars") or [] if s.get("con") == c.get("name")]
    if stars:
        _add(rows, "Bright stars", ", ".join(f"{s['name']} ({s['dir']} {s['alt']}°)" for s in sorted(stars, key=lambda s: s["mag"])[:5]))
    _add(rows, "Chart", "the stick figure as you see it facing that way; dashed gold is the ecliptic, dashed blue the celestial equator")
    return rows


# Next up ---------------------------------------------------------------------

def nextup_aircraft_details(a: dict) -> Rows:
    rows: Rows = []
    _add(rows, "Callsign", a.get("title"))
    _add(rows, "Operator", a.get("subtitle"))
    _add(rows, "Type", a.get("type"))
    _add(rows, "Altitude", f"{a['alt']:,} ft{', descending' if a.get('descending') else ''}" if a.get("alt") is not None else None)
    _add(rows, "Distance", f"{a.get('dst')} nm to the {a.get('dir')}")
    _add(rows, "Due overhead", f"in about {a.get('eta_min')} min")
    _add(rows, "Why it is listed", f"descending toward {a['arriving']}; today's landing direction brings arrivals over this location"
         if a.get("arriving") else "within 15 nm, below 12,000 ft and pointed at this location")
    return rows


def nextup_train_details(t: dict) -> Rows:
    rows: Rows = []
    _add(rows, "Train", t.get("symbol"))
    _add(rows, "From", t.get("origin"))
    _add(rows, "To", t.get("destination"))
    _add(rows, "Due", f"{t.get('due')}, in {t.get('in_min')} min")
    _add(rows, "Direction", t.get("direction"))
    _add(rows, "Known from", "the Amtrak tracker, timed to the nearest station")
    return rows
