"""Load config.yaml into plain dataclasses."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field, fields
from pathlib import Path

import yaml


@dataclass
class Location:
    label: str
    lat: float
    lon: float
    # IANA time zone for the clock and "tonight" calculations, e.g.
    # America/New_York. Empty: the device showing the board uses its own.
    timezone: str = ""
    # The town and state or country the location is in ("Springfield,
    # Illinois"), for the settings pages. The move flow fills it in; an older
    # file without it is filled from the coordinates once.
    place: str = ""
    # When the network the board is on belongs to a saved place other than the
    # one it is set to (board/placewatch.py): "home" moves by itself only to
    # home_place and asks on the kiosk for the rest, "all" moves to any, "ask"
    # always asks, "off" never looks.
    auto_switch: str = "home"
    home_place: str = "Home"


@dataclass
class Airport:
    icao: str
    label: str
    lat: float
    lon: float
    name: str = ""
    # large_airport | medium_airport | small_airport | heliport (OurAirports types)
    kind: str = "medium_airport"
    # Runways whose paths cross the location, for the tile wording when the
    # exact runway cannot be worked out from geometry.
    arrival_runways: str = ""
    departure_runways: str = ""
    # The main airport: Next up lists its arrivals, the landing direction is
    # judged from its traffic, a looked-up route must touch it. Set on the
    # Where the board is page; with none flagged, the biggest airport with
    # runway crossings configured is taken.
    main: bool = False
    # Runway ends from OurAirports (setup_location.py fills these), used to
    # tell 5L from 5R by cross-track distance to the extended centreline.
    # Each: {le: "05L", he: "23R", le_lat, le_lon, he_lat, he_lon}
    runways: list[dict] = field(default_factory=list)


@dataclass
class AircraftCfg:
    source: str
    local_json_path: str
    radius_nm: float
    poll_s: float
    max_alt_ft: int | None = None     # None: no ceiling
    # Aircraft above the ceiling but within this radius get a one-line mention
    # (no tile, no photo): the cruising traffic you cannot run outside to see.
    # 0 turns the mentions off.
    high_radius_nm: float = 8
    # Heads-up: an aircraft lined up on the house and due inside the zone within
    # this many minutes gets its tile early, with a countdown, so there is time
    # to get outside. 0 turns it off.
    heads_up_min: float = 5
    # Military aircraft (Coast Guard, Air Force, Army, Navy; the feed's military
    # flag) within this radius get a tile at any altitude and lead the board.
    # 0 turns the special treatment off.
    military_radius_nm: float = 25
    # Next up also lists aircraft bound for the main airport within this
    # distance of it, when the landing direction brings arrivals over the
    # location: the live equivalent of an arrivals board. 0 turns it off.
    arrivals_watch_nm: float = 45
    # With a local ADS-B receiver listening, the public feeds are only a
    # supplement: "additive" asks them every api_supplement_s for aircraft the
    # antenna cannot hear (the arrivals watch needs them); "off" never asks
    # while the radio is up. The radio always wins for an aircraft both saw,
    # and the feeds come back at full cadence the moment the receiver is down.
    api_supplement: str = "additive"
    api_supplement_s: float = 30


@dataclass
class RailCfg:
    lines: list[dict]
    known_trains: list[dict]
    detectors: list[str] = field(default_factory=lambda: ["amtrak", "eot"])
    # End-of-train radio (the eot receiver): a packet this strong or stronger
    # means the train is at the house (tier near); weaker packets from a unit
    # that is getting louder are a heads-up (tier soon). traintap's per-burst
    # level in dB relative to its own noise floor; tune from the Receivers log.
    eot_near_db: float = 12
    amtrak_radius_nm: float = 2.5
    amtrak_poll_s: float = 30
    # Station the nearby line serves, for "next train due" (an Amtrak station code such as CYN).
    amtrak_station: str = ""
    # Heads-up: a train approaching within this many nm gets its tile early with a countdown.
    amtrak_heads_up_nm: float = 12
    # Stock photos by Amtrak route name: {Piedmont: {photo, credit, link}, ...}
    route_photos: dict = field(default_factory=dict)


@dataclass
class EventsCfg:
    linger_s: float
    cooldown_s: float
    train_hold_s: float
    max_tiles: int


DEFAULT_USER_AGENT = "LookoutBoard/0.1 (personal home display)"


def build_user_agent(user_agent: str = "", contact: str = "") -> str:
    """The User-Agent sent with every lookup: `user_agent` when the file sets
    one, else the default, with "; contact: <contact>" folded into the
    parenthesis when a contact is set. Planespotters and Wikimedia want a way
    to reach the operator and refuse made-up ones, so the default names none
    and the contact is a setting of its own."""
    base = (user_agent or "").strip() or DEFAULT_USER_AGENT
    contact = (contact or "").strip()
    if not contact or contact in base or "contact:" in base.lower():
        return base          # a hand-written User-Agent that already names a contact stands as written
    if base.endswith(")"):
        return f"{base[:-1]}; contact: {contact})"
    return f"{base} (contact: {contact})"


@dataclass
class EnrichCfg:
    cache_dir: str
    # A way to reach whoever runs this board (an email address or a web page),
    # sent in the User-Agent of every lookup. Blank: the lookups still work,
    # but planespotters may refuse photos.
    contact: str = ""
    # The whole User-Agent string, for anyone who wants to set it by hand.
    # Blank: the default, built from the contact above by build_user_agent.
    user_agent: str = ""
    aeroapi_key: str = ""
    # A looked-up route must have an endpoint within this many nm of the
    # location, or it is a stale route for a reused flight number.
    route_sanity_nm: float = 60
    # Photos are downloaded once, downscaled, served from this board, and
    # kept while in use: each use resets the clock, and photos untouched for
    # this many days are deleted. Regular visitors stay cached indefinitely.
    photo_cache_days: float = 7
    photo_max_width: int = 1280

    def __post_init__(self) -> None:
        self.user_agent = build_user_agent(self.user_agent, self.contact)


@dataclass
class BirdsCfg:
    api_key: str = ""              # https://ebird.org/api/keygen
    radius_km: float = 1           # eBird accepts whole kilometres; 1 km is about 0.6 mile
    back_days: int = 1
    poll_s: float = 600
    hold_s: float = 1800           # how long a sighting stays on the board (as filler)
    max_new_per_poll: int = 3


@dataclass
class WeatherCfg:
    units: str = "imperial"        # imperial | metric
    refresh_s: float = 600
    # Where the week ahead comes from. "auto": the National Weather Service for
    # a US location (its forecasters blend the models by hand), else Open-Meteo's
    # best match. Or name a model: nws, best_match, ecmwf_ifs025, gfs_seamless,
    # icon_seamless, gem_seamless. Current conditions and the hourly graph stay
    # on Open-Meteo whatever is chosen (with the chosen model when it is one).
    forecast: str = "auto"


@dataclass
class UpdatesCfg:
    """How the board keeps itself current from its git remote (board/updater.py)."""
    # automatic: fetch, install and restart on its own. notify: say an update
    # is waiting on the home page and install on its button. off: never fetch.
    mode: str = "automatic"
    check_min: float = 10            # minutes between checks
    branch: str = ""                 # blank: the branch this checkout tracks
    wait_for_quiet: bool = True      # hold the restart while a tile is on the screen (15 min at most)

    def __post_init__(self) -> None:
        # YAML reads a bare `off` as False and `on` as True; take them as the words.
        if self.mode is False:
            self.mode = "off"
        elif self.mode is True:
            self.mode = "automatic"
        self.mode = str(self.mode).strip().lower() or "automatic"


@dataclass
class FlightsCfg:
    """Flights followed from the kiosk or the Aircraft page (board/flights.py)."""
    # A flight that has landed keeps its tile this long (gate, baggage, how
    # early or late), then drops to a line in the bottom bar.
    landed_hold_min: float = 30
    # A flight about to leave gets its tile this many minutes before it
    # leaves the gate (the heads-up), with the departure counting down and
    # the gate. 0: the tile only from the moment it leaves the gate.
    tile_before_min: float = 30
    # The Follow-a-flight button on the kiosk. Off: flights are added only
    # on the settings pages (a board in a lobby, say).
    screen_add: bool = True


@dataclass
class DisplayCfg:
    width: int
    height: int
    # Shown on the browser tab, the tablet's home-screen icon and the admin pages.
    name: str = ""          # blank: the location's label (board_name)
    renderers: list[str] = field(default_factory=lambda: ["web"])
    web_port: int = 8080
    # The same pages over HTTPS with a self-signed certificate made on first
    # start. Phones only share their location with a secure page, so the
    # settings page's "use this device's location" needs this. 0 turns it off.
    web_tls_port: int = 8443
    # Also answer on this port, so the board's name alone reaches it
    # (http://board.local/). Ports under 1024 need a permission: the systemd
    # unit grants it (CAP_NET_BIND_SERVICE); a Mac or a plain `python -m
    # board.main` run cannot bind it, and the board says so and carries on
    # with web_port. 0: off.
    web_front_port: int = 80
    # Tiles shown between events, in order: any of last_event (the most recent
    # event, dimmed, with how long ago it passed), weather (conditions,
    # forecast, sun and moon), sky (planets, stars, constellations overhead).
    # Empty list = dark board. More tiles than fit rotate every idle_rotate_s.
    idle: list[str] = field(default_factory=lambda: ["satellites", "last_event", "forecast", "sky"])
    # The third panel of the top strip (the first two are the clock and the
    # weather): birds_day_sky_night, sky, or birds.
    panel3: str = "birds_day_sky_night"
    # The Nature panel's mix (board/nature.py): the favourite kind is never
    # squeezed out; the other kinds share at most nature_others_max of the
    # six cards (6: no cap, 0: only the favourite).
    nature_favorite: str = "birds"
    nature_others_max: int = 6
    # The language the board shows (board/lang/<tag>.json, docs/languages.md).
    language: str = "en-US"
    idle_rotate_s: float = 15
    # Show a running timer on live tiles (time since the thing entered the zone).
    live_timer: bool = True
    # With no screen connected for this many minutes, the board slows its feed
    # polling and pauses the photo and route lookups until one connects. 0: never.
    quiet_after_min: float = 30
    # Christmas Eve: Santa's route on the events panel from nightfall on the
    # 24th until sunrise on the 25th, computed locally (board/santa.py).
    santa: bool = True
    panel_cols: int = 64
    panel_rows: int = 64
    chain_length: int = 4
    brightness: int = 60


@dataclass
class Config:
    location: Location
    airports: list[Airport]
    aircraft: AircraftCfg
    rail: RailCfg
    events: EventsCfg
    enrich: EnrichCfg
    display: DisplayCfg
    weather: WeatherCfg = field(default_factory=WeatherCfg)
    birds: BirdsCfg = field(default_factory=BirdsCfg)
    updates: UpdatesCfg = field(default_factory=UpdatesCfg)
    flights: FlightsCfg = field(default_factory=FlightsCfg)
    # Extra feeds (docs/more-sources.md): {name: {enabled: bool, ...settings}}.
    sources: dict = field(default_factory=dict)
    # RTL-SDR dongles and what each listens to (board/receivers/presets.py):
    # [{device, listen, gain, ppm, name}], normalised; empty = no radios.
    receivers: list = field(default_factory=list)
    raw: dict = field(default_factory=dict, repr=False)
    path: Path | None = field(default=None, repr=False)
    mtime: float = field(default=0.0, repr=False)


AIRPORT_RANK = {"large_airport": 0, "medium_airport": 1, "small_airport": 2, "heliport": 3}



def place_name(cfg: "Config") -> str:
    """The configured town for sentences on the settings pages: the place the
    move flow found ("Springfield, Illinois"), else the location's label."""
    place = (cfg.location.place or "").strip() or (cfg.location.label or "").strip() or "here"
    return place.split(",")[0].strip() or place


