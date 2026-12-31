# Sky event and constellation sheets: show where to look

Written and built 2026-12-31. One correction from the build: there is no full
moon on January 3; the Quadrantids get a 10 percent crescent that rises at
5am, and the next Moon event is the January 22 supermoon, whose arc on the
chart came out as rising in the NE at 4:42pm, highest 77 degrees in the S at
midnight, setting NW at 7:30am. Everything else was built as planned.

## Context

Tapping a meteor shower, full moon or eclipse on the kiosk opens a sheet with
the name, when, a line of detail and an "About" note, but no picture of where
in the sky it happens. Tapping a constellation shows its stick figure and the
text "look NW 60° up", which reads as a caption, not a direction. Planets, the
Moon and satellite passes already get the all-sky chart (zenith in the middle,
horizon on the rim, north up) with the body marked, drawn by `skyMapSvg()` in
`board/render/kiosk.html`. The sheets for events and constellations should get
the same chart, with what can honestly be marked on it, because looking in the
right part of the sky is the whole point of these cards.

Meteors are the honest difficulty: they appear anywhere, and only trace back to
the radiant. The recommendation is to mark the radiant on the chart at the
best viewing hour, say plainly that meteors appear all over and are best seen
30 to 60 degrees away from it, and add the two facts that decide a night's
viewing: when the radiant rises (no meteors before that) and what the Moon is
doing. The Quadrantids peak on January 3 and a full Moon falls the same night,
so both cards are on the board now to check against.

## What each sheet will show

| Sheet | Chart | New rows |
| --- | --- | --- |
| Meteor shower | Radiant marked at the best hour of the event night (now, if it is night and the radiant is up), labelled "radiant" | Where to look (direction, height, the hour); Radiant rises (time, direction; or "up all night"); Highest (time, height); Moon that night (percent lit, up until / from); the note that meteors appear anywhere and are best seen 30 to 60 degrees from the radiant |
| Full moon, supermoon | The Moon's arc for the night, rise to set through its highest point, drawn like a satellite pass | Moonrise (time, direction); Highest (time, height, direction); Moonset (time, direction) |
| Lunar eclipse | The Moon at greatest eclipse marked on its arc for the night (dot only when it is above the horizon here) | As full moon, plus Greatest eclipse (time, where the Moon is then) |
| Solar eclipse | The Sun at greatest eclipse marked | Greatest eclipse (time, direction, height); the eye-protection note stays |
| Constellation | Chart with the constellation's centre marked and named, beside the stick figure | Where to look already exists; add "Highest in" when it is still climbing (optional, skip if it complicates) |

## Changes

### `board/skyevents.py`

- Add approximate radiant coordinates (J2000 RA hours, Dec degrees) to
  `METEOR_SHOWERS`: Quadrantids 15.3h +49, Lyrids 18.1h +34, Eta Aquariids
  22.5h -1, Delta Aquariids 22.7h -16, Perseids 3.2h +58, Draconids 17.5h +54,
  Orionids 6.3h +16, Taurids 3.5h +14, Leonids 10.1h +22, Geminids 7.5h +33,
  Ursids 14.5h +76. Add the best hour per shower as a number: evening 21,
  after midnight 1, before dawn 5, all night 0.
- `_look(obs, body_or_radec, when_local)` helper: az, alt, compass direction
  via the same `COMPASS` rounding `board/constellations.py` uses.
