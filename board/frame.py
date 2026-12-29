"""Tile content and the LED frame.

`tile_model()` turns an event into display-neutral content: title, lines,
phase, photo, timer or "how long ago". Every display renders that model its
own way: the Composer here paints a width x height RGB image for the LED
panels (one pixel per LED, hzeller BDF pixel fonts), and the kiosk page lays
the same model out in HTML at whatever resolution the screen has.
"""

from __future__ import annotations

import time
from pathlib import Path

from PIL import BdfFontFile, Image, ImageDraw, ImageFont

from board.clock import when_label
from board.enrich import flight_name
from board.config import Config
from board.geo import compass
from board.i18n import t
from board.phase import classify
from board.tracker import Event

FONT_DIR = Path(__file__).parent / "fonts"

AMBER = (255, 176, 0)
WHITE = (220, 220, 220)
GREY = (120, 120, 120)
CYAN = (0, 200, 220)
GREEN = (40, 220, 80)
RED = (240, 60, 60)
MAGENTA = (230, 70, 200)
BLACK = (0, 0, 0)
TONE_COLORS = {"arrival": GREEN, "departure": MAGENTA, "alert": RED, "warning": AMBER, "info": WHITE}


# Content --------------------------------------------------------------------

def tile_model(ev: Event, cfg: Config, dim: bool = False) -> dict:
    """Display-neutral content for one event. `dim` = the last event, after it has gone."""
    i = ev.info
    # The corner timer says what it is counting: a countdown before it arrives,
    # time overhead while it is in the zone, and time since it left afterwards.
    now = time.time()
    cpa = closest_approach_s(ev.data) if ev.kind == "aircraft" else None
    # The screen runs the timer itself from `timer_mode` and `timer_epoch`
    # (pushed once, ticked locally); the strings stay for the LED and debug page.
    timer_mode, timer_epoch = None, None
    if dim or not cfg.display.live_timer:
        timer, timer_short = None, None
    elif ev.kind == "aircraft" and (cpa is not None or ev.min_dst_at):
        # Counts down to the moment it is nearest the house, then up from it.
        # Approaching, the moment is extrapolated from track and speed (the
        # position is a few seconds old, so adjusted by the data's age). Once
        # past, it is the moment the board actually saw it nearest, so a
        # weaving aircraft does not keep moving the clock.
        if cpa is not None and cpa > 0 and not ev.receding():
            at = ev.last_seen + cpa
        else:
            at = ev.min_dst_at or ev.last_seen + (cpa or 0)
        left = at - now
        if left > 0:
            timer, timer_short = t("overhead in {t}", t=mmss(left)), f"+{mmss(left)}"
        else:
            timer, timer_short = t("passed {t} ago", t=mmss(-left)), f"-{mmss(-left)}"
        timer_mode, timer_epoch = "cpa", at
    elif ev.tier == "soon":
        timer = timer_short = t("in {min} min", min=ev.data.get('eta_min', 0))
        timer_mode, timer_epoch = "eta", ev.last_seen + ev.data.get("eta_min", 0) * 60
    elif ev.kind == "bird":
        timer, timer_short = None, None       # a report, not a pass: nothing to time
    elif ev.kind not in ("aircraft", "train"):
        # Extra sources choose their timer: age (since first seen), eta (to timer_epoch), or none.
        mode, at = ev.data.get("timer_mode"), ev.data.get("timer_epoch")
        if mode == "lands" and at:
            # A followed flight: down to the landing, then up from it.
            left = float(at) - now
            timer = t("lands in {t}", t=mmss(left)) if left > 0 else t("landed {t} ago", t=mmss(-left))
            timer_short = f"+{mmss(left)}" if left > 0 else f"-{mmss(-left)}"
            timer_mode, timer_epoch = "lands", float(at)
        elif mode == "eta" and at:
            timer = timer_short = t("in {min} min", min=max(1, int(round((at - now) / 60))))
            timer_mode, timer_epoch = "eta", float(at)
        elif mode == "age":
            since = now - float(at) if at else ev.age_s        # from the thing's own time when it has one
            timer, timer_short = t("here {t}", t=mmss(since)), mmss(since)
            timer_mode, timer_epoch = "age", float(at or ev.first_seen)
        else:
            timer, timer_short = None, None
    else:
        timer, timer_short = t("here {t}", t=mmss(ev.age_s)), mmss(ev.age_s)
        timer_mode, timer_epoch = "age", ev.first_seen
    photo, link = i.get("photo"), i.get("photo_link")
    if photo and not photo.lower().split("?")[0].endswith((".jpg", ".jpeg", ".png", ".webp", ".gif")):
        photo, link = None, link or photo       # a web page about the thing, not an image
    m = {
        "kind": ev.kind,
        "key": ev.key,
        "live": not dim,
        "age_s": int(ev.age_s),
        "timer": timer,
        "timer_short": timer_short,
        "timer_mode": timer_mode,
        "timer_epoch": timer_epoch,
        "ago": ago_text(ev) if dim else None,
        "ended_epoch": (ev.ended or ev.last_seen) if dim else None,
        "photo": photo,
        "photo_credit": i.get("photographer"),
        "photo_link": link,
        "photo_path": i.get("photo_path"),
    }
    if ev.kind == "aircraft":
        a = ev.data
        o, d = i.get("origin"), i.get("destination")
        phase, tone = classify(ev, cfg)
        if ev.tier == "soon":
            # Heads-up before it arrives: what it is doing and when to be outside.
            eta = a.get("eta_min", 0)
            rate = a.get("baro_rate") or a.get("geom_rate") or 0
            # Geometry first: coming from the airport's side means it just took off.
            departing = bool(a.get("from_airport")) or rate > 200
            if departing:
                phase = t("Departure, over you in about {eta} min, from the {dir}", eta=eta, dir=compass(a['dir']))
            elif rate < -200:
                phase = t("Landing traffic, over you in about {eta} min, from the {dir}", eta=eta, dir=compass(a['dir']))
            else:
                phase = t("Aircraft, over you in about {eta} min, from the {dir}", eta=eta, dir=compass(a['dir']))
            tone = "departure" if departing else "arrival" if rate < -200 else "info"
        m["map"] = aircraft_map(ev, cfg)
        stats = dict(alt=f"{int(a.get('alt_baro') or 0):,}", gs=int(a.get('gs') or 0), nm=f"{a['dst']:.1f}", dir=compass(a['dir']))
        m.update({
            "title": flight_name(i) or i.get("callsign") or i.get("registration") or ev.key.upper(),
            "subtitle": i.get("airline") or i.get("owner") or (t("Military aircraft") if i.get("military") else ""),
            "detail": i.get("type_name") or i.get("type") or "",
            "detail2": i.get("registration") or "",
            "route": f"{_ap(o)} > {_ap(d)}" if o and d else t("Route unknown"),
            "route_known": bool(o and d),
            "phase": phase,
            "tone": tone,
            "stats": t("{alt} ft  {gs} kt  {nm} nm {dir}", **stats),
            # Compact form for the 128-pixel LED tile, leaves room for the timer.
            "stats_short": t("{alt}ft {gs}kt {nm}nm {dir}", **stats),
        })
    elif ev.kind == "bird":
        count = i.get("count")
        where = i.get("where")
        if where:
            detail = t("{count} seen at {where}", count=count, where=where) if isinstance(count, int) else t("seen at {where}", where=where)
        else:
            detail = t("{count} seen nearby", count=count) if isinstance(count, int) else t("seen nearby")
        # When and where it was seen: the report is after the fact, so the
        # sighting time is the fact, not the time it reached the board. The
        # words for it ("today", "yesterday") are worked out now, not when
        # the report arrived: a card can outlive the day it was first shown.
        when = when_label(ev.data.get("obs_ts"), cfg) or i.get("when")
        if not when:
            phase = t("Seen nearby")
        elif i.get("distance"):
            phase = t("Seen {when}, {distance}", when=when, distance=i['distance'])
        else:
            phase = t("Seen {when}", when=when)
        m.update({
            "title": i.get("name") or t("Bird"),
            "subtitle": i.get("sci_name") or "",
            "detail": detail,
            "detail2": "",
            "where": i.get("where") or "",
            "route": t("Reported on eBird"),
            "route_known": False,
            "phase": phase,
            "tone": "info",
            "stats": "",
            "stats_short": "",
        })
    else:
        if i.get("origin_name") and i.get("destination_name"):
            route, known = f"{i['origin_name']} > {i['destination_name']}", True
        else:
            route, known = i.get("description") or "", False
        motion = " ".join(x for x in (i.get("direction"), t("{mph} mph", mph=i['speed_mph']) if i.get("speed_mph") else None) if x)
        if ev.tier == "soon":
            eta = ev.data.get("eta_min")
            bearing = ev.data.get("bearing")
            # The Amtrak feed gives a distance and speed, so an ETA; the
            # end-of-train radio only hears the train getting louder.
            if eta and bearing:
                status = t("Passing in about {eta} min, from the {dir}", eta=eta, dir=bearing)
            elif eta:
                status = t("Passing in about {eta} min", eta=eta)
            elif bearing:
                status = t("Approaching, radio getting louder, from the {dir}", dir=bearing)
            else:
                status = t("Approaching, radio getting louder")
            i = dict(i, status=status)
        m.update({
            "title": i.get("symbol") or t("Train"),
            "subtitle": i.get("railroad") or "",
            "detail": i.get("line") or "",
            "detail2": motion,
            "route": route,
            "route_known": known,
            "phase": i.get("status") or i.get("typical_power") or "",
            "tone": "arrival" if i.get("status") else "info",
            "stats": "",
            "stats_short": "",
        })
    if ev.kind == "train" and ev.data.get("map"):
        m["map"] = thing_map(ev)
    if ev.kind not in ("aircraft", "train", "bird"):
        d = ev.data
        if d.get("map"):
            m["map"] = thing_map(ev)
        m.update({
            "title": d.get("title") or ev.key, "subtitle": d.get("subtitle") or "",
            "detail": d.get("detail") or "", "detail2": d.get("detail2") or "",
            "route": d.get("route") or "", "route_known": bool(d.get("route")),
            "phase": d.get("phase") or "", "tone": d.get("tone") or "info",
            "stats": d.get("stats") or "", "stats_short": d.get("stats_short") or d.get("stats") or "",
            "kind_label": d.get("kind_label") or ev.kind.capitalize(),
        })
        if d.get("flight"):
            # A followed flight (board/flights.py): the onboard view the screen draws.
            m["flight"] = d["flight"]
            m["hex"] = d.get("hex")
    # Everything known about it, for the tap-for-detail sheet on the screen.
    from board.details import event_details
    m["details"] = ev.data.get("details") if ev.kind not in ("aircraft", "train", "bird") else event_details(ev, cfg, m)
    if ev.kind == "bird":
        m["obs_ts"] = ev.data.get("obs_ts")
        m["when"] = when_label(ev.data.get("obs_ts"), cfg) or ev.info.get("when")   # the card caption ("today 7:00am"), apart from the phase sentence
    return m