def board_name(cfg: "Config") -> str:
    """The name on the tab, the icon and the settings pages: display.name
    when set, else the location's label ("Home"), else Lookout. The default
    is blank because the wordmark already says LOOKOUT."""
    return (cfg.display.name or "").strip() or (cfg.location.label or "").strip() or "Lookout"

def main_airport(cfg: "Config"):
    """The one airport the board treats as home (see Airport.main)."""
    flagged = [a for a in cfg.airports if a.main]
    if flagged:
        return flagged[0]
    cands = [a for a in cfg.airports if a.arrival_runways or a.departure_runways] or list(cfg.airports)
    return min(cands, key=lambda a: AIRPORT_RANK.get(a.kind, 2)) if cands else None


def _known(cls, d: dict, where: str) -> dict:
    """`d` with only the keys `cls` has. A key this code does not know (one
    a newer board wrote, or a typo) is logged and left out rather than
    crashing the start: the file must stay loadable across versions."""
    names = {f.name for f in fields(cls)}
    extra = sorted(k for k in d if k not in names)
    if extra:
        logging.getLogger(__name__).warning("config.yaml %s: ignoring unknown key%s %s", where, "s" if len(extra) > 1 else "", ", ".join(extra))
    return {k: v for k, v in d.items() if k in names}


