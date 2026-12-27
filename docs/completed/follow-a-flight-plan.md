# Lookout board: follow a flight (FlightAware-style tracking from the kiosk)

Repo: `~/workspace/tim/TransportationBoard` (personal, public on GitHub as `lookout-board`; **no brain**).
Plan date: 2026-12-27. When done, copy this file to `docs/completed/follow-a-flight-plan.md`.

## Context

The board shows what passes the house. Tim wants it to also *follow* a specific flight, the way
FlightAware does, so someone at home can watch a family member's flight and know when to leave
for the airport: a friend's inbound leg, or a whole itinerary of several legs. Flights are added
from the kiosk itself (a tablet on the wall), temporarily, with no settings knowledge; the owner
can also manage them from the settings pages on a phone. Origin and destination need not be near
the board at all.

What Tim asked for (2026-12-27), plus his mid-plan note:

1. A small button on the kiosk, bottom right, to add a flight.
2. A dialog to search (flight number, or departure + arrival airport) and follow flights; add and
   remove several (an itinerary).
3. A followed flight goes into **Next up** while it is hours out; when it is **active** it becomes a
   **sticky tile at the highest priority** (alone if nothing else is on, one of the tiles otherwise).
4. When it lands, say so and keep that on screen for a while.
5. The tile is an **"onboard" view**: route with the track line, time to destination, landing time,
   delay, gate; more in the tap sheet. More than the overhead-aircraft tile shows.
6. Few settings; kiosk users need none.

Decisions taken with Tim (AskUserQuestion, 2026-12-27):

- **Button:** a corner button only (floats bottom-right over the tiles); the bottom bar keeps
  appearing only when it has content.
- **After landing:** the tile stays for a "landed hold" (default 30 min), then comes down and a
  one-line "WN 3012 landed 5:40pm, gate C12" sits in the bottom bar until removed or about 3 h
  after landing.
- **Settings:** a "Flights you follow" group on the existing Aircraft page: the list with Remove,
  the same add/search form, and two settings. No new nav page.
- **Data:** FlightAware AeroAPI when the key is set (already on the Lookups page), and a reduced
  no-key mode that works from the free feeds (flight number only, tile once airborne, no times
  or gates).

## Data sources (verified 2026-12-27)

