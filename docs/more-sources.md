# More sources: one contract for everything else a house can "see"

Decided 2026-12-20. Beyond aircraft, trains, birds and the sky, the board
takes in other feeds (iNaturalist, rocket launches, weather balloons,
earthquakes, lightning, traffic incidents, Starlink trains, and later APRS and
drone Remote ID from the Pi). Each is one module under `board/sources/` that
plugs into a shared contract; the tracker, the detail sheet and the screen
know nothing about the individual feeds.

## A source module

`board/sources/<name>.py` defines one class, `<Name>Source(cfg)`, with a
`poll() -> dict` method called every board loop (about every 3 s). The source
throttles itself (keep `self._next` and return `{}` until it is due); it must
never block the loop for long (HTTP timeouts of 15 to 20 s, one request per
poll) and must never raise out of `poll()`: catch, log a warning, return `{}`.
Settings come from `cfg.sources.get("<name>", {})`, a plain dict from the
`sources:` block of config.yaml; read defaults with `.get(key, default)`. A
source is on when its block exists with `enabled: true`.

`poll()` returns any of three lists:

### `tiles`: things worth a tile now (go through the tracker)

A list of detections. Each becomes an event via `tracker.add_generic()`,
keyed by `kind` + `key`, held `hold_s` after the last poll that reported it,
and rendered by `tile_model()` straight from these fields:

```python
{"kind": "quake",            # short lower-case word; also the CSS class and the sheet's kind
 "key": "us7000abcd",        # stable per thing
 "hold_s": 900,              # stays this long after it was last reported
 "priority": 0,              # 0 = leads like military; 1 = equal with aircraft and trains (default)
 "title": "Magnitude 3.4 earthquake", "subtitle": "12 mi NW, near Durham",
 "detail": "6 km deep", "detail2": "4:12pm",
 "route": "", "phase": "Felt here a minute ago", "tone": "arrival",   # tone: arrival | departure | info | warning
 "stats": "", "dst": 12.0,  # dst in nm, used to order equal-priority tiles
 "photo": "/static/sources/quake.jpg" or "https://...", "photo_credit": "USGS", "photo_link": "https://...",
 "timer_mode": "age",        # age | eta | None ; with timer_epoch (unix seconds)
 "timer_epoch": 1797800000,
 "details": [["Magnitude", "3.4"], ["Depth", "6 km"], ...]}   # the tap-for-detail rows, see board/details.py
```

Remote photos are cached through the enricher like every other picture; put
bundled stock pictures under `board/static/sources/` and reference them by
URL path.

### `upcoming`: timed things (into Next up and the bottom strip)

```python
{"kind": "launch", "key": "ll2-1234",
 "title": "Antares from Wallops", "sub": "look NE, low, 3 min after liftoff",
 "at_epoch": 1797810000, "end_epoch": 1797810600,     # "now" between the two
 "icon": "rocket",            # an ICON name in kiosk.html: rocket | balloon | quake | bolt | car | leaf | sat | meteor
 "image": "/static/sources/antares.jpg" or None,
 "strip": True,               # also show in the bottom strip when two tiles cover the column (default False)
 "details": [["Rocket", "Antares 330"], ...]}
```

The screen sorts these with the aircraft, trains, passes, sun and moon it
already lists, counts down from `at_epoch`, and drops them once `end_epoch`
(or `at_epoch` + 10 min) has passed.

### `nature`: recent sightings nearby (into the Birds panel by day)

Same shape as a bird card. The server merges them with the bird reports by
observation time (`board/nature.py`: the favorite kind set on the Nature
page is always shown, the other kinds share a cap on the six cards) and the
panel calls itself "Nature nearby" when anything other than birds is present:

```python
{"kind": "plant", "key": "inat-123456", "title": "Eastern Redbud", "subtitle": "Cercis canadensis",
 "phase": "Seen today 10:40am, 1.3 mi N", "where": "Bond Park", "obs_ts": 1797790000,
 "photo": "https://...", "photo_credit": "iNaturalist, photo by <user> (CC BY-NC)", "details": [...]}
```

Keep the place name at the grain the birds use (`board.locate.place_name`
for coordinates; never a street address).

## What the lead wired (do not redo)

- `Config.sources` (dict) and `cfg.sources.get(name, {})`; `sources:` block
  in config.yaml and config.example.yaml.
- `board/main.py`: `SOURCES` registry (`name -> module, class`), sources
  built when enabled, polled each loop, outputs merged: tiles to
  `tracker.add_generic`, upcoming to `env["upcoming"]`, nature to
  `env["nature"]`.
- `tracker.add_generic()`, expiry by `hold_s`, priority in `visible()`.
- `tile_model()` generic branch and `enrich._generic_info()` (photo cache).
- Kiosk: generic timeline items from `env.upcoming`, "Nature nearby" merge,
  new icons, tap sheets for all of it.
- Settings pages: the rows a source registers in `board/config.py`
  `SOURCE_TUNABLES` are placed on a page by `ADMIN_PAGES` (Nature, Space or
  Weather for most feeds, Traffic for traffic, Ships for ships); a row no
  page lists lands on Advanced under Other. The `enabled` row of every source is the on and off
  switch on the Advanced page, and the main loop starts or stops the source
  to match on its next pass.

## Each source also

- Adds its block with comments to `config.example.yaml` (and to your own
  `config.yaml`, enabled, with your values).
- Registers its settings rows in `SOURCE_TUNABLES` in `board/config.py`:
  `("sources.<name>", "<key>", <kind>, "<label>", "<help>")`, the same kinds
  the other tunables use (`bool`, `float`, `int`, `"text"`, `"secret"`), plus
  an `("sources.<name>", "enabled", bool, ...)` row for its switch. Labels are
  plain words with no unit; the unit, range, preview and default go in
  `SETTING_UI` (`{"unit": "km", "min": 1, "max": 50, "step": 1, "preview":
  "distance_km", "default": 7}`), which gives the row a slider and a line that
  says the value in words. Then list the rows on a page in `ADMIN_PAGES`.
- Adds a `simulate` hook if the real thing is rare: a `simulate()` method
  returning one fake detection, which `POST /simulate/<name>` injects; the
  Advanced settings page shows a button for it while the source runs
  (`SOURCE_SIMULATIONS` in `board/render/admin.py` carries its label and
  sentence).
- Adds a short section to `docs/BUILD-PLAN.md` ("Sources") naming the feed,
  its terms, its rate limit, and what the board shows.