def load(path: str | Path = "config.yaml") -> Config:
    path = Path(path)
    if not path.exists():
        raise SystemExit(f"{path} not found. Copy config.example.yaml to {path} and edit it.")
    raw = yaml.safe_load(path.read_text()) or {}
    return Config(
        location=Location(**_known(Location, raw["location"], "location")),
        airports=[Airport(**_known(Airport, a, "airports")) for a in raw.get("airports", [])],
        aircraft=AircraftCfg(**_known(AircraftCfg, raw["aircraft"], "aircraft")),
        rail=RailCfg(**_known(RailCfg, raw["rail"], "rail")),
        events=EventsCfg(**_known(EventsCfg, raw["events"], "events")),
        enrich=EnrichCfg(**_known(EnrichCfg, raw["enrich"], "enrich")),
        display=DisplayCfg(**_known(DisplayCfg, _normalise_display(raw["display"]), "display")),
        weather=WeatherCfg(**_known(WeatherCfg, raw.get("weather", {}), "weather")),
        birds=BirdsCfg(**_known(BirdsCfg, raw.get("birds", {}), "birds")),
        updates=UpdatesCfg(**_known(UpdatesCfg, raw.get("updates") or {}, "updates")),
        flights=FlightsCfg(**_known(FlightsCfg, raw.get("flights") or {}, "flights")),
        sources={k: dict(v or {}) for k, v in (raw.get("sources") or {}).items()},
        receivers=_normalise_receivers(raw.get("receivers")),
        raw=raw,
        path=path,
        mtime=path.stat().st_mtime,
    )


# What may fill the screen between passes: (value, label, what it does).
IDLE_CHOICES = [
    ("satellites", "Satellite passes", "The Space Station and other bright satellites get a tile from ten minutes before a visible pass until it ends. Outranks birds, never an aircraft or train."),
    ("last_event", "Last pass for ten minutes", "The most recent aircraft or train stays up for ten minutes after it passes, with how long ago; then it comes down."),
    ("forecast", "Week ahead by day", "In daylight, with nothing passing, the seven-day forecast fills the space: a card per day with the sky, high and low, and the chance of rain."),
    ("sky", "Constellations by night", "After dark, with nothing passing, drawings of the constellations overhead; beside a single tile, small ones in the side column."),
]
IDLE_TILES = tuple(v for v, _, _ in IDLE_CHOICES)
MULTI_CHOICES = {("display", "idle"): IDLE_CHOICES}
PANEL3_CHOICES = ("birds_day_sky_night", "sky", "birds")
NATURE_FAVOURITES = ("birds", "plants", "insects", "mammals", "reptiles_amphibians", "fungi", "none")
NATURE_LABELS = {"birds": "Birds", "plants": "Plants", "insects": "Insects and spiders", "mammals": "Mammals",
                 "reptiles_amphibians": "Reptiles and amphibians", "fungi": "Fungi", "none": "No favorite: newest first"}
# The language packs on disk (board/i18n.py): tags for the setting, names for its labels.
from board import i18n as _i18n  # noqa: E402  (no board.config import inside it)
from board.i18n import t  # noqa: E402
LANGUAGE_CHOICES = tuple(tag for tag, _ in _i18n.available()) or ("en-US",)
LANGUAGE_LABELS = dict(_i18n.available()) or {"en-US": "English (US)"}
FORECAST_CHOICES = ("auto", "nws", "best_match", "ecmwf_ifs025", "gfs_seamless", "icon_seamless", "gem_seamless")
# The traffic providers (board/traffic_providers, one module each): every one
# for validation, so a saved choice survives a move; the page offers only the
# ones that cover the location (DYNAMIC_CHOICES below).
from board import traffic_providers as _traffic  # noqa: E402  (imports only the stdlib and requests)
TRAFFIC_PROVIDERS = (_traffic.AUTO,) + tuple(p.id for p in _traffic.providers())
TRAFFIC_LABELS = {_traffic.AUTO: "Auto", **{p.id: p.label for p in _traffic.providers()}}
FORECAST_LABELS = {"auto": "Auto: Weather Service in the US, else Open-Meteo", "nws": "National Weather Service (US)",
                   "best_match": "Open-Meteo best match", "ecmwf_ifs025": "ECMWF (European model)", "gfs_seamless": "GFS (American model)",
                   "icon_seamless": "ICON (German model)", "gem_seamless": "GEM (Canadian model)"}
# Labels for dropdown values that are not readable as written.
UPDATE_MODES = ("automatic", "notify", "off")
UPDATE_LABELS = {"automatic": "Automatic", "notify": "Tell me first", "off": "Off"}
AUTO_SWITCH = ("home", "all", "ask", "off")
AUTO_SWITCH_LABELS = {"home": "Home switches by itself, other places ask", "all": "Any saved place switches by itself",
                      "ask": "Always ask on the screen", "off": "Never look at the network"}

SELECT_LABELS = {("display", "panel3"): {"birds_day_sky_night": "Birds by day, sky by night", "sky": "Sky all day", "birds": "Birds all day"},
                 ("location", "auto_switch"): AUTO_SWITCH_LABELS,
                 ("display", "nature_favorite"): NATURE_LABELS,
                 ("display", "language"): LANGUAGE_LABELS,
                 ("aircraft", "api_supplement"): {"additive": "Additive: fill in what the antenna cannot hear", "off": "Off: radio only while it listens"},
                 ("weather", "forecast"): FORECAST_LABELS,
                 ("sources.traffic", "provider"): TRAFFIC_LABELS,
                 ("updates", "mode"): UPDATE_LABELS}


def _normalise_receivers(entries) -> list[dict]:
    from board.receivers.presets import normalise
    return [normalise(e) for e in (entries or []) if isinstance(e, dict)]


def _normalise_display(d: dict) -> dict:
    """Accept the older string forms of display.idle as well as the list."""
    d = dict(d)
    idle = d.get("idle", ["satellites", "last_event", "forecast", "sky"])
    if d.get("panel3") not in PANEL3_CHOICES:
        d["panel3"] = "birds_day_sky_night"
    if d.get("nature_favorite") not in NATURE_FAVOURITES:
        d["nature_favorite"] = "birds"
    if d.get("language") not in LANGUAGE_CHOICES:
        d["language"] = "en-US"
    try:
        d["nature_others_max"] = min(6, max(0, int(d.get("nature_others_max", 6))))
    except (TypeError, ValueError):
        d["nature_others_max"] = 6
    if isinstance(idle, str):
        idle = [] if idle == "dark" else idle.replace("_and_", ",").split(",")
    d["idle"] = [x.strip() for x in idle if x.strip() in IDLE_TILES]
    return d