def aircraft_map(ev: Event, cfg: Config) -> dict | None:
    """What the sheet draws for an aircraft: where it is and is heading, where
    it has been, which runway it is on, where it is bound, and where to look
    for it in the sky from the location."""
    from board.geo import sky_position
    a, i = ev.data, ev.info
    if a.get("lat") is None or a.get("lon") is None:
        return None
    loc = cfg.location
    alt = a.get("alt_geom") if isinstance(a.get("alt_geom"), (int, float)) else a.get("alt_baro")
    look = None
    if isinstance(alt, (int, float)):
        az, el = sky_position(loc.lat, loc.lon, a["lat"], a["lon"], float(alt))
        if el > 0:
            look = {"az": int(round(az)), "alt": int(round(el)), "dir": compass(az)}
    trail = ev.trail
    if len(trail) > 80:
        trail = trail[:: len(trail) // 80 + 1]
    def endpoint(ap):
        """[lat, lon, code] for a route end. AeroAPI routes carry no coordinates,
        so an airport the config knows (the main airport is always one end
        of a flight shown here) fills them in."""
        if not ap:
            return None
        code = ap.get("iata") or ap.get("icao") or ""
        if ap.get("lat") is not None:
            return [ap["lat"], ap["lon"], code]
        codes = {c for c in (ap.get("iata"), ap.get("icao")) if c}
        for known in cfg.airports:
            if known.icao in codes or known.label in codes or known.icao[1:] in codes:
                return [known.lat, known.lon, code]
        return None
    return {"lat": a["lat"], "lon": a["lon"], "track": a.get("track"), "gs": a.get("gs"),
            "alt": alt if isinstance(alt, (int, float)) else None, "dst": a.get("dst"),
            "trail": [[round(lat, 4), round(lon, 4)] for _, lat, lon, _ in trail],
            "runway": ev.runway, "look": look,
            "dest": endpoint(i.get("destination")), "orig": endpoint(i.get("origin"))}


def thing_map(ev: Event) -> dict:
    """The map block for a train or ship: its own position, course and speed
    from the detection, plus the trail the tracker kept."""
    d = dict(ev.data.get("map") or {})
    trail = ev.trail
    if len(trail) > 80:
        trail = trail[:: len(trail) // 80 + 1]
    d["trail"] = [[round(lat, 4), round(lon, 4)] for _, lat, lon, _ in trail]
    d.setdefault("look", None); d.setdefault("dest", None); d.setdefault("orig", None); d.setdefault("runway", None)
    return d


def closest_approach_s(a: dict) -> float | None:
    """Seconds until the aircraft is nearest the house along its current track
    (negative once past). None without a usable track and speed."""
    gs, track = a.get("gs") or 0, a.get("track")
    if gs < 30 or track is None or a.get("dst") is None or a.get("dir") is None:
        return None
    import math
    to_house = (a["dir"] + 180) % 360                    # bearing from the aircraft to the house
    angle = math.radians((track - to_house + 180) % 360 - 180)
    along_nm = a["dst"] * math.cos(angle)                # positive while still approaching
    return along_nm / gs * 3600


def mmss(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 60}:{s % 60:02d}"


def ago_text(ev: Event) -> str:
    s = int(time.time() - (ev.ended or ev.last_seen))
    if s < 3600:
        return t("{t} ago", t=mmss(s))
    if s < 86400:
        h, m = divmod(s // 60, 60)
        return t("{h} h {m} min ago", h=h, m=m) if h < 6 else t("{h} h ago", h=h)
    return t("{d} d ago", d=s // 86400)


def _ap(ap: dict) -> str:
    return f"{ap.get('iata') or ap.get('icao')} {ap.get('city') or ''}".strip()


# LED frame ------------------------------------------------------------------

_fonts: dict[str, ImageFont.ImageFont] = {}


def font(name: str, cache_dir: Path) -> ImageFont.ImageFont:
    """Load a BDF pixel font, converting to PIL's bitmap format once."""
    if name in _fonts:
        return _fonts[name]
    out = cache_dir / "fonts" / name
    out.parent.mkdir(parents=True, exist_ok=True)
    if not out.with_suffix(".pil").exists():
        with open(FONT_DIR / f"{name}.bdf", "rb") as fp:
            BdfFontFile.BdfFontFile(fp).save(str(out))
    _fonts[name] = ImageFont.load(str(out.with_suffix(".pil")))
    return _fonts[name]


class Composer:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        cache = Path(cfg.enrich.cache_dir)
        self.big = font("6x10", cache)
        self.small = font("4x6", cache)
        self.w, self.h = cfg.display.width, cfg.display.height

    def compose(self, events: list[Event], idle: list[dict] | None = None) -> Image.Image:
        """Live events if there are any, else the idle tiles (already rotated to fit)."""
        img = Image.new("RGB", (self.w, self.h), BLACK)
        models = [tile_model(ev, self.cfg) for ev in events] if events else list(idle or [])
        if not models:
            return img
        n = max(1, min(len(models), self.cfg.events.max_tiles))
        tile_w = self.w // n
        for i, m in enumerate(models[:n]):
            img.paste(self._tile(m, tile_w), (i * tile_w, 0))
            if i:
                ImageDraw.Draw(img).line([(i * tile_w, 2), (i * tile_w, self.h - 3)], fill=(40, 40, 40))
        return img


    def _tile(self, m: dict, w: int) -> Image.Image:
        dim = not m["live"]
        tile = Image.new("RGB", (w, self.h), BLACK)
        d = ImageDraw.Draw(tile)
        photo_w, photo_h = 64, 36
        x_text = 2
        if m.get("photo_path"):
            try:
                photo = Image.open(m["photo_path"]).convert("RGB")
                photo.thumbnail((photo_w, photo_h))
                if dim:
                    photo = photo.point(lambda v: v * 45 // 100)
                tile.paste(photo, (0, 0))
                x_text = photo_w + 3
            except OSError:
                pass
        last_line = m["stats_short"] or m["phase"]
        if dim:
            last_line = m["ago"]
        elif m.get("timer_short") and m["stats_short"]:
            last_line = f"{m['stats_short']} {m['timer_short']}"
        head = [
            (m["title"], AMBER, self.big),
            (m["subtitle"], WHITE, self.small),
            (m["detail"], WHITE, self.small),
            (m["detail2"], GREY, self.small),
        ]
        body = [(m["route"], CYAN if m["route_known"] else GREY, self.small)]
        if m["stats"]:
            body.append((m["phase"], TONE_COLORS.get(m["tone"], WHITE), self.small))
            body.append((last_line, AMBER if dim else GREY, self.small))
        else:
            body.append((last_line, AMBER if dim else TONE_COLORS.get(m["tone"], WHITE), self.small))
        y = 0
        for text, color, f in head:
            d.text((x_text, y), self._fit(text, f, w - x_text - 1), font=f, fill=_dim(color, dim))
            y += 11 if f is self.big else 7
        y = max(y, photo_h + 3)
        for text, color, f in body:
            d.text((2, y), self._fit(text, f, w - 3), font=f, fill=_dim(color, dim))
            y += 7
        return tile

    def _fit(self, text: str, f: ImageFont.ImageFont, max_w: int) -> str:
        while text and f.getlength(text) > max_w:
            text = text[:-1]
        return text


def _dim(color: tuple, dim: bool) -> tuple:
    return tuple(c * 45 // 100 for c in color) if dim else color


def idle_tiles(cfg: Config, last: Event | None, weather: dict | None, sky: dict | None) -> list[dict]:
    """The idle tile models in configured order, rotated so at most max_tiles show."""
    from board.sky import sky_tile
    from board.weather import weather_tile
    models = []
    for name in cfg.display.idle:
        if name == "last_event" and last is not None:
            models.append(tile_model(last, cfg, dim=True))
        elif name == "weather" and weather:
            models.append(weather_tile(weather, cfg))
        elif name == "sky" and sky:
            models.append(sky_tile(sky, cfg))
    n = cfg.events.max_tiles
    if len(models) <= n:
        return models
    offset = int(time.time() // max(1, cfg.display.idle_rotate_s)) % len(models)
    return [models[(offset + i) % len(models)] for i in range(n)]
