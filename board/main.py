"""Main loop: poll sources, update the tracker, enrich new events, render."""

from __future__ import annotations

import argparse
import logging
import signal
import time

from board import config as cfgmod
from board import i18n
from board.enrich import Enricher
from board.flights import FlightFollower
from board.frame import idle_tiles, tile_model
from board.nature import pick as pick_nature
from board.receivers import ReceiverManager
from board.sky import SkySource
from board.sources.adsb import AircraftSource
from board.sources.birds import BirdDetector
from board.sources.rail import AmtrakDetector, make_detectors
from board.state import BoardState
from board.tracker import Tracker
from board.weather import WeatherSource


def build_renderers(cfg, state: BoardState) -> list:
    names = cfg.display.renderers or [cfg.display.renderer]
    out = []
    for name in names:
        if name == "web":
            from board.render.web import WebRenderer
            out.append(WebRenderer(cfg, state))
        elif name == "matrix":
            from board.render.matrix import MatrixRenderer
            out.append(MatrixRenderer(cfg))
        elif name == "console":
            from board.render.console import ConsoleRenderer
            out.append(ConsoleRenderer(cfg))
        else:
            raise SystemExit(f"unknown renderer {name!r}")
    return out


# Extra feeds (docs/more-sources.md): name -> (module, class). A source runs
# when config.yaml has `sources: <name>: enabled: true`.
SOURCES = {
    "inaturalist": ("board.sources.inaturalist", "INaturalistSource"),
    "quakes": ("board.sources.quakes", "QuakeSource"),
    "launches": ("board.sources.launches", "LaunchSource"),
    "sondes": ("board.sources.sondes", "SondeSource"),
    "lightning": ("board.sources.lightning", "LightningSource"),
    "traffic": ("board.sources.traffic", "TrafficSource"),
    "starlink": ("board.sources.starlink", "StarlinkSource"),
    "ships": ("board.sources.ships", "ShipSource"),
}
# Sources that come on by themselves when a receiver listens for their band.
RECEIVER_SOURCES = {"ships": "ais"}


def source_enabled(cfg, name: str) -> bool:
    """On when its block in config.yaml says so, or when a receiver listens for
    its band (ships with an AIS dongle), whatever the switch says."""
    listening = {r["listen"] for r in getattr(cfg, "receivers", [])}
    return bool((cfg.sources.get(name) or {}).get("enabled")) or RECEIVER_SOURCES.get(name) in listening


def build_sources(cfg, log, have=(), receivers=None) -> dict:
    """The enabled extra sources not already in `have` (a reload may switch one on)."""
    out = {}
    for name, (mod, cls) in SOURCES.items():
        if name in have or not source_enabled(cfg, name):
            continue
        try:
            import importlib
            klass = getattr(importlib.import_module(mod), cls)
            out[name] = klass(cfg, receivers=receivers) if name in RECEIVER_SOURCES else klass(cfg)
        except Exception as e:          # not written yet, or broken: the board still runs
            log.warning("source %s unavailable: %s", name, e)
    return out


def poll_sources(sources: dict, log) -> dict:
    """Every source's output merged: {"tiles": [...], "upcoming": [...], "nature": [...]}."""
    merged = {"tiles": [], "upcoming": [], "nature": []}
    for name, src in sources.items():
        try:
            out = src.poll() or {}
        except Exception as e:
            log.warning("source %s failed: %s", name, e)
            continue
        for k in merged:
            merged[k] += list(out.get(k) or [])
    return merged


def _log_to_file(cfg) -> None:
    """Keep the board's own log under the cache directory as well as on
    stderr: three files of 5 MB, so a freeze or a reboot leaves a record of
    what the board was doing (a log in /tmp did not survive one)."""
    import logging.handlers
    from pathlib import Path
    d = Path(cfg.enrich.cache_dir)
    d.mkdir(parents=True, exist_ok=True)
    h = logging.handlers.RotatingFileHandler(d / "board.log", maxBytes=5 * 1024 * 1024, backupCount=3)
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    h.setLevel(logging.INFO)
    logging.getLogger().addHandler(h)