def reload_if_changed(cfg: Config) -> bool:
    """Re-read config.yaml if it changed on disk and update `cfg` in place.

    Every component holds a reference to the same Config and its section
    objects, so updating those objects' fields makes the change visible
    everywhere without a restart. Returns True when a reload happened.
    """
    if cfg.path is None:
        return False
    try:
        mtime = cfg.path.stat().st_mtime
    except OSError:
        return False
    if mtime == cfg.mtime:
        return False
    try:
        new = load(cfg.path)
    except Exception:  # a half-written or invalid file: keep running on the old values
        cfg.mtime = mtime
        return False
    for section in ("location", "aircraft", "rail", "events", "enrich", "display", "weather", "birds", "updates", "flights"):
        getattr(cfg, section).__dict__.update(getattr(new, section).__dict__)
    cfg.sources.clear(); cfg.sources.update(new.sources)
    cfg.airports[:] = new.airports
    cfg.receivers[:] = new.receivers
    cfg.raw = new.raw
    cfg.mtime = mtime
    return True


# Settings the admin pages may change at runtime: (section, key, type, label, help).
# Anything not listed (ports, panel geometry, data sources) needs a restart and
# is edited in the file by hand. Labels are plain words; the unit, range and
# preview of a row live in SETTING_UI, and ADMIN_PAGES says which page shows it.
TUNABLES = [
    ("display", "name", "text", "Board name", "Shown on the browser tab, the tablet's home-screen icon and these pages; blank uses the location's name. Re-add the icon after changing it."),
    ("location", "timezone", "timezone", "Time zone", "For the clock, forecast and tonight's sky. \"Device time zone\" lets each screen use its own."),
    ("location", "auto_switch", AUTO_SWITCH, "When the network says we are elsewhere",
     "The board recognises a saved place by the router it is behind (and the Wi-Fi name), learned when a move confirms the place. On a network that belongs to another saved place it can move there by itself or ask on the screen; on a network nobody knows it offers the device's location."),
    ("location", "home_place", "text", "Home place", "The saved place allowed to switch without asking, when the setting above says home."),
    ("aircraft", "radius_nm", float, "How far out to watch", "An aircraft within this distance of the location gets a tile."),
    ("aircraft", "max_alt_ft", "int_or_none", "Ignore aircraft above", "Aircraft higher than this are left to the high-flier mention. With no ceiling, cruising overflights get tiles too."),
    ("aircraft", "heads_up_min", float, "Warn me before an arrival", "An aircraft lined up on the location and due within this many minutes gets its tile early, with a countdown."),
    ("aircraft", "high_radius_nm", float, "Mention high fliers within", "Aircraft above the ceiling within this distance get a one-line mention instead of a tile."),
    ("aircraft", "military_radius_nm", float, "Military aircraft from this far", "Military aircraft (Coast Guard, Air Force, Army, Navy) within this distance get a tile at any altitude and go first. Off treats them like any other aircraft."),
    ("aircraft", "arrivals_watch_nm", float, "Arrivals watch", "Next up lists aircraft descending toward the main airport within this distance of it, when the landing direction brings arrivals over the location."),
    ("aircraft", "poll_s", float, "Poll interval", "How often to read positions from the radio or the public feed. The public feeds allow about 1 request per second."),
    ("aircraft", "api_supplement", ("additive", "off"), "Public feed while the radio listens", "With a local ADS-B receiver up, the radio's aircraft always win. Additive: also ask the public feed, slowly, for aircraft the antenna cannot hear. Off: no public feed calls at all while the radio is up. Either way the feed takes over the moment the receiver is down."),
    ("aircraft", "api_supplement_s", float, "Public feed supplement interval", "How often to ask the public feed while the radio is up (15 to 60 is sensible). The radio is read every poll regardless."),
    ("events", "linger_s", float, "Keep an aircraft up after it leaves", "Its tile stays this long after the aircraft leaves the radius, then comes down."),
    ("events", "cooldown_s", float, "Same aircraft again after", "An aircraft that has just had a tile cannot start another within this time, so one circling overhead is not announced over and over."),
    ("events", "train_hold_s", float, "Keep a train up after last seen", "A train's tile stays this long after the last sign of it: the last tracker position, or the last radio packet."),
    ("events", "max_tiles", int, "Tiles at once", "Passes shown side by side. With more going on than this, the tiles take turns every 5 s. A single tile leaves room for the next-up column."),
    ("display", "panel3", PANEL3_CHOICES, "Third panel of the top strip",
     "The first two panels are the clock and the weather. Birds: the latest eBird reports nearby, with pictures (needs the eBird key under Sky and nature; without reports the sky shows). Sky: planets, the Moon, satellite passes and sky events."),
    ("display", "nature_favorite", NATURE_FAVOURITES, "Favorite kind",
     "Reports of this kind are always shown, newest first. The other kinds share the cap below."),
    ("display", "nature_others_max", int, "Other kinds take at most",
     "Of the panel's 6 cards, how many the kinds other than the favorite may take between them. 0 shows only the favorite; 6 is no limit. The panel runs short rather than filling with kinds over the cap."),
    ("display", "language", LANGUAGE_CHOICES, "Language",
     "The words the board and these pages use. Packs live in board/lang; English (US) is the language the code is written in, and a pack may leave a string untranslated, which then shows in English (US). Adding a language is one JSON file (docs/languages.md)."),
    ("display", "idle", "multi:" + ",".join(IDLE_TILES), "Show between passes",
     "Nothing ticked: only the clock, weather and sky strip and the next-up column stay on."),
    ("display", "idle_rotate_s", float, "LED idle rotation", "LED panels only: when more idle tiles are set than fit, rotate them this often."),
    ("weather", "units", ("imperial", "metric"), "Units", "Fahrenheit and mph, or Celsius and km/h."),
    ("weather", "refresh_s", float, "Weather refresh", "How often to fetch the forecast."),
    ("weather", "forecast", FORECAST_CHOICES, "Week ahead from", "Who forecasts the days ahead. The National Weather Service is the official US forecast, written by people who blend the models; the others are single computer models through Open-Meteo, which disagree with each other at a cold front. Auto picks the Weather Service inside the US."),
    ("display", "live_timer", bool, "Running timer on tiles", "Counts down to the moment of closest approach, then up from it: \"overhead in 1:20\", \"passed 0:45 ago\"."),
    ("display", "quiet_after_min", float, "Go quiet when nobody is watching", "With no screen connected for this long, the board slows its feed polling to every 5 to 30 minutes and pauses the photo and route lookups; the radios and the pass log keep going. The first screen to connect wakes it at once. 0: never."),
    ("display", "santa", bool, "Santa on Christmas Eve", "From nightfall on December 24th until sunrise on the 25th, the events panel shows Santa's route around the world and when he reaches this location. Worked out here, no tracker service."),
    ("updates", "mode", UPDATE_MODES, "Updates from GitHub", "Automatic: when a new version is pushed, the board fetches it, installs it and restarts itself within about ten minutes, waiting for a quiet screen. Tell me first: the home page says an update is waiting and installs it on a button. Off: never looks."),
    ("updates", "check_min", float, "Check every", "How often to look for a new version. The check is one small request to GitHub."),
    ("updates", "wait_for_quiet", bool, "Restart only when the screen is quiet", "An installed update waits until no tile is on the screen before the board restarts, up to 15 minutes, so a pass is never cut short."),
    ("updates", "branch", "text", "Branch to follow", "Blank follows the branch this checkout was cloned from (main). Only ever moves forward, never to an unrelated branch."),
    ("display", "brightness", int, "LED brightness", "Panel brightness, 1 to 100. LED panels only."),
    ("rail", "amtrak_radius_nm", float, "Amtrak trains within", "An Amtrak train within this distance gets a tile."),
    ("rail", "amtrak_poll_s", float, "Amtrak poll interval", "How often to fetch the Amtrak tracker."),
    ("enrich", "route_sanity_nm", float, "Route sanity distance", "A looked-up route must have an endpoint within this distance, or it is a stale route for a reused flight number."),
    ("enrich", "contact", "text", "Contact for lookups", "A way to reach you (an email address or a web page), sent in the User-Agent of every lookup. planespotters.net asks for one before it serves photos; Wikimedia refuses made-up ones. Blank: the lookups say only that this is a Lookout board."),
    ("enrich", "aeroapi_key", "secret", "FlightAware AeroAPI key", "Optional, from flightaware.com/aeroapi (the Personal tier is free up to $5 a month). With it a followed flight gets its schedule, gates, delays, the expected landing, and a search by route; without it the board follows a flight number once it is in the air. Also used for routes the free database does not know."),
    ("flights", "tile_before_min", float, "Show a departing flight early", "A followed flight gets its tile this many minutes before it leaves the gate, with the departure counting down and the gate; until then it is a Next up row. 0: the tile starts when it leaves the gate."),
    ("flights", "landed_hold_min", float, "Keep a landed flight up for", "A followed flight that has landed keeps its tile this long, with the gate, the baggage claim and how early or late it was; then it drops to a line in the bottom bar for about three hours."),
    ("flights", "screen_add", bool, "Let the screen add flights", "The Follow-a-flight button at the bottom right of the kiosk. Off: flights are followed only from this page."),
    ("rail", "amtrak_heads_up_nm", float, "Warn me when a train is within", "An Amtrak train approaching within this distance gets its tile early with a countdown."),
    ("rail", "eot_near_db", float, "Freight train is here at", "End-of-train radio: a packet at or above this level (dB over the receiver's noise floor) means the train is passing now; weaker packets from a unit getting louder give a heads-up."),
    ("rail", "amtrak_station", "text", "Amtrak station code", "Nearest Amtrak station on the line, for the next train due: the three-letter code Amtrak uses, such as CYN. Blank: off."),
    ("birds", "api_key", "secret", "eBird key", "Free from ebird.org/api/keygen. Without it there are no bird sightings."),
    ("birds", "radius_km", float, "Bird reports within", "Sightings reported within this distance (eBird rounds to whole km)."),
    ("birds", "hold_s", float, "Keep a report as new for", "A sighting counts as new for this long after the board first hears of it; the Birds panel lists the newest reports from the last day."),
    ("enrich", "photo_cache_days", float, "Keep photos for", "Photos are served from this board and kept while in use; ones untouched for this long are deleted."),
]


