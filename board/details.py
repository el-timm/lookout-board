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

from board.clock import when_label
from board.enrich import flight_name, marketed
from board.config import Config
from board.geo import compass
from board.i18n import t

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
CHART_NOTE = "the dot is where it sits: the center is straight overhead, the rim is the horizon, north at the top"
EVENT_NOTES = {
    "meteor": "The dust trail of a comet. Streaks appear anywhere in the sky and trace back to the radiant; the longest show 30 to 60 degrees from it, so look high and toward your darkest sky, not at the radiant. Away from the Moon and streetlights, give your eyes 20 minutes; no telescope.",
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
    _add(rows, t("Flight"), flight_name(i))
    _add(rows, t("Callsign"), (i.get("callsign") or a.get("flight") or "").strip())
    if i.get("codeshares"):
        _add(rows, t("Also sold as"), ", ".join(marketed(c) for c in i["codeshares"]))
    _add(rows, t("Registration"), i.get("registration") or a.get("r"))
    t_name, t_code = i.get("type_name") or a.get("desc"), i.get("type") or a.get("t")
    _add(rows, t("Aircraft"), f"{t_name} ({t_code})" if t_name and t_code and t_code not in t_name else (t_name or t_code))
    _add(rows, t("Manufacturer"), i.get("manufacturer"))
    _add(rows, t("Operator"), i.get("airline") or i.get("owner"))
    if i.get("military"):
        _add(rows, t("Military"), t("yes (flagged in the aircraft database)"))
    _add(rows, t("From"), _airport(i.get("origin")))
    _add(rows, t("To"), _airport(i.get("destination")))
    if i.get("origin"):
        _add(rows, t("Route from"), {"adsbdb": t("the free route database"), "aeroapi": t("FlightAware AeroAPI")}.get(i.get("route_source"), i.get("route_source")))
    _add(rows, t("Doing"), m.get("phase"))
    if getattr(ev, "runway", None):
        _add(rows, t("Runway"), ev.runway)
    alt = a.get("alt_baro")
    if isinstance(alt, (int, float)):
        rate = a.get("baro_rate") or a.get("geom_rate") or 0
        alt_s, rate_s = f"{int(alt):,}", f"{int(abs(rate)):,}"
        if rate > 100:
            _add(rows, t("Altitude"), t("{alt} ft, climbing {rate} ft/min", alt=alt_s, rate=rate_s))
        elif rate < -100:
            _add(rows, t("Altitude"), t("{alt} ft, descending {rate} ft/min", alt=alt_s, rate=rate_s))
        else:
            _add(rows, t("Altitude"), t("{alt} ft, level", alt=alt_s))
    elif alt == "ground":
        _add(rows, t("Altitude"), t("on the ground"))
    gs = a.get("gs")
    if gs:
        _add(rows, t("Ground speed"), t("{kt} kt ({mph} mph)", kt=int(gs), mph=int(gs * 1.15078)))
    if a.get("track") is not None:
        _add(rows, t("Heading"), t("{deg}° ({dir})", deg=int(a['track']), dir=compass(a['track'])))
    if a.get("dst") is not None:
        nm, mi = f"{a['dst']:.1f}", f"{a['dst'] * 1.15078:.1f}"
        if a.get("dir") is not None:
            _add(rows, t("Distance"), t("{nm} nm ({mi} mi) to the {dir}", nm=nm, mi=mi, dir=compass(a['dir'])))
        else:
            _add(rows, t("Distance"), t("{nm} nm", nm=nm))
    if a.get("lat") is not None:
        _add(rows, t("Position"), f"{a['lat']:.3f}, {a['lon']:.3f}")
    look = (m.get("map") or {}).get("look")
    if look:
        if look["alt"] > 70:
            _add(rows, t("Where to look"), t("{dir}, {alt}° up (nearly overhead)", dir=look['dir'], alt=look['alt']))
        elif look["alt"] < 10:
            _add(rows, t("Where to look"), t("{dir}, {alt}° up (low on the horizon)", dir=look['dir'], alt=look['alt']))
        else:
            _add(rows, t("Where to look"), t("{dir}, {alt}° up", dir=look['dir'], alt=look['alt']))
    _add(rows, t("Squawk"), a.get("squawk"))
    _add(rows, t("Category"), a.get("category"))
    if a.get("emergency") and a["emergency"] != "none":
        _add(rows, t("Emergency"), a["emergency"])
    if a.get("seen") is not None:
        _add(rows, t("Position age"), t("{s} s", s=f"{a['seen']:.0f}"))
    if a.get("rssi") is not None:
        _add(rows, t("Signal"), t("{rssi} dBFS", rssi=a['rssi']))
    _add(rows, t("First seen here"), _clock(ev.first_seen, cfg))
    _add(rows, t("Last update"), _clock(ev.last_seen, cfg))
    tier = {"soon": t("heads-up, lined up on the location"), "near": t("in the zone"), "high": t("high flier, above the ceiling")}.get(ev.tier)
    _add(rows, t("Why it is shown"), tier)
    _add(rows, t("ICAO hex"), a.get("hex"))
    _add(rows, t("Positions from"), {"local": t("the local ADS-B receiver"), "api": t("a public ADS-B feed (adsb.fi, adsb.lol)")}.get(a.get("src"))
         or (t("the local receiver") if cfg.aircraft.source == "local" else t("a public ADS-B feed (adsb.fi, adsb.lol)")))
    if i.get("photo"):
        who = i.get("photographer") or ""
        _add(rows, t("Photo"), t("{who} (a picture of the type, not this aircraft)", who=who) if i.get("photo_is_type") else who)
    return rows


def _train(ev, cfg: Config, m: dict) -> Rows:
    d, i, rows = ev.data, ev.info, []
    _add(rows, t("Train"), i.get("symbol") or d.get("symbol"))
    _add(rows, t("Railroad"), i.get("railroad"))
    _add(rows, t("Line"), i.get("line"))
    _add(rows, t("Train number"), d.get("train_num"))
    _add(rows, t("From"), i.get("origin_name"))
    _add(rows, t("To"), i.get("destination_name"))
    _add(rows, t("Next stop"), d.get("next_stop"))
    if d.get("delay_min") is not None:
        _add(rows, t("Running"), t("on time") if d["delay_min"] <= 0 else t("{min} min late", min=d['delay_min']))
    if i.get("speed_mph"):
        _add(rows, t("Speed"), t("{mph} mph", mph=i['speed_mph']))
    _add(rows, t("Direction"), i.get("direction"))
    if d.get("dist_nm") is not None:
        mi = f"{d['dist_nm'] * 1.15078:.1f}"
        if d.get("bearing"):
            _add(rows, t("Distance"), t("{nm} nm ({mi} mi) to the {dir}", nm=d['dist_nm'], mi=mi, dir=d['bearing']))
        else:
            _add(rows, t("Distance"), t("{nm} nm ({mi} mi)", nm=d['dist_nm'], mi=mi))
    if d.get("eta_min"):
        _add(rows, t("Due here"), t("in about {min} min", min=d['eta_min']))
    _add(rows, t("About"), i.get("description"))
    _add(rows, t("Usual power"), i.get("typical_power"))
    if d.get("source") == "eot":
        _add(rows, t("End-of-train unit"), d.get("unit_addr"))
        if d.get("pressure_psig") is not None:
            _add(rows, t("Brake pipe"), t("{psi} psi", psi=d['pressure_psig']))
        if d.get("moving") is not None:
            _add(rows, t("Rear of train"), t("moving") if d["moving"] else t("standing still"))
        if d.get("marker_light") is not None:
            _add(rows, t("Marker light"), t("on") if d["marker_light"] else t("off"))
        _add(rows, t("Battery"), d.get("battery"))
        if d.get("signal_db") is not None:
            _add(rows, t("Signal"), t("{db} dB over the noise floor", db=f"{d['signal_db']:.0f}"))
        if d.get("packets"):
            _add(rows, t("Packets heard"), d["packets"])
        if d.get("dpu"):
            _add(rows, t("Distributed power"), t("yes, a mid-train locomotive was heard too"))
    _add(rows, t("Known from"), {"amtrak": t("the Amtrak tracker (api-v3.amtraker.com)"),
                                 "eot": t("end-of-train radio telemetry on 457.9375 MHz"), "simulated": t("a simulation")}.get(d.get("source"), d.get("source")))
    _add(rows, t("First seen here"), _clock(ev.first_seen, cfg))
    _add(rows, t("Last update"), _clock(ev.last_seen, cfg))
    if i.get("photo"):
        _add(rows, t("Photo"), t("{who} (stock photo of the route)", who=i.get("photographer") or ""))
    return rows


def _bird(ev, cfg: Config) -> Rows:
    d, i, rows = ev.data, ev.info, []
    _add(rows, t("Species"), i.get("name"))
    _add(rows, t("Scientific name"), i.get("sci_name"))
    _add(rows, t("How many"), i.get("count"))
    _add(rows, t("Where"), i.get("where"))
    _add(rows, t("When"), when_label(d.get("obs_ts"), cfg) or i.get("when"))
    _add(rows, t("From here"), i.get("distance"))
    if d.get("lat") is not None:
        _add(rows, t("Position"), f"{d['lat']:.3f}, {d['lon']:.3f}")
    _add(rows, t("Reported on"), t("eBird, by a birder's checklist"))
    _add(rows, t("Checklist"), i.get("link"))
    _add(rows, t("First shown here"), _clock(ev.first_seen, cfg))
    if i.get("photo"):
        _add(rows, t("Photo"), t("{who} (a picture of the species)", who=i.get('photographer') or 'Wikipedia'))
    return rows


# Environment -----------------------------------------------------------------

def weather_details(w: dict | None, cfg: Config) -> Rows:
    if not w:
        return []
    rows: Rows = []
    u = w.get("unit", "")
    _add(rows, t("Now"), t("{cond}, {temp}{u}, feels like {feels}{u}", cond=w.get('text', ''), temp=w.get('temp'), feels=w.get('feels'), u=u))
    for d in (w.get("days") or [])[1:4]:
        if d.get("text"):
            if d.get("rain") is not None:
                _add(rows, d.get("day", ""), t("{cond}, {hi}{u} / {lo}{u}, {rain}% chance of rain", cond=d['text'], hi=d.get('hi'), lo=d.get('lo'), rain=d['rain'], u=u))
            else:
                _add(rows, d.get("day", ""), t("{cond}, {hi}{u} / {lo}{u}", cond=d['text'], hi=d.get('hi'), lo=d.get('lo'), u=u))
    _add(rows, t("Forecast from"), w.get("forecast_source"))
    _add(rows, t("Humidity"), f"{w.get('humidity')}%")
    if w.get("wind") is not None:
        _add(rows, t("Wind"), t("{speed} {unit} from the {dir} ({deg}°)", speed=w['wind'], unit=w.get('wind_unit', ''), dir=w.get('wind_dir', ''), deg=w.get('wind_deg')))
    days = w.get("days") or []
    if days:
        today = days[0]
        _add(rows, t("Today"), t("{cond}, high {hi}{u}, low {lo}{u}, {rain}% chance of rain", cond=today.get('text'), hi=today.get('hi'), lo=today.get('lo'), rain=today.get('rain'), u=u))
    if w.get("rain_soon"):
        _add(rows, t("Next two hours"), w["rain_soon"].get("text"))
    if w.get("uv") is not None:
        _add(rows, t("UV index"), t("{uv} now, {max} at its highest today", uv=w['uv'], max=w.get('uv_max')) if w.get("uv_max") is not None else str(w["uv"]))
    air = w.get("air")
    if air:
        parts = [t("AQI {aqi} ({category})", aqi=air.get('aqi'), category=air.get('category'))]
        if air.get("pm25") is not None:
            parts.append(t("PM2.5 {v}", v=air['pm25']))
        if air.get("pm10") is not None:
            parts.append(t("PM10 {v}", v=air['pm10']))
        if air.get("ozone") is not None:
            parts.append(t("ozone {v}", v=air['ozone']))
        _add(rows, t("Air quality"), ", ".join(parts))
    for al in w.get("alerts") or []:
        severity, headline, ends = al.get('severity'), al.get("headline"), al.get("ends")
        if headline and ends:
            text = t("{severity}, {headline} (until {ends})", severity=severity, headline=headline, ends=ends)
        elif headline:
            text = t("{severity}, {headline}", severity=severity, headline=headline)
        elif ends:
            text = t("{severity} (until {ends})", severity=severity, ends=ends)
        else:
            text = str(severity)
        _add(rows, t("Alert: {event}", event=al.get('event')), text)
    for d in days[1:]:
        _add(rows, d.get("day", ""), t("{cond}, {hi}{u} / {lo}{u}, rain {rain}%", cond=d.get('text'), hi=d.get('hi'), lo=d.get('lo'), rain=d.get('rain'), u=u))
    _add(rows, t("Sunrise, sunset"), f"{w.get('sunrise')}, {w.get('sunset')}")
    if w.get("moon_lit") is not None:
        _add(rows, t("Moon"), t("{lit}% lit, waxing", lit=w['moon_lit']) if w.get('moon_waxing') else t("{lit}% lit, waning", lit=w['moon_lit']))
    _add(rows, t("Source"), t("Open-Meteo (forecast, air quality) and the National Weather Service (alerts)"))
    if w.get("fetched"):
        _add(rows, t("Fetched"), _clock(w["fetched"], cfg) if isinstance(w["fetched"], (int, float)) else str(w["fetched"]))
    return rows


def _hms(seconds: float | None) -> str:
    if seconds is None:
        return ""
    s = int(seconds)
    return t("{h} h {m} min", h=s // 3600, m=(s % 3600) // 60)


def sun_details(sun: dict | None, w: dict | None) -> Rows:
    if not sun:
        return []
    rows: Rows = []
    _add(rows, t("Sunrise"), sun.get("sunrise"))
    _add(rows, t("Sunset"), sun.get("sunset"))
    _add(rows, t("First light"), sun.get("civil_dawn"))
    _add(rows, t("Last light"), sun.get("civil_dusk"))
    _add(rows, t("Golden hour"), t("until {am} and from {pm}", am=sun['golden_am_end'], pm=sun['golden_pm_start']) if sun.get("golden_am_end") and sun.get("golden_pm_start") else None)
    _add(rows, t("Solar noon"), sun.get("solar_noon"))
    _add(rows, t("Day length"), _hms(sun.get("day_length_s")))
    if sun.get("is_up"):
        _add(rows, t("Sun now"), t("{dir} {alt}° up, {left} of daylight left", dir=sun.get('dir'), alt=sun.get('alt'), left=_hms(sun.get('daylight_left_s'))))
    elif sun.get("next_event"):
        nxt = sun['next_event']
        _add(rows, t("Sun now"), t("below the horizon, {event} in {left}", event=nxt.get('label') or nxt['name'], left=_hms(nxt['in_s'])))
    rows += moon_details(sun, w, with_header=True)
    return rows


def moon_details(sun: dict | None, w: dict | None, with_header: bool = False) -> Rows:
    rows: Rows = []
    mo = (sun or {}).get("moon") or {}
    lit, waxing = (w or {}).get("moon_lit"), (w or {}).get("moon_waxing")
    if lit is not None:
        name = _phase_name(lit, waxing)
        label = t("Moon phase") if with_header else t("Phase")
        if lit < 3 or lit > 97 or 45 <= lit <= 55:
            # A new, full or quarter Moon: the name does not say which way it is going.
            _add(rows, label, t("{phase}, {lit}% lit, waxing", phase=name, lit=lit) if waxing else t("{phase}, {lit}% lit, waning", phase=name, lit=lit))
        else:
            _add(rows, label, t("{phase}, {lit}% lit", phase=name, lit=lit))
    if mo.get("is_up"):
        _add(rows, t("Moon now") if with_header else t("Now"), t("up, {dir} {alt}° above the horizon", dir=mo.get('dir'), alt=mo.get('alt')))
    elif mo:
        _add(rows, t("Moon now") if with_header else t("Now"), t("below the horizon"))
    _add(rows, t("Moonrise"), mo.get("moonrise"))
    _add(rows, t("Moonset"), mo.get("moonset"))
    if not with_header:                 # the Moon's own sheet has the chart; the Sun sheet reuses these rows without one
        _add(rows, t("Chart"), t(CHART_NOTE))
    try:
        import ephem
        now = ephem.Date(datetime.now(timezone.utc))
        full, new = ephem.next_full_moon(now).datetime(), ephem.next_new_moon(now).datetime()
        _add(rows, t("Next full moon"), full.replace(tzinfo=timezone.utc).astimezone().strftime("%A %b %-d"))
        _add(rows, t("Next new moon"), new.replace(tzinfo=timezone.utc).astimezone().strftime("%A %b %-d"))
        moon = ephem.Moon(now)
        _add(rows, t("Moon distance") if with_header else t("Distance"), t("{km} km", km=f"{int(float(moon.earth_distance) * 149_597_870.7):,}"))
    except Exception:
        pass
    return rows


def _phase_name(lit: float, waxing: bool) -> str:
    if lit < 3:
        return t("new moon")
    if lit > 97:
        return t("full moon")
    if 45 <= lit <= 55:
        return t("first quarter") if waxing else t("last quarter")
    if lit < 50:
        return t("waxing crescent") if waxing else t("waning crescent")
    return t("waxing gibbous") if waxing else t("waning gibbous")


# Sky -------------------------------------------------------------------------

def planet_details(p: dict, sky: dict) -> Rows:
    rows: Rows = []
    where = dict(dir=p.get('dir'), az=int(p.get('az', 0)), alt=p.get('alt'))
    if sky.get("daytime"):
        _add(rows, t("Where"), t("{dir} ({az}°), {alt}° above the horizon tonight at 9pm", **where))
    else:
        _add(rows, t("Where"), t("{dir} ({az}°), {alt}° above the horizon now", **where))
    if p.get("mag") is not None:
        m = p["mag"]
        mag = f"{m:+.1f}"
        if m < -1:
            _add(rows, t("Brightness"), t("magnitude {mag}, brighter than any star", mag=mag))
        elif m < 1:
            _add(rows, t("Brightness"), t("magnitude {mag}, as bright as the brightest stars", mag=mag))
        elif m < 4:
            _add(rows, t("Brightness"), t("magnitude {mag}, an ordinary star to the eye", mag=mag))
        else:
            _add(rows, t("Brightness"), t("magnitude {mag}, needs binoculars", mag=mag))
    if p.get("distance_km"):
        _add(rows, t("Distance"), t("{mkm} million km, {lm} light-minutes away", mkm=f"{p['distance_km'] / 1e6:,.0f}", lm=f"{p['distance_km'] / 17_987_547.48:.0f}"))
    _add(rows, t("In"), p.get("con"))
    note = PLANET_NOTES.get(p.get("name", ""))
    _add(rows, t("About"), t(note) if note else None)
    _add(rows, t("Chart"), t(CHART_NOTE))
    _add(rows, t("Picture"), "NASA")
    return rows


def satellite_details(n: dict) -> Rows:
    rows: Rows = []
    note = SATELLITE_NOTES.get(n.get("name", ""))
    _add(rows, t("What"), t(note) if note else t("An artificial satellite bright enough to see with the naked eye."))
    if n.get("dir") and n.get("alt") is not None:
        _add(rows, t("Now"), t("look {dir}, {alt}° up", dir=n['dir'], alt=n['alt']))
    if n.get("start"):
        if n.get("date_label"):
            _add(rows, t("Pass"), t("{date} {start} to {end}", date=n['date_label'], start=n['start'], end=n.get('end', '')))
        else:
            _add(rows, t("Pass"), t("{start} to {end}", start=n['start'], end=n.get('end', '')))
    if n.get("duration_s"):
        _add(rows, t("Lasts"), t("{min} min {s} s", min=int(n['duration_s'] // 60), s=int(n['duration_s'] % 60)))
    if n.get("start_dir"):
        _add(rows, t("Path"), t("rises in the {start}, peaks {alt}° up in the {peak}, sets in the {end}", start=n['start_dir'], alt=n.get('max_alt'), peak=n.get('max_dir'), end=n.get('end_dir')))
    _add(rows, t("Looks like"), t("a steady bright point moving across the sky; no blinking (aircraft blink)"))
    _add(rows, t("Orbit data"), t("Celestrak TLEs, computed here"))
    return rows


def sky_event_details(x: dict) -> Rows:
    rows: Rows = []
    _add(rows, t("When"), x.get("when"))
    _add(rows, t("Date"), x.get("date"))
    _add(rows, t("Details"), x.get("detail"))
    look, below = x.get("look") or {}, x.get("look_below") or {}
    kind = x.get("kind", "")
    if kind == "meteor":
        _add(rows, t("Radiant"), t("constellation {name}", name=x['radiant']) if x.get("radiant") else None)
        if look:
            where = t("{dir}, {alt}° up, now", dir=look['dir'], alt=look['alt']) if look.get("at") == "now" \
                else t("{dir}, {alt}° up at {time}", dir=look['dir'], alt=look['alt'], time=look['at'])
            _add(rows, t("Where to look"), t("{where}: the meteors fan out from there, so face about halfway between it and the darkest part of your sky", where=where))
        elif below:
            _add(rows, t("Where to look"), t("the radiant is below the horizon at {time}; the shower starts once it has risen", time=below['at']))
        rise = x.get("radiant_rise") or {}
        if rise.get("always"):
            _add(rows, t("Radiant rises"), t("up all night here"))
        elif rise.get("never"):
            _add(rows, t("Radiant rises"), t("not during the dark hours here; a poor night for this shower"))
        elif rise.get("time"):
            _add(rows, t("Radiant rises"), t("{time} in the {dir}; few meteors before then, more as it climbs", time=rise['time'], dir=rise['dir']))
        high = x.get("radiant_high") or {}
        if high.get("time"):
            _add(rows, t("Highest"), t("{time}, {alt}° in the {dir}, after daybreak", time=high['time'], alt=high['alt'], dir=high['dir']) if high.get("daylight")
                 else t("{time}, {alt}° in the {dir}", time=high['time'], alt=high['alt'], dir=high['dir']))
        moon = x.get("moon") or {}
        if "lit" in moon:
            if moon.get("up_until"):
                _add(rows, t("Moon that night"), t("{lit}% lit, up until {time}; the fainter meteors are lost until it sets", lit=moon['lit'], time=moon['up_until']))
            elif moon.get("rises"):
                _add(rows, t("Moon that night"), t("{lit}% lit, rises {time}; dark skies before then", lit=moon['lit'], time=moon['rises']))
            else:
                _add(rows, t("Moon that night"), t("{lit}% lit, down all night: dark skies", lit=moon['lit']))
    path = x.get("path") or {}
    if path:
        _add(rows, t("Moonrise"), t("{time} in the {dir}", time=path['start'], dir=path['start_dir']))
        _add(rows, t("Highest"), t("{time}, {alt}° in the {dir}", time=path['max_time'], alt=path['max_alt'], dir=path['max_dir']))
        _add(rows, t("Moonset"), t("{time} in the {dir}", time=path['end'], dir=path['end_dir']))
    if kind in ("lunar_eclipse", "solar_eclipse"):
        body = t("the Moon") if kind == "lunar_eclipse" else t("the Sun")
        if look:
            _add(rows, t("Greatest eclipse"), t("{time}, {body} {dir} {alt}° up", time=look['at'], body=body, dir=look['dir'], alt=look['alt']))
        elif below:
            _add(rows, t("Greatest eclipse"), t("{time}, with {body} below the horizon here", time=below['at'], body=body))
    note = EVENT_NOTES.get(kind)
    _add(rows, t("About"), t(note) if note else None)
    return rows


def constellation_details(c: dict, sky: dict) -> Rows:
    rows: Rows = []
    if sky.get("daytime"):
        _add(rows, t("Where"), t("look {where} tonight at 9pm", where=c.get('where')))
    else:
        _add(rows, t("Where"), t("look {where} now", where=c.get('where')))
    _add(rows, t("Abbreviation"), c.get("abbr"))
    stars = [s for s in sky.get("stars") or [] if s.get("con") == c.get("name")]
    if stars:
        _add(rows, t("Bright stars"), ", ".join(t("{name} ({dir} {alt}°)", name=s['name'], dir=s['dir'], alt=s['alt']) for s in sorted(stars, key=lambda s: s["mag"])[:5]))
    _add(rows, t("Chart"), t("the stick figure as you see it facing that way; dashed gold is the ecliptic, dashed blue the celestial equator"))
    return rows


# Next up ---------------------------------------------------------------------

def nextup_aircraft_details(a: dict) -> Rows:
    rows: Rows = []
    _add(rows, t("Callsign"), a.get("title"))
    _add(rows, t("Operator"), a.get("subtitle"))
    _add(rows, t("Type"), a.get("type"))
    if a.get("alt") is not None:
        alt = f"{a['alt']:,}"
        _add(rows, t("Altitude"), t("{alt} ft, descending", alt=alt) if a.get('descending') else t("{alt} ft", alt=alt))
    _add(rows, t("Distance"), t("{nm} nm to the {dir}", nm=a.get('dst'), dir=a.get('dir')))
    _add(rows, t("Due overhead"), t("in about {min} min", min=a.get('eta_min')))
    _add(rows, t("Why it is listed"), t("descending toward {airport}; today's landing direction brings arrivals over this location", airport=a['arriving'])
         if a.get("arriving") else t("within 15 nm, below 12,000 ft and pointed at this location"))
    return rows


def nextup_train_details(tr: dict) -> Rows:
    rows: Rows = []
    _add(rows, t("Train"), tr.get("symbol"))
    _add(rows, t("From"), tr.get("origin"))
    _add(rows, t("To"), tr.get("destination"))
    _add(rows, t("Due"), t("{due}, in {min} min", due=tr.get('due'), min=tr.get('in_min')))
    _add(rows, t("Direction"), tr.get("direction"))
    _add(rows, t("Known from"), t("the Amtrak tracker, timed to the nearest station"))
    return rows