def log_resources(receivers, log) -> None:
    """One line on what the board and its decoders weigh: resident memory and
    CPU per process, and the machine's load, so a slow leak or a runaway
    decoder shows in the log before it becomes a frozen computer."""
    import os
    import subprocess
    pids = {"board": os.getpid(), **receivers.pids()}
    try:
        out = subprocess.run(["ps", "-o", "pid=,rss=,pcpu=", "-p", ",".join(str(p) for p in pids.values())],
                             capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return
    by_pid = {}
    for line in out.splitlines():
        parts = line.split()
        if len(parts) == 3:
            by_pid[int(parts[0])] = (int(parts[1]) // 1024, float(parts[2]))
    parts = [f"{name} {by_pid[pid][0]} MB {by_pid[pid][1]:.0f}%cpu" for name, pid in pids.items() if pid in by_pid]
    try:
        load = os.getloadavg()[0]
    except OSError:
        load = 0.0
    log.info("resources: %s; load %.1f", "; ".join(parts) or "board only", load)


def map_features(cfg) -> dict:
    """The fixed things the sheet's plan map draws: the location and the
    runways of the airports around it. Small, and the stream only resends it
    when it changes (a move)."""
    runways = []
    main = cfgmod.main_airport(cfg)
    for ap in sorted(cfg.airports, key=lambda a: a is not main):        # the main airport's runways first: the map labels it
        for rw in getattr(ap, "runways", None) or []:
            if rw.get("le_lat") is None:
                continue
            runways.append({"ap": ap.label or ap.icao, "name": f"{rw.get('le', '')}/{rw.get('he', '')}",
                            "a": [rw["le_lat"], rw["le_lon"]], "b": [rw["he_lat"], rw["he_lon"]]})
    return {"home": [cfg.location.lat, cfg.location.lon], "label": cfg.location.label, "runways": runways}


def _attach_details(env: dict, cfg, enricher=None) -> None:
    """Rows of everything known, for the screen's tap-for-detail sheet, on each
    thing a viewer can tap. Cached source dicts are copied, never mutated."""
    from board import details as D
    env["details"] = {"weather": D.weather_details(env.get("weather"), cfg),
                      "sun": D.sun_details(env.get("sun"), env.get("weather")),
                      "moon": D.moon_details(env.get("sun"), env.get("weather"))}
    s = env.get("sky")
    if s:
        s = dict(s)
        s["planets"] = [dict(p, details=D.planet_details(p, s)) for p in s.get("planets") or []]
        s["overhead_images"] = [dict(c, details=D.constellation_details(c, s)) for c in s.get("overhead_images") or []]
        env["sky"] = s
    sats = env.get("satellites")
    if sats:
        env["satellites"] = dict(sats, **{part: [dict(n, details=D.satellite_details(n)) for n in sats.get(part) or []] for part in ("live", "next")})
    if env.get("sky_events"):
        env["sky_events"] = [dict(x, details=D.sky_event_details(x)) for x in env["sky_events"]]
    nu = env.get("next_up") or {}
    photo = lambda a: enricher.sighting_photo(a) if enricher else {}
    train_photo = lambda t: enricher.route_photo(" ".join((t.get("symbol") or "").split(" ")[:-1])) if enricher else {}
    env["next_up"] = {"aircraft": [dict(a, details=D.nextup_aircraft_details(a), **photo(a)) for a in nu.get("aircraft") or []],
                      "trains": [dict(t, details=D.nextup_train_details(t), **train_photo(t)) for t in nu.get("trains") or []]}


def main() -> None:
    ap = argparse.ArgumentParser(description="Lookout board")
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--once", action="store_true", help="one poll, print, exit")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("urllib3").setLevel(logging.WARNING)

    cfg = cfgmod.load(args.config)
    log = logging.getLogger("board")
    i18n.activate(cfg.display.language)
    _log_to_file(cfg)
    state = BoardState()
    renderers = build_renderers(cfg, state)
    # The radios: one decoder process per configured dongle, supervised from
    # the loop (board/receivers). A one-shot run starts none of them.
    receivers = ReceiverManager(cfg, enabled=not args.once)
    state.receivers = receivers
    # Updates from the git remote (board/updater.py): a thread that fetches on
    # a cadence and, in automatic mode, installs and asks for a restart below.
    from board.updater import Updater
    updater = Updater(cfg, state)
    state.updater = updater
    if not args.once:
        updater.start()

    def _save_gain(device: str, gain: str) -> None:
        entries = [dict(e, gain=gain) if e["device"] == device else e for e in cfg.receivers]
        cfgmod.save_receivers(cfg, entries)
        cfgmod.reload_if_changed(cfg)
    receivers.on_best = _save_gain
    aircraft = AircraftSource(cfg, receivers)
    detectors = make_detectors(cfg, receivers)
    tracker = Tracker(cfg)
    enricher = Enricher(cfg)
    # Flights followed from the kiosk or the Aircraft page (board/flights.py):
    # a tile while they fly, a Next up row before, a line in the bar after.
    flights = FlightFollower(cfg, enricher)
    state.flights = flights
    # Recognise a saved place by its network and switch or ask (board/placewatch.py).
    from board.placewatch import PlaceWatch
    state.placewatch = PlaceWatch(cfg, state, log)
    weather = WeatherSource(cfg)
    sky = SkySource(cfg)
    birds = BirdDetector(cfg)
    sources = build_sources(cfg, log, receivers=receivers)
    state.sources = sources
    if sources:
        log.info("extra sources: %s", ", ".join(sources))
    extras = {}
    for name, mod, cls in (("sun", "board.sun", "SunSource"), ("satellites", "board.satellites", "SatelliteSource"),
                           ("sky_events", "board.skyevents", "SkyEventsSource"), ("santa", "board.santa", "SantaSource")):
        try:
            import importlib
            m = importlib.import_module(mod)
            extras[name] = getattr(m, cls)(cfg)
        except Exception as e:          # module not present yet, or broken: the board still runs
            log.warning("%s source unavailable: %s", name, e)
    log.info("watching %s (%.4f, %.4f): aircraft within %.1f nm below %s ft; rail %s; idle %s",
             cfg.location.label, cfg.location.lat, cfg.location.lon,
             cfg.aircraft.radius_nm, cfg.aircraft.max_alt_ft,
             ", ".join(l["name"] for l in cfg.rail.lines) or "none",
             ", ".join(cfg.display.idle) or "dark")

    upcoming: dict[str, dict] = {}
    nature: dict[str, dict] = {}
    # A stop from systemd or the terminal must take the decoder processes
    # down with the board: turn the signal into a normal exit so the finally
    # block below runs.
    def _stop(signum, frame):
        raise SystemExit(0)
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    try:
        _loop(args, cfg, log, state, renderers, receivers, aircraft, detectors, tracker, enricher,
              weather, sky, birds, sources, extras, upcoming, nature, flights)
    finally:
        receivers.shutdown()


def _restart_now(cfg, state, visible, log) -> bool:
    """An installed update restarts the board when the screen is quiet (no
    tile up), or after fifteen minutes of waiting, or at once when
    updates.wait_for_quiet is off."""
    from board.updater import QUIET_WAIT_S
    waited = time.time() - state.restart_requested_at
    if visible and getattr(cfg.updates, "wait_for_quiet", True) and waited < QUIET_WAIT_S:
        return False
    why = ("screen quiet" if not visible else "asked not to wait" if not state.restart_requested_at
           else "waited long enough" if waited >= QUIET_WAIT_S else "not waiting for the screen")
    log.info("restarting for %s (%s)", state.restart_requested, why)
    return True


def _loop(args, cfg, log, state, renderers, receivers, aircraft, detectors, tracker, enricher,
          weather, sky, birds, sources, extras, upcoming, nature, flights) -> None:
    next_resources = 0.0
    # Quiet mode: nobody watching for display.quiet_after_min, so the feeds
    # that cost network calls slow down and the lookups wait for a screen.
    quiet_since = 0.0
    slow_positions_next = 0.0       # Amtrak (the aircraft source paces itself through its quiet flag)
    slow_others_next = 0.0          # birds, the extra sources, the weather
    w = None
    state.always_watched = "matrix" in (cfg.display.renderers or [cfg.display.renderer])
    # Wall clock against the monotonic clock: a jump means the system clock was
    # stepped, which a Pi with no battery clock does once NTP reaches it after a
    # boot. Logged so a run of odd timestamps has its explanation in the log.
    drift = time.time() - time.monotonic()
    while True:
        step = (time.time() - time.monotonic()) - drift
        if abs(step) > 5:
            log.warning("the system clock stepped %+.0f s (NTP catching up after a boot?); screens re-anchor on the next push", step)
            drift += step
        if cfgmod.reload_if_changed(cfg):
            i18n.activate(cfg.display.language)
            log.info("config reloaded: radius %.1f nm, ceiling %s ft, idle %s, receivers %s",
                     cfg.aircraft.radius_nm, cfg.aircraft.max_alt_ft, cfg.display.idle,
                     ", ".join(f"{r['device']}:{r['listen']}" for r in cfg.receivers) or "none")
        # The extra sources follow the config every pass, not only when this
        # loop saw the file change: a save from the settings pages reloads the
        # config in the web thread, so the test above says nothing then. A
        # source switched on starts; one switched off is dropped (its tiles age
        # out on their own), and the same dict serves /simulate, so that goes too.
        wanted = {name for name in SOURCES if source_enabled(cfg, name)}
        if wanted != set(sources):
            added = build_sources(cfg, log, have=sources.keys(), receivers=receivers)
            if added:
                sources.update(added)
                log.info("extra sources switched on: %s", ", ".join(added))
            dropped = [name for name in sources if name not in wanted]
            for name in dropped:
                sources.pop(name)
            if dropped:
                log.info("extra sources switched off: %s", ", ".join(dropped))
        receivers.tick()
        if time.time() >= next_resources:
            next_resources = time.time() + 300
            log_resources(receivers, log)
        now = time.time()
        viewers = state.viewer_count()
        quiet_after = float(cfg.display.quiet_after_min or 0) * 60
        if quiet_since and (viewers or not quiet_after):
            log.info("watching again after %d min quiet: feeds back to normal, lookups resumed", (now - quiet_since) // 60)
            quiet_since = 0.0
            slow_positions_next = slow_others_next = 0.0
            aircraft.quiet = False
            for ev in list(tracker.active.values()) + ([tracker.last] if tracker.last else []):
                if not ev.enriched:
                    enricher.enrich(ev)
        elif not quiet_since and quiet_after and not viewers and now - state.last_viewer_at >= quiet_after:
            quiet_since = now
            aircraft.quiet = True
            log.info("quiet: nobody watching for %d min; feeds slowed, lookups paused, radios and the pass log as before", quiet_after // 60)
        quiet = bool(quiet_since)
        do_positions = not quiet or now >= slow_positions_next
        do_others = not quiet or now >= slow_others_next
        if quiet and do_positions:
            slow_positions_next = now + 300
        if quiet and do_others:
            slow_others_next = now + 1800
        if state.placewatch is not None:
            state.placewatch.tick(now)
        sightings = aircraft.fetch()
        sim_aircraft, sim_trains, sim_birds = state.take_simulations()
        sightings += sim_aircraft
        if args.verbose:
            for a in sorted(sightings, key=lambda x: x["dst"])[:3]:
                log.debug("seen %s %s alt=%s dst=%.1f dir=%.0f", a["hex"], a.get("flight"),
                          a.get("alt_baro"), a["dst"], a["dir"])
        tracker.note_flow(sightings)
        for ev in tracker.update_aircraft(sightings):
            log.info("aircraft %s: %s %s", "entered zone" if ev.tier == "near" else "high overhead", ev.key, ev.data.get("flight"))
        detections = [d for det in detectors if do_positions or not isinstance(det, AmtrakDetector) for d in det.poll()] + sim_trains
        for det in detections:
            ev, started = tracker.add_train(det)
            if started:
                log.info("train detected: %s", det)
        for det in (birds.poll() if do_others else []) + sim_birds:
            ev, started = tracker.add_bird(det)
            if started:
                log.info("bird reported nearby: %s at %s", det.get("name"), det.get("where"))
        more = poll_sources(sources, log) if do_others else {"tiles": [], "upcoming": [], "nature": []}
        # The followed flights: their tiles and rows join the extra sources'; a
        # flight unfollowed or past its landed hold leaves the screen at once.
        # Quiet (nobody watching) stretches the follower's own cadences.
        flights.quiet = quiet
        followed = flights.poll()
        for key in followed["gone"]:
            tracker.active.pop(key, None)
            upcoming.pop(key, None)
        tracker.suppress_hex = flights.suppress_hex()
        for det in more["tiles"] + followed["tiles"] + state.take_generic_simulations():
            ev, started = tracker.add_generic(det)
            if started:
                log.info("%s: %s", det.get("kind"), det.get("title"))
        # Timed things and sightings from the extra sources, kept until the
        # source reports them again or they age out (an hour after their time).
        now_ts = time.time()
        upcoming.update({u["key"]: u for u in more["upcoming"] + followed["upcoming"] if u.get("key")})
        for k in [k for k, u in upcoming.items() if (u.get("end_epoch") or (u.get("at_epoch") or 0) + 600) < now_ts - 3600]:
            upcoming.pop(k)
        nature.update({n["key"]: n for n in more["nature"] if n.get("key")})
        for k in [k for k, n in nature.items() if (n.get("obs_ts") or now_ts) < now_ts - 2 * 86400]:
            nature.pop(k)
        for ev in tracker.expire():
            log.info("%s event ended: %s", ev.kind, ev.key)
        if not quiet:                       # quiet: the lookups wait for a screen (they run on waking)
            for ev in tracker.active.values():
                if not ev.enriched:
                    enricher.enrich(ev)
        enricher.purge()
        visible = tracker.visible()
        # Idle content is only fetched when it could be shown; weather and sky
        # cache themselves, so this is cheap.
        if do_others or w is None:
            w = weather.get()
        s = sky.get()                          # computed here, no network: every pass
        idle = idle_tiles(cfg, tracker.last, w, s) if cfg.display.idle else []
        # The screen's always-on environment panel: raw weather and sky data
        # plus the last event; the browser lays it out and keeps its own clock.
        amtrak = next((d for d in detectors if isinstance(d, AmtrakDetector)), None)
        sats = extras["satellites"].get() if "satellites" in extras else None
        if sats:
            # Spacecraft pictures bundled in board/static/satellites, by name.
            from pathlib import Path as _P
            sats = dict(sats)
            for part in ("live", "next"):
                items = []
                for it in sats.get(part) or []:
                    slug = "".join(c if c.isalnum() else "-" for c in it["name"].lower())
                    f = _P(__file__).parent / "static" / "satellites" / f"{slug}.jpg"
                    items.append(dict(it, image=f"/static/satellites/{slug}.jpg" if f.is_file() else None))
                sats[part] = items
        env = {"weather": w, "sky": s,
               "sun": extras["sun"].get() if "sun" in extras else None,
               "satellites": sats,
               "flow": tracker.flow(),
               "sky_events": extras["sky_events"].get() if "sky_events" in extras else None,
               "next_up": {"aircraft": tracker.next_up(sightings),
                           "trains": amtrak.upcoming(cfg.rail.amtrak_station) if amtrak else []},
               "last": tile_model(tracker.last, cfg, dim=True) if tracker.last else None,
               "units": cfg.weather.units, "timezone": cfg.location.timezone or None,
               "idle": list(cfg.display.idle), "panel3": cfg.display.panel3,
               "upcoming": sorted(upcoming.values(), key=lambda u: u.get("at_epoch") or 0),
               # The Nature panel: bird reports and the extra sources' sightings,
               # mixed by the favourite kind and the cap on the rest (board/nature.py).
               "nature": pick_nature([tile_model(e, cfg) for e in tracker.birds()] + list(nature.values()),
                                     cfg.display.nature_favorite, cfg.display.nature_others_max) if cfg.display.panel3 != "sky" else [],
               "receivers": dict(receivers.status(), compare=aircraft.comparison()),
               "map": map_features(cfg),
               "santa": extras["santa"].get() if "santa" in extras else None,
               "lang": i18n.active(),               # the language pack, for the kiosk's own t()
               "notice": state.notice_now(now),    # the place watch's offer, a bar with buttons on the kiosk
               "tls_port": cfg.display.web_tls_port or 0,
               # The followed flights: the list for the dialog and the settings
               # page, the bottom-bar lines, and whether the screen may add one.
               "flights": dict(flights.summary(), lines=followed["lines"]),
               "sources": sorted(sources),
               "quiet": {"since": quiet_since} if quiet_since else None,
               "viewers": viewers}
        env["mentions"] = [tile_model(e, cfg) for e in tracker.mentions()]
        _attach_details(env, cfg, enricher)
        for r in renderers:
            r.render(visible, idle)
            if hasattr(r, "publish"):
                r.publish(sightings, list(tracker.active.values()), visible, idle, env)
        if args.once:
            break
        if state.restart_requested and _restart_now(cfg, state, visible, log):
            raise SystemExit(0)            # the finally in main() stops the decoders; systemd or launchd starts the new code
        time.sleep(cfg.aircraft.poll_s)


if __name__ == "__main__":
    main()