# Settings rows for the extra feeds, registered by each source module's config
# block: ("sources.<name>", key, kind, label, help). ADMIN_PAGES places them;
# a row no page lists lands on the Advanced page under Other, so it is never
# lost. Sections written as "sources.<name>" are read and saved inside the
# sources block of config.yaml. The "enabled" rows are the on and off switches
# on the Advanced page; the main loop starts and stops a source to match.
SOURCE_TUNABLES: list[tuple] = [
    ("sources.inaturalist", "enabled", bool, "iNaturalist sightings", "Plants, insects, mammals and the rest reported on iNaturalist nearby, with the observer's photo, in the Nature panel by day."),
    ("sources.quakes", "enabled", bool, "Earthquakes", "USGS earthquakes nearby get a tile for an hour after they happen."),
    ("sources.launches", "enabled", bool, "Rocket launches", "Launches from pads within sight go into Next up, with a tile around liftoff (Launch Library)."),
    ("sources.sondes", "enabled", bool, "Weather balloons", "Radiosondes reported to SondeHub nearby get a tile when one drifts close."),
    ("sources.traffic", "enabled", bool, "Traffic incidents", "Crashes, closures and roadwork nearby get a tile, from TomTom or HERE anywhere in the world, or from a regional road feed where there is one. Needs a free key under Traffic."),
    ("sources.starlink", "enabled", bool, "Starlink trains", "Passes of a newly launched Starlink batch, listed as a train of lights (Celestrak)."),
    ("sources.ships", "enabled", bool, "Ships and boats", "Boats heard on AIS get a tile. Switched on by itself while a dongle listens for AIS, whatever this says."),
    ("sources.inaturalist", "radius_km", float, "iNaturalist reports within", "Sightings of plants, insects, mammals and the rest reported on iNaturalist within this distance join the birds in the Nature panel."),
    ("sources.inaturalist", "back_days", int, "iNaturalist days back", "How many days of iNaturalist reports to ask for; the panel shows the newest."),
    ("sources.quakes", "radius_km", float, "Earthquakes within", "USGS earthquakes within this distance get a tile for an hour after they happen."),
    ("sources.quakes", "min_mag", float, "Smallest earthquake to show", "Ignore quakes weaker than this magnitude. 2.0 is about the smallest anyone notices; 2.5 cuts the quarry blasts."),
    ("sources.launches", "max_km", float, "Launch pads within", "Rocket launches from pads within this distance go into Next up, with a tile around liftoff. A night launch shows from hundreds of km away as a moving orange point low in that direction."),
    ("sources.launches", "horizon_days", int, "Launches this far ahead", "How far ahead to list launches. Dates firmer than a month only."),
    ("sources.sondes", "radius_km", float, "Weather balloons within", "Radiosondes reported to SondeHub within this distance are watched. Weather services release a balloon twice a day from each of their sites, and the nearest one usually drifts this way on the winds aloft."),
    ("sources.sondes", "near_km", float, "Balloon tile within", "A balloon within this distance gets a tile; farther out it needs to be above 15 km and drifting this way."),
    ("sources.traffic", "provider", TRAFFIC_PROVIDERS, "Traffic incidents from", "Who reports the incidents. Auto uses a regional road feed where one covers the location and TomTom anywhere else; TomTom and HERE cover the world with a free key each."),
    ("sources.traffic", "api_key", "secret", "Traffic feed key", "A free key from the chosen provider (its help above says where). Without it there are no traffic incidents."),
    ("sources.traffic", "radius_mi", float, "Traffic incidents within", "Incidents (crashes, closures, roadwork) within this distance get a tile while the feed lists them."),
    ("sources.starlink", "max_age_days", int, "Starlink batches up to this old", "Passes of a Starlink batch launched within this many days are listed as a train of lights; the string fades as they climb. Celestrak covers 30 days at most."),
    ("sources.ships", "radius_nm", float, "Ships within", "Boats heard on AIS within this distance get a tile. A Class B transponder on a small craft carries a few miles over water, farther from a mast. Needs a receiver listening for AIS; the source switches itself on with one."),
    ("sources.ships", "hold_s", float, "Keep a ship up after last heard", "A boat's tile stays this long after its last AIS report; a Class B transponder reports every 30 s under way and every 3 min at rest."),
]