| Need | Source | Cost / notes |
|---|---|---|
| Status, schedule, gates, delays, ETA, fa_flight_id | AeroAPI `GET /flights/{ident}` (`ident_type=designator|fa_flight_id`, `start`/`end` ISO dates, window up to 2 days ahead). Fields: `status`, `scheduled_/estimated_/actual_` × `out/off/on/in`, `progress_percent`, `departure_delay`, `arrival_delay` (s), `cancelled`, `diverted`, `gate_origin`, `gate_destination`, `terminal_*`, `baggage_claim`, `registration`, `aircraft_type`, `route_distance`, `origin`/`destination` {`code`, `code_icao`, `code_iata`, `city`, `name`, `timezone`}, `operator`, `operator_iata`, `flight_number`, `ident_icao`, `ident_iata`. No `last_position` in this response. | $0.005 per result set (15 records); Personal tier $5/month free; 10 result sets/min. Spec: `/tmp/aeroapi-spec/spec.yml` (lines 1464-2083). |
| Search flights between two airports on a date | AeroAPI `GET /schedules/{date_start}/{date_end}?origin=&destination=&airline=&flight_number=&include_codeshares=false` → items with `ident`, `ident_iata`, `ident_icao`, `actual_ident*`, `fa_flight_id`, `scheduled_out`, `scheduled_in`, `origin`/`destination`, `aircraft_type` | $0.02 per result set |
| Position over the ocean / where no feed sees it | AeroAPI `GET /flights/{id}/position` (`last_position` {latitude, longitude, altitude (hundreds of ft), groundspeed, heading, timestamp}, `predicted_on`) | $0.005; fallback only |
| Live position, speed, altitude, hex (free) | adsb.lol `GET /v2/callsign/{ICAO callsign}` and adsb.fi `GET /api/v2/callsign/{...}` (same readsb dict as the board's feed; empty `ac` when not airborne). airplanes.live now needs a key: not used. | free, no key |
| IATA flight number → ICAO callsign, airline, route with airport coordinates | adsbdb `GET /v0/callsign/WN3012` (returns `callsign_icao` "SWA3012", `airline`, `origin`/`destination` with lat/lon) and `GET /v0/airline/WN` | free (already used by `board/enrich.py`) |
| Airport code / city / name lookup, coordinates for the route map | OurAirports `airports.csv`, already cached at `.cache/airports.csv` by `board/locate.py` (`_cached_csv`, `OURAIRPORTS`) | free, offline |
| Aircraft photo | `Enricher.photo(hex)` (planespotters), existing | existing cache |

Cost model with a key: follow = 1 status call; scheduled and more than 2 h out: every 30 min; within
2 h of departure or airborne: every 10 min; after landing until at the gate or the hold ends:
every 5 min. Position every 30 s from the free feeds; the AeroAPI position only after 10 min
with nothing from them. A 3 h flight followed 6 h ahead ≈ 50 calls ≈ $0.25; a 3-leg itinerary
≈ $0.75. Every AeroAPI call goes through one helper that keeps a monthly counter
(`.cache/aeroapi-usage.json`), shown on the Lookups page ("AeroAPI this month: 212 calls, about
$1.06"), so the bill is never a surprise.

## Design

### `board/flights.py` (new): the follower

One module, three parts.

- **`AeroApi`**: session + key from `cfg.enrich.aeroapi_key`, `get(path, params)` with the 10-s
  timeout, the usage counter, and a short disk cache keyed by path+params (reuse the
  `Enricher._cached` pattern; lookups for the same ident within 60 s are not repeated). `enrich.py`'s
  `aeroapi_route()` switches to this helper so the counter covers every call (tiny change).
- **`AirportIndex`**: lazy load of `.cache/airports.csv` (via `locate._cached_csv`), rows with
  `scheduled_service == "yes"` or an IATA code: `by_code("RDU" | "KRDU")` and
  `search("ral")` → up to 8 matches, exact code first, then municipality / name prefix. Gives the
  route map its endpoint coordinates and the dialog its typeahead.
- **`FlightFollower(cfg, enricher)`**: the followed list, persisted in `.cache/flights.json`
  (survives restarts; written atomically like `photo_file`). Each record:
  `{id, ident_iata, ident_icao, callsign, airline, flight_number, date, fa_flight_id, origin{code,
  icao, city, name, lat, lon, tz}, destination{...}, added_at, status{...the last AeroAPI snapshot...},
  hex, registration, type, pos{lat, lon, alt, gs, track, ts, src}, trail[[ts, lat, lon]], landed_at,
  removed_at}`.
  - `follow(fa_flight_id=None, ident=None, date=None)`, `unfollow(id)`, `list()`.
  - `lookup(ident, date)` → candidate legs that day (AeroAPI `/flights/{ident}` with `start`/`end`;
    without a key: adsbdb route + feed check, one candidate).
  - `search(origin, destination, date)` → AeroAPI schedules (key only).
  - `poll()` every loop, self-throttled per flight by the cadence above; never raises; returns the
    source-contract shape `{"tiles": [...], "upcoming": [...]}` plus `lines` (bottom-bar lines) and
    `suppress_hex` (see tracker below). Also exposes `summary()` for `env.flights`.
  - **State machine per flight** (AeroAPI fields; free mode in brackets):
    `scheduled` → `taxiing` (`actual_out`) → `airborne` (`actual_off` [or seen on the feed]) →
    `landed` (`actual_on` [or the feed loses it within 30 nm of the destination below 3,000 ft,
    or 10 min without a fix near it]) → `at_gate` (`actual_in`) → auto-removed 3 h after landing;
    `cancelled` / `diverted` from the flags. Never seen within 24 h of the scheduled departure
    (or of `added_at` in free mode): auto-removed.
  - Phase sentence and tone (the tile's `phase`/`tone`), all through `t()`:
    scheduled "Departs 3:05pm from AUS" (info) · delayed "Delayed 45 min, now departs 3:50pm"
    (warning) · taxiing "Left the gate 3:08pm, taxiing at AUS" (departure) · airborne "In the air,
    lands 5:42pm, 8 min early" (arrival; warning when 15 min or more late) · landed "Landed 5:40pm,
    8 min early · gate C12 · baggage 4" (arrival) · at gate "At gate C12 since 5:52pm" (info) ·
    cancelled / diverted (alert). Within `aircraft.radius_nm` of the board the sentence adds the
    overhead countdown from `frame.closest_approach_s` on the position dict.
  - **Tile detection** (goes through `tracker.add_generic`): `kind: "flight"`, `key: id`,
    `priority: 0`, `hold_s: landed_hold_min * 60` (landing starts the hold; while active it is
    re-reported every poll so it never expires), `tier: "near"`, `title` "WN 3012", `subtitle`
    "Southwest · Austin > Raleigh-Durham", `detail` "Boeing 737 MAX 8 · N8873S", `route`
    "AUS > RDU", `phase`/`tone`, `stats` "34,000 ft · 455 kt · 212 of 1,180 mi flown",
    `timer_mode: "lands"`, `timer_epoch: estimated_on`, `photo` from `enricher.photo(hex)` (used in
    the sheet, the tile shows the route map), `dst` (nm from the board, for equal-priority order),
    `details` rows, and a `flight` block the kiosk draws from:
    `{origin, destination, pos, trail, progress_pct, flown_nm, total_nm, lands_epoch, departs_epoch,
    delay_min, state, gate_dest, baggage, terminal_dest, sources}`.
  - **Upcoming entry** (Next up, and the strip's Next up when two tiles are up, `strip: True`) while
    `scheduled`/`taxiing`: `at_epoch` = estimated or scheduled departure, `end_epoch` = estimated
    arrival, `icon: "plane"`, `title` "WN 3012 Austin > Raleigh-Durham", `sub` "departs 3:05pm ·
    lands 5:42pm" or "delayed 45 min · now departs 3:50pm", `details`. Free mode has no times, so
    the not-yet-airborne flight is a bottom-bar line "WN 3012 Burbank > Las Vegas: waiting for
    takeoff" instead of a Next up row.
  - **Bottom-bar lines** after the hold: "WN 3012 landed 5:40pm, gate C12" (tap → the sheet).
  - `simulate()` → a fake followed flight "WN 3012 AUS > RDU" at 82 % with a synthetic trail, for
    3 minutes (`POST /simulate/flight`, a button on Advanced under `SIMULATIONS`).

### Loop and tracker

- `board/main.py`: build `flights = FlightFollower(cfg, enricher)`, `state.flights = flights`; each
  pass merge its `tiles` into `tracker.add_generic` and `upcoming` into the `upcoming` dict (same
  as `poll_sources`), set `tracker.suppress_hex = flights.suppress_hex()`, and publish
  `env["flights"] = flights.summary()` (`{list, lines, screen_add, has_key}`).
- `board/tracker.py` `visible()`: skip aircraft events whose `data["hex"]` is in `suppress_hex`
  (the followed flight passing overhead would otherwise get a second tile; the flight tile carries
  the overhead countdown instead).
- `board/frame.py` `tile_model()`: generic branch passes `d["flight"]` through as `m["flight"]`; the
  timer gains mode `"lands"` ("lands in 48 min" / "landed 0:12 ago" for the LED and debug strings).
  `board/details.py`: nothing new (the follower builds its own `details` rows: Flight, Airline,
  Aircraft, From (gate, terminal, scheduled / actual departure), To (gate, baggage, scheduled /
  estimated arrival), Status, Delay, Progress, Flown / to go, Altitude, Speed, Heading, Where
  (nm and direction from here), Data from, Last update).
- `board/render/web.py`: `SSE_ENV_KEYS` += `"flights"`; new endpoints below.

### Kiosk (`board/render/kiosk.html`, ES2017 only)

- **Corner button** `#follow-btn`: fixed bottom-right, plane icon with a plus, translucent dark
  pill, shown only when `env.flights.screen_add`; the bottom bar gets right padding so its text
  never runs under it. Tap opens the dialog.
- **Dialog** `#fdialog` (new; the detail sheet `#modal` closes on any tap, so it cannot host inputs):
  sized in px like the sheet, anchored in the **upper** half so the iPad keyboard does not cover
  the fields; closes on × or after 2 min without a tap; clicks inside stop propagation so the
  document tap handler ignores them. Sections:
  1. *Flights you follow*: one row each (status sentence, Remove).
  2. *By flight number*: input ("WN 3012, SWA3012"), date chips Today / Tomorrow / day after,
     Look up → the legs that day as rows (route, departs, lands, status) each with **Follow**.
     Several legs share a number: the person picks.
  3. *By route* (key only): From and To inputs with typeahead from `/flights/airports?q=`, the
     same date chips, Search → rows with Follow. Without a key this section is one sentence saying
     a FlightAware key (Settings > Lookups and photos) adds times, gates and route search.
  All text through the page's `t()`; results rendered by one `flightRowHtml()` used by both lists.
- **Flight tile** `flightTileHtml(tile)` (a `kind === 'flight'` branch in `tileHtml`): the
  **route map** in the photo slot (same `.photo` box so `layout()` sizes it), then title / subtitle /
  detail, the phase sentence, a big landing line "Lands 5:42pm · in 48 min · 8 min early"
  (countdown ticked by `tickTimers` from `timer_epoch`, mode `lands`), the stats line, and
  "Gate C12 · Baggage 4" when known.
- **Route map** `routeMapSvg(f)`: an equirectangular box around origin and destination with a 15 %
  margin at the slot's 16:9 aspect; the planned great circle as a dashed grey line (32 points by
  spherical interpolation), the flown trail solid green, the aircraft as the existing heading
  arrow, origin and destination dots with their codes, the board's own location as the cyan "you"
  dot when it falls inside the box, and "82 %" by the plane. No basemap (offline, honest).
- **Sheet** for the tile: route map + photo side by side (`m-map half`, as the plan map does), the
  detail rows. Next up rows and bar lines tap to the same sheet.
- `ENV_KEYS` += `'flights'`; `timelineItems` already takes generic `upcoming` entries (icon
  `plane`); the strip adds `env.flights.lines` after the mentions.

### Web endpoints (`board/render/web.py`)

- `GET /flights.json` → `flights.summary()`.
- `GET /flights/lookup?ident=&date=` → candidate legs. `GET /flights/search?from=&to=&date=`.
  `GET /flights/airports?q=` → typeahead rows.
- `POST /flights/follow` (`fa_flight_id`, or `ident`+`date`) and `POST /flights/unfollow` (`id`),
  form-encoded like `/admin/set`; both answer JSON with the new list. Refused with 403 when
  `flights.screen_add` is off and the request did not come from an admin page (`Referer` under
  `/admin/`); the kiosk hides the button in that case anyway.
- `POST /simulate/flight`.

### Settings (`board/config.py`, `board/render/admin.py`)

- New dataclass `FlightsCfg` on `Config` (`flights:` block, `raw.get("flights") or {}` like
  `updates`): `landed_hold_min: float = 30`, `screen_add: bool = True`, `poll_scheduled_s`,
  `poll_active_s`, `position_s` (hand-edited, not tunables).
- `TUNABLES` += `("flights", "landed_hold_min", float, "Keep a landed flight up for", ...)` with
  `SETTING_UI` slider 5–120 min, preview `minutes`; `("flights", "screen_add", bool, "Let the screen
  add flights", "The Follow-a-flight button on the kiosk. Off: flights are added only here.")`.
- `ADMIN_PAGES` Aircraft page: `("#", "Flights you follow")` group with the two rows; `page_extra`
  renders the list + add/search form (`_flights_section` in admin.py, markup in the `.card` style,
  JS in `admin.js` calling the same endpoints; the list refreshes from `/flights.json` every 10 s
  like the home page polls status).
- Lookups page: an "AeroAPI this month" line under the key row from the usage counter.
- `SIMULATIONS` += `("flight", "Followed flight", "A Southwest 737 half way from Austin, followed
  as a family member's flight: the onboard tile with the route map and the landing countdown.")`.

### Config, docs, language

- `config.example.yaml`: a commented `flights:` block; `aeroapi_key` comment says what the key adds
  for followed flights.
- `docs/BUILD-PLAN.md` Sources: "Followed flights (`board/flights.py`)" entry naming AeroAPI (terms,
  per-call fees, the $5 credit), adsb.lol/adsb.fi callsign lookups, adsbdb, OurAirports.
  `docs/third-party.md`: AeroAPI terms line. README "What it shows": one paragraph "Follow a
  flight".
- New strings: `python scripts/lang.py extract && python scripts/lang.py derive en-GB && python
  scripts/lang.py check` (CI fails otherwise). Rules in `docs/languages.md`: whole sentences, `{name}`
  placeholders, never a local named `t`, never compare translated text.
- Python 3.11-clean (`uv run --no-project --python 3.11 python -m compileall -q board scripts`);
  `ruff check`; kiosk script passes `npx acorn --ecma2017` (acorn under `doxx-www/www/node_modules`).

## Files

- New: `board/flights.py`.
- Edit: `board/main.py`, `board/tracker.py` (suppress set in `visible()`), `board/frame.py` (timer
  mode `lands`, `flight` block), `board/enrich.py` (AeroAPI calls via the shared helper),
  `board/config.py` (`FlightsCfg`, tunables, UI, Aircraft page group), `board/render/admin.py`
  (`_flights_section`, Lookups usage line, simulation), `board/static/admin.js` (list + form),
  `board/render/web.py` (endpoints, SSE key, simulate), `board/render/kiosk.html` (button, dialog,
  flight tile, route map, bar lines, timer mode), `config.example.yaml`, `docs/BUILD-PLAN.md`,
  `docs/third-party.md`, `README.md`, `board/lang/en-US.json` + `en-GB.json` (generated).

## Build order (each step runs on the local board before the next)

1. `flights.py` data layer with `AeroApi`, `AirportIndex`, `FlightFollower` (lookup / search /
   follow / poll / summary) and the usage counter; `FlightsCfg`; loop wiring; `env.flights` on
   the stream. Prove with `curl` against a real flight due into RDU today (one follow ≈ $0.25 end
   to end).
2. Tile + upcoming + bar lines through the existing generic paths; `/simulate/flight`; tracker
   suppression; `lands` timer mode. Prove with the simulation on the kiosk (generic tile first).
3. Kiosk flight tile with the route map, the sheet, the corner button and the dialog.
4. Admin: Aircraft page group, list + form, Lookups usage line, simulate button.
5. Free (no-key) mode: temporarily blank the key in a copy of the config, follow a flight number
   that is airborne, see the tile; restore.
6. Docs, example config, language catalog, lint, 3.11 compile, acorn.

## Verification

- `python -m board.main --config config.yaml` locally (the launchd board owns 8080: stop it with
  `launchctl bootout gui/$(id -u)/net.lookout.board` for the session, or run with a copy of the
  config on another port), then:
  - `curl -s localhost:8080/flights/lookup?ident=WN3012&date=2026-12-27` returns legs with times;
    `POST /flights/follow`; `/flights.json` shows it; the kiosk shows the Next up row; the usage
    counter increments by one.
  - `POST /simulate/flight`: the flight tile with the route map, countdown ticking, phase sentence,
    sheet rows; with a second simulated aircraft (`/simulate/aircraft`) both tiles show and the
    flight leads (priority 0); the strip shows Next up when two tiles are up.
  - Real flight end to end: follow a flight landing at RDU in the next hours; watch Next up →
    taxiing → airborne (position from adsb.lol, trail growing) → landed (tile stays 30 min with
    gate/baggage) → bar line → auto-removed. Confirm one tile only as it passes over Cary.
  - Dialog on the iPad mini 2 (iOS 12): keyboard does not cover the field; Follow/Remove work;
    closes after 2 min idle; `acorn --ecma2017` passes.
  - Screenshots at 1024x768 and 768x1024 with the Playwright install under
    `doxx-www/test/playwright` pointed at system Chrome (`waitUntil: 'load'`), saved to the Desktop,
    looked at before committing.
  - Free mode (step 5); `screen_add: false` hides the button and `/flights/follow` from the kiosk
    returns 403 while the admin form still works.
- `ruff check board scripts`, 3.11 compileall, `scripts/lang.py check` all green; CI green after
  push (`.github/workflows/check.yml`).
- Commit as `-c user.name="Tim Dietrich" -c user.email="6109032+el-timm@users.noreply.github.com"`;
  **push only once device-tested** (a push restarts the Mac and the Pi boards within 10 min).
