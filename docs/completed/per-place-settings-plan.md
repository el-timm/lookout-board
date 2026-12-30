# Remembering settings per place: plan

Written 2026-12-30 against commit d62ddf4, before the lake house trip. Built the
same day (board/places.py and the Saved places card) with one amendment from
the owner: the device's location, when it lands nowhere known, is a single
roaming place whose settings follow it from stop to stop, so a week of tuning
on the road never touches a saved place; a name typed in the move form, or the
Save button on the card, turns a spot into a saved place. Moves match by
coordinates within a kilometre, so a typed address and a GPS fix at the same
house are one place. Proven on a scratch board on port 8090: home to a typed
lake place, tune, back home by device location 200 m off (settings, Amtrak
station, RDU runway choices and the main flag all back), roam twice with the
tuning following, Go here from the card, rename, forget.

The board travels between home and the lake house. Today a move
(`/admin/move`, `board/locate.py` `apply()`) rewrites only the derived
sections and keeps every preference, so the radii, station code, traffic
provider and nature favourite tuned at the lake come home with the owner, and
the runway choices for RDU are lost on the way back because `apply()` only
keeps runway strings for ICAOs that are in the config being overwritten (the
lake's airports). The `main` flag set by `set_main_airport()` is lost on
every move for the same reason.

## 1. Which keys belong to a place

The groups below use the key names as they are in `config.yaml`. A row that
is not listed is global.

**(a) Derived from the place, recomputed by every move.** `location.label`,
`location.lat`, `location.lon`, `location.place`, `location.timezone`; the
whole `airports` list (icao, label, name, kind, lat, lon, runways);
`rail.lines`. These come back from `locate.discover()` and nobody should tune
them by hand, apart from the runway edits in (b).

**(b) Preferences that belong to a place and should travel with it.**

- Aircraft: `aircraft.radius_nm`, `aircraft.max_alt_ft`,
  `aircraft.high_radius_nm`, `aircraft.military_radius_nm`,
  `aircraft.arrivals_watch_nm`, `aircraft.heads_up_min`. The first five are
  distances from the location. `heads_up_min` is a time, but its help says
  "lined up on the location" and the right warning depends on the approach
  geometry at that house, so it travels.
- Airports: `arrival_runways`, `departure_runways`, `label` and `main` on
  each airport. These ride inside the saved copy of the `airports` list,
  which is how a round trip keeps them.
- Trains: `rail.amtrak_station` (a station code is a place),
  `rail.amtrak_radius_nm`, `rail.amtrak_heads_up_nm`, `rail.known_trains`
  (the L615 local is the home spur's train), `rail.eot_near_db` (how loud a
  passing train is depends on how far the tracks are from the house).
- Nature: `birds.radius_km`, `sources.inaturalist.radius_km`,
  `sources.quakes.radius_km`, `sources.quakes.min_mag` (the help names quarry
  blasts, which are local), `display.nature_favorite`,
  `display.nature_others_max` (the owner named the favourite; the cap is the
  other half of the same choice).
- Other distances: `sources.launches.max_km`, `sources.sondes.radius_km`,
  `sources.sondes.near_km`, `sources.ships.radius_nm`,
  `sources.traffic.radius_mi`.
- Traffic: `sources.traffic.provider` and `sources.traffic.api_key`. The key
  is one field that serves whichever provider is chosen; a DriveNC key is
  useless outside North Carolina, so the key must travel with the provider
  or it is wrong at one of the places.

**(c) Global, never touched by a move.** All keys: `enrich.*` (contact,
user_agent, aeroapi_key, cache_dir, route_sanity_nm, photo_cache_days,
photo_max_width), `birds.api_key`, `birds.back_days`, `birds.poll_s`,
`birds.hold_s`, `birds.max_new_per_poll`, `receivers`, `display.*` apart
from the two nature rows (name, renderers, ports, panel3, idle,
idle_rotate_s, live_timer, quiet_after_min, santa, language, width, height,
panel geometry, brightness), `updates.*`, `flights.*`, `events.*`,
`weather.*`, `aircraft.source`, `aircraft.local_json_path`,
`aircraft.poll_s`, `aircraft.api_supplement`, `aircraft.api_supplement_s`,
`rail.detectors`, `rail.amtrak_poll_s`, `rail.route_photos`, every
`sources.*.enabled`, every `sources.*.poll_s`, `sources.inaturalist.taxa`
and `back_days`, `sources.launches.horizon_days`, `sources.starlink.*`,
`sources.ships.hold_s`, `sources.quakes.hold_min`,
`sources.sondes.launch_schedule`, `sources.lightning.*`.

Borderline calls: `display.name` is global because it names the board (the
tab and the icon), it is blank on the real config, and its placeholder
already follows `location.label` at render time (`SETTING_UI`
`placeholder_from`), so it needs no copy. `enrich.route_sanity_nm` is a
distance but a sanity margin, and 60 nm is right anywhere.
`weather.forecast` stays global because `auto` already adapts to the
country. The `enabled` switches stay global because a feed that finds
nothing near a place is harmless and the switches are on the Advanced page,
not the place pages. `sources.ships.radius_nm` travels (a lake has boats,
home does not) but `sources.ships.hold_s` describes transponder cadence, not
the place.

## 2. Options

**Minimal: a memory keyed by coordinates, no UI.** On every move, snapshot
the (b) keys plus the airports and rail lines of the place being left into a
store keyed by rounded coordinates, and restore the entry whose coordinates
are within a radius of the destination. One line in the move banner. Effort:
about a day, all in `board/locate.py`, `board/config.py` and the move
handler. The store could be `.cache/places/<key>.yaml`, but `.cache` is
gitignored, is wiped on a reinstall and is not the file the owner copies to
a new Pi (PI-SETUP says to copy `config.yaml`), so the memory would silently
vanish. In `config.yaml` as a `places:` block it survives, is hand-editable,
and costs the same.

**Full: saved places in config.yaml with a card on the Location page.** The
same `places:` block, plus a "Saved places" card listing each place with "Go
here", rename and forget. Effort: the minimal option plus about 150 lines of
admin rendering, three small POST routes and a dozen strings. No frontend
framework needed: plain forms with a redirect, like the main-airport form.

**Split files: config.yaml for global settings, one file per place, an
active pointer.** Rejected. Every writer (`save_settings`, `apply`,
`set_main_airport`, `save_receivers`, `_place`) would have to know which
file a key lives in; `reload_if_changed` would watch two mtimes; ruamel
comments would be split; and an older board that auto-updated backwards, or
the Mac board on an older commit, would find a `config.yaml` without
`location` or `airports` and `load()` would crash on `raw["location"]`. Not
tolerant in either direction.

**Recommendation: Full, built in two steps, the first of which is the
minimal option in the config file.** Step 1 (the memory and the move banner)
solves the stated problem on its own; step 2 (the card) is small because the
data model and the routes exist. Reasons the `places:` block is safe:
`load()` reads sections by name from `raw` and never enumerates the top
level, so an older board ignores the block without even a warning (the
unknown-key filter `_known()` applies inside sections, which is why nothing
new goes inside a section); the live sections stay a complete, normal config
that every reader, every older version and the hand-editor already
understand; `cfg.raw["places"]` is already available to the pages after
every reload. Nothing is synced between the Mac and the Pi; each keeps its
own places, which is right because the Mac never moves.

## 3. Implementation for the recommended option

**Data.** A top-level `places:` list in `config.yaml`, one entry per place:

```yaml
places:
  - name: Home                # shown on the Location page and restored into location.label
    lat: 35.7xxxx             # the fix from the first visit; later visits match within 1 km
    lon: -78.8xxxx
    place: Cary, North Carolina
    timezone: America/New_York
    saved: 2026-12-30         # date of the last snapshot
    settings:                 # the (b) keys, by section, as they were when the board left
      aircraft: {radius_nm: 3, max_alt_ft: 10000, ...}
      rail: {amtrak_station: CYN, known_trains: [...], ...}
      birds: {radius_km: 7}
      display: {nature_favorite: birds, nature_others_max: 6}
      sources: {traffic: {provider: auto, api_key: "...", radius_mi: 5}, quakes: {...}, ...}
    airports: [...]           # the discovered list with the runway edits and the main flag
    rail_lines: [...]
```

**`board/config.py`.** Add `PLACE_KEYS`, a tuple of `(section, key)` pairs
listing group (b) in the same dotted form `TUNABLES` uses
(`"sources.traffic"`), next to `SETTING_UI`; the nested `settings` dict
above is just those keys grouped by section. Add `places(cfg) -> list[dict]`:
the entries of `cfg.raw.get("places")` that are dicts with a name and
numeric lat and lon, everything else skipped with a warning, so a
hand-edited block cannot break a page. Add
`MOVE_RESET = (("rail", "amtrak_station"), ("rail", "known_trains"))`:
values that are wrong at any new place and are blanked there. No new
dataclass and no change to `load()` or `reload_if_changed`.

**`board/places.py` (new, ruamel-only, no board imports beyond config and
geo).**

- `find(entries, lat, lon, within_km=1.0)`: the nearest entry by
  `geo.haversine_nm` within the radius, else None. One kilometre covers a
  phone's GPS scatter (tens of metres), the difference between a geocoded
  street address and a GPS fix at the same house (a few hundred metres at
  most), and `locate.geocode()`'s own rounding, while the owner's places are
  many kilometres apart. The label plays no part in matching: the owner may
  type an address one day and tap "use this device's location" the next, and
  only the coordinates are common to both.
- `snapshot(doc, name, lat, lon)`: the entry for the live sections of a
  ruamel `doc`: the `PLACE_KEYS` values present in the file (a key the file
  lacks is left out, so a source's default stays a default), the `airports`
  list and `rail.lines`, `location.place` and `timezone`, today's date.
- `remember(doc)`: upsert. Match the live `location.lat/lon` against
  `doc["places"]`; update the matched entry's `settings`, `airports`,
  `rail_lines` and `saved` and keep its name and coordinates; else append a
  new entry named from `location.label` (so the first move from today's file
  seeds "Home" with the home settings and the RDU runway edits). Returns the
  entry.
- `restore(doc, entry)`: write `entry["settings"]` back into the sections
  (via the same dotted-section logic `save_settings` uses), return the count
  of keys whose value changed. Airports and rail lines are handled by
  `apply()` below.

**`board/locate.py` `apply(cfg_path, found, remember=True) -> dict`.** The
one place that reads and writes the file during a move, so the snapshot of
the origin, the discovery result and the restore of the destination land in
one atomic write:

1. `origin = places.remember(doc)` when `remember` is true
   (`scripts/setup_location.py --write` passes false: a first setup must not
   save the example's Cary values as "Home").
2. `dest = places.find(doc["places"], found["lat"], found["lon"])`.
3. Location as today, except `location.label` is `dest["name"]` when there
   is a match (so the label reads "Home" again instead of the geocoder's
   first fragment).
4. Airports: the runway merge keeps `arrival_runways`, `departure_runways`,
   `label` and now `main` from `dest["airports"]` when there is a match, else
   from the current document as today. Adding `main` fixes the flag being
   dropped on every move.
5. Rail: as today, except when discovery failed (`rail_lines` is None) and
   `dest` has saved lines, those are used; the old place's lines are never
   right at the new one.
6. Known place: `restored = places.restore(doc, dest)`. New place: the
   `MOVE_RESET` keys are blanked, and if `sources.traffic.provider` is not in
   `traffic_providers.offered(lat, lon)` it becomes `auto` with an empty key
   (a DriveNC key cannot serve TomTom).
7. Return `{"known": bool, "name": ..., "restored": n, "saved": origin["name"]}`
   for the banner.

Snapshotting on leaving, not on every autosave, is enough: while the board
is at a place the live sections are the truth and `/admin/set` keeps writing
them as now, so nothing is lost between visits, a hand edit to a live
section is picked up at the next move, and `save_settings` does not need to
know which place is current.

**`board/render/web.py`, the `/admin/move` handler (around line 515).** Take
the dict from `apply()` and extend the banner through `t()`: "Back at
{name}: restored {n} settings and the runways." for a known place, "New
place. Saved {saved}'s settings first; the station code and known trains are
cleared." for a new one, after the existing "Moved to ... Found ..."
sentence. Add `POST /admin/places/go` (name; runs the same move with
`f"{lat}, {lon}"` as the address, which `geocode()` already accepts, and
redirects to the Location page), `POST /admin/places/rename` (name, new
name; written through ruamel like `set_main_airport`), `POST
/admin/places/forget` (name). Each is six lines following the main-airport
handler, with `reload_if_changed` after the write.

**`board/render/admin.py`.** `page_extra("location")` gains a "Saved places"
card between the move form and the main airport form: one row per
`cfgmod.places(cfg)`: the name in bold, "{place}, saved {date}", "here now"
on the entry within 1 km of the live location, and three inline forms (Go
here, Rename with a text box, Forget). The card's help: "The distances and
radii, the station code and known trains, the traffic provider and its key,
the nature favourite and the runway choices are saved when the board leaves
a place and come back when it returns; everything else stays as it is." The
move form's help line about runway crossings is reworded to say they are
kept per place. `page_intro("location")` is unchanged. The home page's Where
card needs nothing: it already shows `location.label`.

**`config.example.yaml`.** A commented `places:` example after `location`,
two lines of explanation. **Docs.** A paragraph in README under the move
feature and in `docs/PI-SETUP.md`; this plan to `docs/completed/` when done.

**Migration.** None. A file without `places:` behaves exactly as today until
the first move, which seeds the origin. A file with the block running under
an older commit (an auto-update that rolled back, or the Mac board before it
pulls) ignores it and the live sections are still complete. The Mac board at
home never moves, so its file never gains the block.

**Strings.** Every new sentence goes through `t()`; run
`python scripts/lang.py extract`, `python scripts/lang.py derive en-GB`,
then `check`, and commit both packs.

## 4. Edge cases

- **Two visits, different GPS fixes.** The entry keeps the coordinates of
  the first visit; `location.lat/lon` carries this visit's exact fix. A fix
  300 m off still matches within 1 km. Only coordinates match, so a typed
  address and a tapped location land on the same entry.
- **A new place within 1 km of an old one.** It is treated as the old one
  and its settings restored. Inside a kilometre the airports, rail lines and
  radii would be the same anyway; the banner names the place, and the card
  lets the owner rename or forget it.
- **Rail lookup failed.** A known place gets its saved lines back, which is
  what the owner last had there; a new place keeps the previous lines as
  today and the banner still says so.
- **The Mac board at home.** Nothing changes for it. If the owner copies the
  Pi's `places:` block into the Mac's config by hand, the card shows it and
  "Go here" works there too.
- **The kiosk and the LED renderer mid-move.** The file is written once,
  atomically, and `reload_if_changed` updates the section objects in place
  as now. The tracker reads `cfg.airports` and the sources read
  `cfg.location` on their next pass, the weather refetches because its cache
  is keyed by rounded coordinates, and the stream pushes `env.plan` and
  `env.weather` when they change. Tiles for the old place age out by
  `linger_s`; the "last pass" line keeps the old place's pass until the next
  one, which is acceptable.
- **A config edited by hand between visits.** A hand edit to a live section
  is the truth until the next move, when it is snapshotted. A hand edit to a
  saved entry is restored next time that place matches. A malformed entry is
  skipped with a warning rather than failing a page or a move.
- **A move that fails after discovery.** `apply()` writes nothing until the
  end, so a failed restore leaves the file as it was; the banner says "Move
  failed" as today.

## 5. Verification

Run a scratch board from a copy of the config so the real one and the
launchd board are untouched: copy `config.yaml` to `.cache/scratch.yaml`
(inside the gitignored cache), set `display.web_port: 8090`,
`web_tls_port: 8099`, `web_front_port: 0`, `renderers: [web]`,
`receivers: []` and `updates.mode: off`, then
`.venv/bin/python -m board.main --config .cache/scratch.yaml`. The round
trip, without GPS, uses coordinates typed into the move form (or
`curl -X POST localhost:8090/admin/move -d address=...`):

1. Change the aircraft radius and the station code at the start; note the
   RDU runway strings and the main flag in the file.
2. Move to a lake-like address far away (a town name is enough). Expect:
   `places:` has one entry named Home with the settings and RDU's runway
   edits; the banner says the station and known trains were cleared; the
   Trains page shows a blank station; the main airport card lists the new
   airports.
3. At the "lake", change the radius, the nature favourite and the traffic
   provider.
4. Move back to the home coordinates shifted by 0.002 degrees (about
   200 m). Expect: the banner "Back at Home: restored N settings and the
   runways"; `location.label` is Home; the radius, station, favourite and
   provider are the home values; RDU has its runway strings and
   `main: true`; `places:` has two entries, the lake one holding the lake
   values.
5. Go here on the lake entry from the card; expect the lake values again.
   Rename and forget an entry and read the file.
6. The failed-rail case with a one-off: call `locate.apply()` on a copy of
   the scratch file with a `found` dict whose `rail_lines` is None and
   coordinates matching a saved place; expect that place's lines.

Then the checks CI runs: `ruff check board scripts`,
`python -m compileall -q board`,
`python -c "import board.main, board.render.web, board.render.admin"` on
3.11 as well as 3.13 (no 3.12-only syntax), and `python scripts/lang.py
check` after `extract` and `derive en-GB`.

## Files

- `board/locate.py`: `apply()` becomes the one read-merge-write of a move.
- `board/places.py`, new: find, snapshot, remember, restore.
- `board/config.py`: `PLACE_KEYS`, `MOVE_RESET`, `places()`.
- `board/render/web.py`: the `/admin/move` banner and the three
  `/admin/places/*` routes.
- `board/render/admin.py`: the Saved places card in `page_extra("location")`.