# The settings that belong to a place rather than to the board (board/places.py):
# distances from the location, the station and trains of the line that runs past
# it, the nature radii and the favourite kind, the traffic feed that covers it.
# A move away saves these with the place and a move back restores them; every
# other key stays as it is. Runway choices and the main airport ride inside the
# place's saved airports list. Sections are named as in TUNABLES ("sources.x").
PLACE_KEYS: tuple[tuple[str, str], ...] = (
    ("aircraft", "radius_nm"), ("aircraft", "max_alt_ft"), ("aircraft", "heads_up_min"),
    ("aircraft", "high_radius_nm"), ("aircraft", "military_radius_nm"), ("aircraft", "arrivals_watch_nm"),
    ("rail", "amtrak_station"), ("rail", "amtrak_radius_nm"), ("rail", "amtrak_heads_up_nm"),
    ("rail", "eot_near_db"), ("rail", "known_trains"),
    ("birds", "radius_km"),
    ("display", "nature_favorite"), ("display", "nature_others_max"),
    ("sources.inaturalist", "radius_km"),
    ("sources.quakes", "radius_km"), ("sources.quakes", "min_mag"),
    ("sources.launches", "max_km"),
    ("sources.sondes", "radius_km"), ("sources.sondes", "near_km"),
    ("sources.ships", "radius_nm"),
    ("sources.traffic", "provider"), ("sources.traffic", "api_key"), ("sources.traffic", "radius_mi"),
)
# Values that are wrong anywhere but where they were set: blanked on arrival at a new place.
MOVE_RESET: tuple[tuple[str, str, object], ...] = (("rail", "amtrak_station", ""), ("rail", "known_trains", []))


def places(cfg: "Config") -> list[dict]:
    """The saved places from the file (board/places.py), usable entries only."""
    from board import places as _places
    return _places.entries(cfg.raw or {})