- For each meteor event: the event night is the peak date's night (for
  `days == -1`, tonight). The moment is the best hour on that night, except
  when the event is tonight, the Sun is below -6 degrees now and the radiant
  is above the horizon, in which case it is now. Compute `look = {az, alt,
  dir, at}` (`at` the clock time or "now"), `radiant_rise` (time and
  direction of the radiant crossing the horizon that night, or "up all
  night" when it never sets, or none when it never rises), `radiant_high`
  (time and altitude of its highest point in the dark hours), and `moon =
  {lit, up_until or up_from}` from `ephem.Moon` at the best hour and its
  next setting or rising. Use `obs.next_rising / next_setting` on an
  `ephem.FixedBody` for the radiant; catch `ephem.AlwaysUpError` and
  `ephem.NeverUpError`.
- For full moon and supermoon events: `path = {start, start_dir, max_alt,
  max_dir, end, end_dir}` for the Moon on the event night (rise, transit,
  set, from `obs.next_rising`, `next_transit`, `next_setting`), the same
  shape `skyMapSvg()` already draws for a satellite pass.
- Lunar eclipse: the full-moon path plus `look` at greatest eclipse when the
  Moon is up here (the `_lunar_visibility` code already decides visibility).
  Solar eclipse: `look` for the Sun at `max_at`.
- All of this is inside the hourly `_compute()`, a few ephem calls per event,
  so no cost worth measuring. Fields are plain numbers and strings.

### `board/sky.py`

- `overhead_images` entries gain `az`, `alt` (integers from `sky_figure()`'s
  result, which already returns them) and `dir`, beside the existing `where`
  text. Nothing else changes.

### `board/details.py`

- `sky_event_details()`: rows from the new fields, each a whole translated
  sentence: "Where to look", "Radiant rises", "Highest", "Moon that night",
  "Moonrise", "Moonset", "Greatest eclipse". For meteors, replace the generic
  About note with one that says meteors appear anywhere in the sky, trace back
  to the radiant, and are best seen 30 to 60 degrees away from it, high and
  away from lights; keep the 20 minutes of dark adaptation.

### `board/render/kiosk.html`

- `eventTap(x)`: when `x.look` or `x.path` exists, `svg: <div class="m-map">
  skyMapSvg(x.path || null, x.look ? {az, alt} : null, {steady: true, label})
  </div>` with the label "radiant", "Moon" or "Sun"; `photo: null`; the icon
  stays for events with neither (none today). The chart is square, so the
  default picture ratio applies.
- `conTap(c)`: when `c.az` and `c.alt` are numbers, `svg: <div class="m-map
  two figure">skyMapSvg(null, {az, alt}, {steady: true, label: c.name})
  <img figure></div>`, `photo: null`, `figure: true`; else as today.
- `showModal()`: `d.figure` gives the picture slot a 1.7 ratio (a square chart
  beside a 2:3 figure); CSS `.m-map.two.figure img { height: 100%; width:
  auto; }` next to the existing `.m-map.two` rules. The kiosk stays ES2017
  (check with acorn as before).
- The Next up row and the sky card for an event are unchanged; only the sheet
  gains the chart.

### Strings

New sentences go through `t()`; run `scripts/lang.py extract`, `derive en-GB`,
`check`, commit both packs.

## Verification

1. Unit-level, no board: `.venv/bin/python -c` that builds `SkyEventsSource`
   on the real config and prints each event's `look`, `path`, `radiant_rise`,
   `moon`; the Quadrantids (peak Jan 3, radiant in Bootes, rises around
   midnight in the north-east, best before dawn) and the Jan 3 full moon are
   both within the horizon now. Check the radiant's direction against a
   planetarium figure for Cary at 5am on Jan 3 (north-east, about 50 degrees
   up). Check a circumpolar radiant (Ursids, Dec +76) reports "up all night".
2. Scratch board on port 8090 from a config copy (updates off, receivers
   empty, web renderer only), as for the places test. Open
   `/kiosk?preview=night` with Playwright, tap the Quadrantids card and the
   full moon card, screenshot the sheets; tap a constellation chart,
   screenshot. Also `?preview=day` where the Sky panel is "tonight 9pm", to see
   the constellation chart at the evening moment. Look at every capture.
3. The checks CI runs: ruff, 3.11 compileall, imports, `lang.py check`, plus
   the acorn ES2017 parse of the kiosk script.
4. On the Pi after the push and restart: open the sheet on the iPad for the
   Quadrantids and a constellation.

## Files

- `board/skyevents.py`: radiant table, `_look`, per-event `look`, `path`,
  `radiant_rise`, `radiant_high`, `moon`.
- `board/sky.py`: `az`, `alt`, `dir` on `overhead_images`.
- `board/details.py`: `sky_event_details` rows and the meteor note.
- `board/render/kiosk.html`: `eventTap`, `conTap`, `showModal` ratio, CSS.
- `board/lang/en-US.json`, `board/lang/en-GB.json`: regenerated.