# How a row is presented, keyed like SELECT_LABELS. A row with min and max
# gets a slider beside its number box (control "stepper" asks for minus and
# plus buttons instead); "unit" is the suffix on the box; "preview" names the
# admin.js formatter that says the value in words; "zero": "off" means a 0
# reads as Off; "none" is the wording of the blank state of an int_or_none;
# "default" is what a source row shows when its block in config.yaml lacks
# the key (the source's own fallback). A row with no entry gets the plain control.
SETTING_UI = {
    ("display", "name"): {"placeholder_from": ("location", "label")},
    ("updates", "check_min"): {"unit": "min", "min": 5, "max": 1440, "step": 5, "preview": "minutes_plain"},
    ("display", "quiet_after_min"): {"unit": "min", "min": 0, "max": 240, "step": 5, "preview": "minutes_plain", "zero": "off"},
    ("aircraft", "radius_nm"): {"unit": "nm", "min": 0.5, "max": 15, "step": 0.5, "preview": "distance_nm"},
    ("aircraft", "max_alt_ft"): {"unit": "ft", "min": 1000, "max": 45000, "step": 500, "preview": "altitude_ft", "none": "No ceiling"},
    ("aircraft", "heads_up_min"): {"unit": "min", "min": 0, "max": 15, "step": 1, "preview": "minutes", "zero": "off"},
    ("aircraft", "high_radius_nm"): {"unit": "nm", "min": 0, "max": 30, "step": 1, "preview": "distance_nm", "zero": "off"},
    ("aircraft", "military_radius_nm"): {"unit": "nm", "min": 0, "max": 60, "step": 5, "preview": "distance_nm", "zero": "off"},
    ("aircraft", "arrivals_watch_nm"): {"unit": "nm", "min": 0, "max": 100, "step": 5, "preview": "distance_nm", "zero": "off"},
    ("aircraft", "poll_s"): {"unit": "s", "min": 1, "max": 30, "step": 1, "preview": "seconds"},
    ("aircraft", "api_supplement_s"): {"unit": "s", "min": 10, "max": 120, "step": 5, "preview": "seconds"},
    ("events", "linger_s"): {"unit": "s", "min": 0, "max": 300, "step": 5, "preview": "seconds"},
    ("events", "cooldown_s"): {"unit": "s", "min": 0, "max": 3600, "step": 30, "preview": "seconds"},
    ("events", "train_hold_s"): {"unit": "s", "min": 30, "max": 900, "step": 30, "preview": "seconds"},
    ("events", "max_tiles"): {"min": 1, "max": 4, "control": "stepper"},
    ("flights", "landed_hold_min"): {"unit": "min", "min": 5, "max": 120, "step": 5, "preview": "minutes_plain"},
    ("flights", "tile_before_min"): {"unit": "min", "min": 0, "max": 120, "step": 5, "preview": "minutes_plain", "zero": "off"},
    ("display", "nature_others_max"): {"min": 0, "max": 6, "control": "stepper", "preview": "nature_others"},
    ("display", "idle_rotate_s"): {"unit": "s", "min": 5, "max": 60, "step": 5, "preview": "seconds"},
    ("display", "brightness"): {"unit": "%", "min": 1, "max": 100, "step": 1},
    ("weather", "refresh_s"): {"unit": "s", "min": 60, "max": 3600, "step": 60, "preview": "seconds"},
    ("rail", "amtrak_radius_nm"): {"unit": "nm", "min": 0.5, "max": 15, "step": 0.5, "preview": "distance_nm_train"},
    ("rail", "amtrak_heads_up_nm"): {"unit": "nm", "min": 0, "max": 30, "step": 1, "preview": "distance_nm_train", "zero": "off"},
    ("rail", "amtrak_poll_s"): {"unit": "s", "min": 10, "max": 120, "step": 5, "preview": "seconds"},
    ("rail", "eot_near_db"): {"unit": "dB", "min": 3, "max": 30, "step": 1, "preview": "db"},
    ("enrich", "route_sanity_nm"): {"unit": "nm", "min": 10, "max": 300, "step": 10, "preview": "distance_nm_plain"},
    ("enrich", "photo_cache_days"): {"unit": "days", "min": 1, "max": 90, "step": 1, "preview": "days"},
    ("birds", "radius_km"): {"unit": "km", "min": 1, "max": 50, "step": 1, "preview": "distance_km"},
    ("birds", "hold_s"): {"unit": "s", "min": 300, "max": 7200, "step": 300, "preview": "seconds"},
    ("sources.inaturalist", "radius_km"): {"default": 7, "unit": "km", "min": 1, "max": 50, "step": 1, "preview": "distance_km"},
    ("sources.inaturalist", "back_days"): {"default": 2, "unit": "days", "min": 1, "max": 30, "control": "stepper"},
    ("sources.quakes", "radius_km"): {"default": 300, "unit": "km", "min": 50, "max": 1000, "step": 50, "preview": "distance_km"},
    ("sources.quakes", "min_mag"): {"default": 2.0, "min": 1, "max": 6, "step": 0.5, "preview": "magnitude"},
    ("sources.launches", "max_km"): {"default": 900, "unit": "km", "min": 100, "max": 2000, "step": 50, "preview": "distance_km"},
    ("sources.launches", "horizon_days"): {"default": 7, "unit": "days", "min": 1, "max": 30, "control": "stepper"},
    ("sources.sondes", "radius_km"): {"default": 60, "unit": "km", "min": 10, "max": 300, "step": 10, "preview": "distance_km"},
    ("sources.sondes", "near_km"): {"default": 25, "unit": "km", "min": 5, "max": 100, "step": 5, "preview": "distance_km"},
    ("sources.traffic", "radius_mi"): {"default": 5, "unit": "mi", "min": 1, "max": 30, "step": 1, "preview": "distance_mi"},
    ("sources.traffic", "provider"): {"default": "auto"},
    ("sources.starlink", "max_age_days"): {"default": 10, "unit": "days", "min": 1, "max": 30, "control": "stepper"},
    ("sources.ships", "radius_nm"): {"default": 8, "unit": "nm", "min": 1, "max": 30, "step": 1, "preview": "distance_nm_boat"},
    ("sources.ships", "hold_s"): {"default": 300, "unit": "s", "min": 30, "max": 900, "step": 30, "preview": "seconds"},
}


# Help lines that name the configured town or a distance from it are worked
# out at render time from cfg.location, never written down for one place:
# (section, key) -> a function of the Config returning the help sentence(s).
# The static help in the rows above is the wording for a board whose location
# is unknown; the settings page asks help_text() for the live one.
def _launches_help(cfg: "Config") -> str:
    from board.sources.launches import nearby_pads_sentence
    return ("Rocket launches from pads within this distance go into Next up, with a tile around liftoff. "
            + nearby_pads_sentence(cfg))


def _sondes_help(cfg: "Config") -> str:
    from board.sources.sondes import nearest_launch_site_sentence
    return ("Radiosondes reported to SondeHub within this distance are watched. "
            + nearest_launch_site_sentence(cfg))


def _traffic_help(cfg: "Config") -> str:
    loc = cfg.location
    offered = _traffic.offered(loc.lat, loc.lon)
    auto = _traffic.auto(loc.lat, loc.lon)
    return (t("Who reports the incidents. Auto picks {name} for this location.", name=auto.name) + " "
            + " ".join(t(p.help) for p in offered))


def _traffic_choices(cfg: "Config") -> tuple[tuple, dict]:
    """The provider choices for this location: Auto, the worldwide feeds, and
    the regional ones that cover the point."""
    loc = cfg.location
    offered = _traffic.offered(loc.lat, loc.lon)
    auto = _traffic.auto(loc.lat, loc.lon)
    labels = {_traffic.AUTO: t("Auto: {name} here", name=auto.name)}
    labels.update({p.id: t(p.label) for p in offered})
    return (_traffic.AUTO,) + tuple(p.id for p in offered), labels


DYNAMIC_HELP = {
    ("sources.launches", "max_km"): _launches_help,
    ("sources.sondes", "radius_km"): _sondes_help,
    ("sources.traffic", "provider"): _traffic_help,
}
# Rows whose choices depend on the board (the traffic providers that cover
# the location): (section, key) -> a function of the Config returning
# (choices, labels). Validation still uses the row's full static tuple.
DYNAMIC_CHOICES = {
    ("sources.traffic", "provider"): _traffic_choices,
}


def help_text(cfg: "Config", section: str, key: str, default: str = "") -> str:
    """A row's help for this board: the live sentence from DYNAMIC_HELP when
    the row has one (and it can be worked out), else the static wording."""
    fn = DYNAMIC_HELP.get((section, key))
    if fn is None:
        return default
    try:
        return fn(cfg) or default
    except Exception:          # a missing cache file or an odd location must never break a settings page
        return default


def cfg_get(cfg: "Config", section: str, key: str):
    """A tunable's current value; sections may be dotted ("sources.quakes").
    A source key the file does not have reads as the source's own default."""
    if section.startswith("sources."):
        value = (cfg.sources.get(section[8:]) or {}).get(key)
        return SETTING_UI.get((section, key), {}).get("default") if value is None else value
    return getattr(getattr(cfg, section), key)


# The settings pages: (id, title, icon, blurb, basic rows, advanced rows), one
# page per thing a person sees on the board. Basic rows are the ones changed in
# the first week; advanced ones sit in a closed group at the foot of the page.
# A ("#", "Heading") entry starts a named group within the basic rows. The
# Advanced page's basic rows are the source switches; anything no page lists
# joins it under Other. The home page, the receivers table, the move form and
# the test buttons are rendered by board/render/admin.py around these.
ADMIN_PAGES = [
    ("screen", "Screen", "screen", "What the board shows, and what fills it between passes.",
     [("display", "name"), ("display", "language"), ("display", "panel3"), ("display", "idle"), ("events", "max_tiles"), ("display", "live_timer"), ("display", "quiet_after_min"), ("display", "santa")],
     [("display", "brightness"), ("display", "idle_rotate_s")]),
    ("aircraft", "Aircraft", "aircraft", "Which aircraft get a tile, and how early; the flights you follow.",
     [("aircraft", "radius_nm"), ("aircraft", "max_alt_ft"), ("aircraft", "heads_up_min"), ("aircraft", "military_radius_nm"),
      ("#", "Flights you follow"), ("flights", "tile_before_min"), ("flights", "landed_hold_min"), ("flights", "screen_add")],
     [("aircraft", "high_radius_nm"), ("aircraft", "arrivals_watch_nm"), ("events", "linger_s"), ("events", "cooldown_s"),
      ("aircraft", "poll_s"), ("aircraft", "api_supplement"), ("aircraft", "api_supplement_s")]),
    ("trains", "Trains", "trains", "Amtrak from the public tracker, freight from the end-of-train radio.",
     [("rail", "amtrak_station"), ("rail", "amtrak_radius_nm"), ("rail", "amtrak_heads_up_nm")],
     [("rail", "amtrak_poll_s"), ("rail", "eot_near_db"), ("events", "train_hold_s")]),
    ("ships", "Ships", "ships", "Boats heard on AIS: how far out they get a tile and how long it stays.",
     [("sources.ships", "radius_nm"), ("sources.ships", "hold_s")],
     []),
    ("traffic", "Traffic", "traffic", "Crashes, closures and roadwork on nearby roads get a tile while the feed lists them.",
     [("sources.traffic", "provider"), ("sources.traffic", "api_key"), ("sources.traffic", "radius_mi")],
     []),
    ("radios", "Radios", "radios", "The dongles plugged into this computer and what each one listens to.",
     [],
     []),
    ("weather", "Weather", "weather", "Units, who forecasts the week ahead, and the weather balloons drifting over.",
     [("weather", "units"), ("weather", "forecast"), ("#", "Weather balloons"), ("sources.sondes", "radius_km"), ("sources.sondes", "near_km")],
     [("weather", "refresh_s")]),
    ("space", "Space", "space", "Satellite passes, Starlink trains and rocket launches within reach.",
     [("sources.launches", "max_km"), ("sources.starlink", "max_age_days")],
     [("sources.launches", "horizon_days")]),
    ("nature", "Nature", "nature", "Birds and wildlife reported nearby, and earthquakes you might have felt.",
     [("#", "What the panel shows"), ("display", "nature_favorite"), ("display", "nature_others_max"),
      ("#", "Reports"), ("birds", "api_key"), ("birds", "radius_km"), ("sources.inaturalist", "radius_km"),
      ("#", "Earthquakes"), ("sources.quakes", "radius_km"), ("sources.quakes", "min_mag")],
     [("birds", "hold_s"), ("sources.inaturalist", "back_days")]),
    ("location", "Where the board is", "location", "The place, its time zone, and the airports and rail lines found around it.",
     [("location", "timezone"), ("location", "auto_switch"), ("location", "home_place")],
     []),
    ("lookups", "Lookups and photos", "lookups", "The keys the board uses to look things up, who the lookups say they are from, and how long it keeps pictures.",
     [("enrich", "contact"), ("enrich", "aeroapi_key"), ("enrich", "photo_cache_days")],
     [("enrich", "route_sanity_nm")]),
    ("advanced", "Advanced", "advanced", "Test the screen, switch extra feeds on and off, and what is still edited by hand.",
     [("#", "Extra feeds"), ("sources.inaturalist", "enabled"), ("sources.quakes", "enabled"), ("sources.launches", "enabled"),
      ("sources.sondes", "enabled"), ("sources.traffic", "enabled"), ("sources.starlink", "enabled"), ("sources.ships", "enabled"),
      ("#", "Updates"), ("updates", "mode"), ("updates", "check_min"), ("updates", "wait_for_quiet")],
     [("updates", "branch")]),
]


def save_settings(cfg: Config, values: dict[tuple[str, str], object]) -> None:
    """Write changed tunables into config.yaml, keeping comments and order."""
    from ruamel.yaml import YAML
    yaml_rt = YAML()
    yaml_rt.preserve_quotes = True
    yaml_rt.indent(mapping=2, sequence=4, offset=2)      # match the example file's layout
    yaml_rt.width = 200                                   # keep the one-line runway maps on one line
    doc = yaml_rt.load(cfg.path.read_text())
    for (section, key), value in values.items():
        if isinstance(value, float) and value.is_integer():
            value = int(value)                            # 3.0 -> 3, as a human would write it
        if section.startswith("sources."):
            doc.setdefault("sources", {}).setdefault(section[8:], {})[key] = value
        else:
            doc.setdefault(section, {})[key] = value
    tmp = cfg.path.with_suffix(".yaml.tmp")
    with open(tmp, "w") as fp:
        yaml_rt.dump(doc, fp)
    tmp.replace(cfg.path)


def save_receivers(cfg: Config, entries: list[dict]) -> None:
    """Write the receivers list into config.yaml, keeping the rest of the file
    as it is. `entries` are normalised dicts; keys at their defaults are left
    out so the file reads the way a person would write it."""
    from ruamel.yaml import YAML
    from board.receivers.presets import normalise
    yaml_rt = YAML()
    yaml_rt.preserve_quotes = True
    yaml_rt.indent(mapping=2, sequence=4, offset=2)
    yaml_rt.width = 200
    doc = yaml_rt.load(cfg.path.read_text())
    out = []
    for e in entries:
        e = normalise(e)
        row = {"device": e["device"], "listen": e["listen"]}
        if e["gain"] != "auto":
            row["gain"] = e["gain"]
        if e["ppm"]:
            row["ppm"] = e["ppm"]
        if e["name"]:
            row["name"] = e["name"]
        out.append(row)
    doc["receivers"] = out
    tmp = cfg.path.with_suffix(".yaml.tmp")
    with open(tmp, "w") as fp:
        yaml_rt.dump(doc, fp)
    tmp.replace(cfg.path)
