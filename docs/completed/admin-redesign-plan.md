# Settings page redesign: plan

**Outcome (2026-12-25):** implemented in six commits on main, phases 0 to 5 as
written below, with these changes against the plan. The owner chose save on
change, on and off switches for the extra feeds, the debug page kept at `/`
and linked from Advanced, and the LOOKOUT wordmark with the board name
beside it. The segmented control is a `role="radiogroup"` with
`aria-labelledby` rather than a fieldset and legend (a legend does not sit in
the row grid). Source rows carry a `default` in `SETTING_UI` for a block the
file lacks. A page save and `/admin/set` write only values that differ from
the running config. The loop reconciles the extra sources every pass rather
than only when it sees the file change, because a save from the pages reloads
the config in the web thread first. The QR code is emitted with a `viewBox`
(`omitsize=True`) so it scales to its cell. The kiosk file is untouched; the
icon tags are spliced into its served page in `web.py`.

Written 2026-12-25 against commit 31c7ac7. The brief: make the settings page ready
for a person who is not an engineer. Today `/admin` is one long form of about 45
label, control and help rows grouped by config section, with the location form and
a receivers summary bolted on top, and the test buttons on the debug page `/`.

Constraints that shape every choice below: a Python stdlib HTTP server, server
rendered HTML, no framework, no build step, nothing loaded from the network at
runtime (the Pi may be offline), modern browsers only on the admin side (phone
and Mac), while `/kiosk` stays ES2017 for the iPad and is not touched.

## 1. Information architecture

Group by what the person sees on the board, not by the yaml section. One shell,
one page per section, so a phone shows one short form at a time and every page
has its own URL. The landing page comes first and is status, not settings.

| Page | URL | What lives there |
|---|---|---|
| Home | `/admin` | Status cards, the screen link and QR code, one card per section with a one-line summary of its current values |
| Screen | `/admin/screen` | Board name, third panel, between passes, tiles at once, running timer, Santa. Advanced: LED brightness and idle rotation |
| Aircraft | `/admin/aircraft` | Radius, ceiling, heads-up minutes, military radius. Advanced: high-flier radius, arrivals watch, keep up after leaving, same aircraft again after, poll interval, public feed while the radio listens and its interval |
| Trains | `/admin/trains` | Amtrak station, Amtrak radius, heads-up distance. Advanced: Amtrak poll, freight "is here" level, keep a train up after last seen |
| Ships and radios | `/admin/radios` | The dongle table (today's receivers page), ship radius and hold, the antenna wording, the catalogue of bands. Each dongle links to its live raw view at `/admin/radios/<device>` |
| Weather | `/admin/weather` | Units, week-ahead source. Advanced: refresh interval |
| Sky and nature | `/admin/nature` | eBird key and bird radius, iNaturalist, rocket launches, weather balloons, Starlink; a "Nearby happenings" group for earthquakes and traffic. Advanced: report hold, days back |
| Where the board is | `/admin/location` | Current place, time zone, the move form, "Use this device's location", the airports and rail lines found (read only) |
| Lookups and photos | `/admin/lookups` | AeroAPI key, photo cache days. Advanced: route sanity distance. A "Keys" card lists every key with set / not set and a link to its page |
| Advanced | `/admin/advanced` | Test the screen (the simulate buttons), on and off switches for the extra sources, the config file path and the list of things still edited by hand, a link to the engineering view at `/` |

Rules for the split: a page's basic rows are the ones a person changes in the
first week (how far, how high, how long); anything with "poll", "interval",
"sanity", "dB" or "cache" in it is advanced and sits in a closed `<details>` at
the bottom of its own page ("Advanced, 5 more settings"). A key stays with the
feature it unlocks. The three `events.*` timings move to the page of the thing
they time. Nothing is removed and every tunable keeps its yaml home.

## 2. The landing page: what the board is doing now

Before any setting, five cards, filled server side and refreshed by a small poll
of `/admin/status.json` every 5 seconds (no page reload):

1. **Board**: online or offline (last publish within 15 s), up since, the board's
   name. Offline is the only red thing on the page.
2. **Where**: the place label, the time zone, "4 airports, 2 rail lines", link to
   Where the board is.
3. **Radios**: one line per dongle with the state dot and words that already
   exist (`STATE_DOTS`, `STATE_WORDS`), or "No dongles: public feeds and the
   Amtrak tracker", link to Ships and radios.
4. **Last pass**: the title and subtitle of `env.last` and how long ago, or
   "Nothing yet since the board started". Below it, "On screen now: 2 tiles" or
   "Quiet".
5. **The screen**: the kiosk URL as text, a QR code of it, and a two-line "open
   this on the tablet, then Share, Add to Home Screen". The URL is built from the
   request's `Host` header (`http://board.local:8080/kiosk`), so whatever name
   the phone reached the board by is the name on the QR code. The https variant
   is listed under it for the location feature.

Then the section cards, each with its icon, title and one line of current values
in prose ("within 3 nm, below 10,000 ft, heads-up 5 min"), reusing `_group_note`
style sentences. The cards are the navigation on a phone; on a desktop the same
list is also the sidebar.

```
+------------------------------------------+   phone, 390 px
| [mark] LOOKOUT            Lookout!   (i) |
| Home  Screen  Aircraft  Trains  Radios > |   scrolling chip row, sticky
+------------------------------------------+
| BOARD                     * online       |
| up 3 days 4 h                            |
+------------------------------------------+
| THE SCREEN                               |
| http://board.local:8080/kiosk            |
| [ QR ]  Open on the tablet, then Share,  |
|         Add to Home Screen.              |
+------------------------------------------+
| WHERE          Cary, North Carolina      |
| America/New_York, 5 airports, 2 lines  > |
+------------------------------------------+
| RADIOS         * LKOUT001 aircraft  Lis- |
|                * LKOUT002 trains    Quiet|
+------------------------------------------+
| LAST PASS      SWA3012 to Baltimore      |
| 12 min ago     On screen now: quiet      |
+------------------------------------------+
| Aircraft   within 3 nm, below 10,000 ft > |
| Trains     Amtrak at CYN, 2.5 nm        > |
| Screen     birds by day, 2 tiles        > |
| ...                                       |
+------------------------------------------+
```

## 3. Per-setting presentation

Labels become plain words with the unit moved out of the label and onto the
control ("Aircraft radius (nm)" becomes "How far out to watch" with "nm" in the
field's suffix and a preview under it). Help stays, in a smaller line under the
control, and the kiosk-style capital section headings carry the page.

Control per kind, chosen by the metadata (section 6):

| Setting shape | Control | Example |
|---|---|---|
| `bool` | Toggle switch (`role="switch"`), the label on the left | Running timer, Santa |
| 2 to 4 choices | Segmented control (radio group) | Units, public feed while the radio listens, third panel |
| 5 or more choices | Select, with the existing labels | Week-ahead source, time zone |
| `multi:` | Checklist of toggle rows, each with its sentence | Show between passes |
| Number with a range | Slider plus a number box, unit suffix, and a live preview line | Radii, ceiling, times |
| Number without a range | Number box with minus and plus steppers | Days back, tiles at once |
| `int_or_none` | Number box with a "No ceiling" toggle that blanks it | Altitude ceiling |
| `secret` | Password box with a "Set" or "Not set" badge and a "Remove" toggle (saves an empty value; today blank only keeps the key) | API keys |
| `text` | Text box | Board name, station code |

The preview line is the "what this means" in words, recomputed as the slider
moves, from a small table of formatters in `admin.js` keyed by `data-preview`:

- `distance_nm`: "about 3.5 miles, 5.6 km; an airliner on approach covers it in
  about 80 seconds".
- `distance_km` and `distance_mi`: the other two units.
- `altitude_ft`: "about 3,000 m; airliners cruise at 30,000 to 40,000 ft".
- `seconds`: "2 minutes", "1 hour 30 minutes".
- `minutes`: "5 minutes of warning".
- `db`: "lower if trains show late, higher if they show while still far off".

A setting at 0 that means off shows "Off" in the preview instead of a number.

Branding, all local files under `board/static/brand/`:

- A mark: a simple cyan ring with an amber sweep line, as `mark.svg`. Used
  inline in the header, as the favicon (`<link rel="icon">`), and as a 180 px
  PNG (`icon-180.png`, committed, made once with Pillow) for the iPad's home
  screen icon. Today no page has any icon, so the iPad's icon is a screenshot.
- The wordmark is the word LOOKOUT in the kiosk's capital letter-spaced style in
  amber; the configured board name (`display.name`, "Lookout!") sits beside it
  in white. The kiosk, the debug page and every admin page share the head tags.
- Palette and type copied from `kiosk.html` into CSS variables: `--amber
  #ffb000`, `--cyan #00c8dc`, `--green #28dc50`, `--magenta #e646c8`, `--red
  #f03c3c`, `--grey #8a8a8a`, `--dim #555`, background `#000`, cards `#0d0d0d`,
  raised `#141414`, borders `#222` and `#333`. System font stack, 16 px body on
  the phone (no iOS zoom on focus), 15 px on the desktop, 13 px help, 11 px
  letter-spaced capitals for card headings, 22 px page titles.

Colour meaning is the kiosk's: amber for values, cyan for links and the active
nav item, green for saved and listening, yellow for "needs attention", red only
for offline and a failed save.

```
+------------------------------------------+   phone, 390 px
| < Home                 AIRCRAFT          |
| An aircraft gets a tile while it is      |
| within 3 nm and below 10,000 ft. One     |
| lined up on the board gets its tile up   |
| to 5 minutes early, with a countdown.    |
+------------------------------------------+
| How far out to watch                     |
| [=====o----------------]  [ 3.0 ] nm     |
| about 3.5 miles, 5.6 km; an airliner on  |
| approach covers it in about 80 seconds   |
| Trigger when an aircraft is within this  |
| distance of the location.          saved |
+------------------------------------------+
| Ignore aircraft above      (o) No ceiling|
| [=========o------------]  [10,000] ft    |
| about 3,000 m; airliners cruise at       |
| 30,000 to 40,000 ft                      |
+------------------------------------------+
| Warn me before an arrival                |
| [====o-----------------]  [ 5 ] min      |
+------------------------------------------+
| Military aircraft from this far          |
| [==========o-----------]  [ 25 ] nm      |
+------------------------------------------+
| > Advanced (7 more settings)             |
+------------------------------------------+
| Changes apply on the board within a few  |
| seconds. No restart.                     |
+------------------------------------------+
```

## 4. Save behaviour

Save on change, one field at a time, with a visible saved state. Reasoning: the
hot reload already applies every save within seconds, so a page-wide Save adds a
step and a doubt ("did it take?"); a person on a phone changes one thing and
wants to look at the board. Mechanics:

- Every control posts itself on `change` (not on every keystroke: a number box
  posts on blur or Enter, a slider when released) to `POST /admin/set` as form
  data, `name=value` (the multi checklist posts all its ticked values). The
  server validates that one field with the same code path as today
  (`_parse_settings` taught to take a subset), writes it with `save_settings`,
  calls `reload_if_changed`, and answers JSON: `{"ok": true, "shown": "3",
  "summary": "<the page's intro sentence, re-rendered>"}` or `{"ok": false,
  "message": "Use a number, like 2.5"}`.
- The field shows a green "saved" word for two seconds, the page intro sentence
  updates in place (so the person reads the effect of the change in prose), and
  a pill in the header reads "Saved. The board applies it within a few seconds."
  The pill is an `aria-live="polite"` region.
- On an error the field gets a red border, the message in plain words under it,
  and the control keeps the typed value so it can be fixed. Messages are written
  per kind, not from exceptions: "Use a whole number", "Pick one of the choices",
  "Unknown time zone", "Must be between 0.5 and 15 nm".
- Without JavaScript the page is still a form with one Save button per page
  (the `<button>` is hidden by `admin.js` on load), posting to `/admin/<page>`
  and redirecting back with `?saved=1`. Same parser, same writer.
- The move form stays a full POST with a redirect (it takes seconds and changes
  several sections); the button shows "Finding airports and rail lines..." while
  it runs. The receivers table keeps its explicit "Save receivers" button too:
  one dongle's change can restart decoders and the person should mean it.

The hot-reload promise is said once per page, in the footer and in the saved
pill, not under every field.

## 5. Layout, theme, accessibility

- Phone (under 720 px): one column, the header with the mark, wordmark and board
  name, then a sticky row of section chips that scrolls sideways, the active one
  cyan. Cards are full width with 16 px padding. Controls stack: label, control
  row, preview, help. Touch targets 44 px high. Sliders are full width with the
  number box to the right.
- Desktop (960 px and up): a 220 px left sidebar with the section list and the
  status summary at its foot, content column up to 760 px, landing cards in a
  two-column grid. In between, the sidebar collapses to the chip row.
- Dark theme only, matching the board; `color-scheme: dark` so native controls
  (select, number spinners) render dark too.
- Every control has a `<label for>`; help text is tied with `aria-describedby`;
  the segmented control is a `fieldset` of radios with a `legend`; the toggle is
  a checkbox with `role="switch"`; focus is a 2 px cyan outline with offset on
  every interactive element, never removed. Contrast: body `#ddd` on `#000`
  (15:1), help `#9a9a9a` on `#0d0d0d` (7:1; today's `#777` on `#111` is 4:1 and
  goes up), grey values never below 4.5:1. The state dots always sit next to a
  word. `prefers-reduced-motion` turns the saved fade into a plain swap.

## 6. Technical approach

Server side, all in Python, no templating library:

- `board/render/admin.py` (new): the admin renderer moves out of `web.py`
  (`_admin_page`, `_field`, `_group_note`, `_parse_settings`,
  `_receivers_section`, `_receivers_page`, `_raw_page`, `_receivers_summary`,
  `_timezone_select`, `_mins`) unchanged in the first step, then grows the page
  functions. `web.py` keeps the handler and routes.
- `board/render/admin.html` becomes the shell only: head (favicon, touch icon,
  `/static/admin.css`, `/static/admin.js`), header, nav, `{{BODY}}`, footer.
  The receivers page stops splicing the old file at `<body>`; every admin page,
  the raw view included, is `shell(cfg, page_id, body)`.
- Metadata, extended rather than hand-written pages, in `board/config.py`:
  - `TUNABLES` and `SOURCE_TUNABLES` keep their 5-tuple shape, so sources keep
    registering rows the same way. Units leave the labels.
  - `SETTING_UI: dict[(section, key), dict]` beside `SELECT_LABELS`, the same
    keying pattern: `{"unit": "nm", "min": 0.5, "max": 15, "step": 0.5,
    "preview": "distance_nm", "zero": "off"}`. A row with `min` and `max` gets a
    slider; `unit` alone gets a suffix; nothing gets today's control.
  - `ADMIN_PAGES` replaces `SETTINGS_GROUPS`: `(id, title, icon, blurb,
    [(section, key), ...] basic, [...] advanced)`. Unlisted rows land on
    Advanced under "Other", so a new source row is never lost.
  - `sources.<name>.enabled` joins `SOURCE_TUNABLES` as a `bool` for each
    source, rendered as the on and off switch on the Advanced page. To check:
    `build_sources` already starts a source switched on by reload; the loop must
    also drop one switched off, or the switch is a lie until restart.
  - `_group_note` becomes `page_intro(page_id, cfg)`, one sentence set per page
    in current values, returned by `/admin/set` so the page updates it.
- `_field()` reads `SETTING_UI` and wraps the control with its unit, the
  `data-preview` attribute and the error slot. The receivers table calls it as
  before (no UI entry, so no change there).
- New routes: `GET /admin/<page>`, `POST /admin/<page>` (no-JS save), `POST
  /admin/set` (one field, JSON reply), `GET /admin/status.json` (a small dict:
  online, uptime, location, receivers rows, last pass, tile count, the kiosk
  URL). `/admin/receivers` and `/admin/receivers/<device>` redirect to
  `/admin/radios...` so the README's links keep working.
- The static route gains `.css`, `.js` and `.svg` with their content types and
  a short cache (`max-age=60`), still resolved inside `board/static` only.
- QR code: `segno` (pure Python, no dependencies, MIT) added to
  `requirements.txt`; `segno.make(url).svg_inline(scale=4, dark="#ddd",
  light=None)` is inlined into the page. No image, no network, no JS.
- Client side: one `board/static/admin.js` (plain ES2020, no modules needed, 200
  to 300 lines): autosave, previews, the status poll, the device-location
  handler moved out of the inline script, the receivers page's 15 s refresh
  guarded by the same dirty check as today. One `board/static/admin.css`. The
  raw view's formatter script stays inline on its page as now.
- The debug page `/` keeps the LED preview, the nearest-aircraft table and the
  events dump, loses its buttons, and gets the shared head tags and a one-line
  header linking back to `/admin`. The simulate buttons render on the Advanced
  page under "Test the screen", one button per `/simulate/<name>` the server
  offers (`aircraft`, `high`, `bird`, `train`, `eot`, and each enabled source
  with a `simulate()`), each with a sentence ("Puts a Southwest 737 on the
  approach for 45 seconds"). The POST routes do not change.

## 7. Phases

Each phase ships on its own and leaves every existing URL working.

**Phase 0: move and brand (no visible change to the form).**
Files: `board/render/admin.py` (new, functions moved from `web.py`),
`board/render/web.py` (imports, static route types), `board/static/brand/mark.svg`
and `icon-180.png` (new), head tags in `admin.html`, `kiosk.html`, `web.html`.
Verify: diff the HTML of `/admin`, `/admin/receivers` and `/` before and after
(byte-equal apart from the head tags); the favicon shows in Chrome; on the iPad,
Add to Home Screen shows the mark.

**Phase 1: the shell, the pages, the metadata.**
Files: `board/config.py` (`ADMIN_PAGES`, `SETTING_UI`, labels reworded, units
out of labels), `board/render/admin.html` (shell), `board/render/admin.py` (page
rendering, `page_intro`), `board/static/admin.css` (new), `web.py` routes.
Every setting on its page with today's controls, one Save button per page,
Advanced in a `<details>`. Verify: every `(section, key)` in `TUNABLES +
SOURCE_TUNABLES` appears exactly once across the pages (a small assertion in
`admin.py` at import); save a value on each page and read it back from
`config.yaml`; screenshots of each page at both widths.

**Phase 2: controls and autosave.**
Files: `admin.py` (`_field` wrapping, `/admin/set` handling, per-kind error
messages, `_parse_settings(form, only=...)`), `admin.js` (new), `admin.css`,
`web.py` (route). Verify: change a slider, confirm `config.yaml` changes and the
board log line "settings saved and applied"; type a bad value and see the
message; disable JS in Chrome and save with the button; screenshots of a slider
with its preview and an error state.

**Phase 3: the landing page.**
Files: `admin.py` (status cards, section cards, QR), `web.py`
(`/admin/status.json`), `requirements.txt` (segno). Verify: scan the QR with a
phone on the Wi-Fi and land on `/kiosk`; stop the board and see the card go red
within 20 s; the last pass card matches the kiosk after a simulated aircraft.

**Phase 4: location, radios, advanced, debug page.**
Files: `admin.py` (location page with the airports and rail lines list, radios
page from `_receivers_section`, raw view in the shell, advanced page with the
test buttons and source switches), `admin.js` (device location, test buttons,
the refresh guard), `web.html` (buttons out, header in), `web.py` (redirects
from the old receivers URLs), `board/main.py` (drop a source switched off on
reload, if it does not already). Verify: move the board to a test address and
back; every simulate button produces its tile on `/kiosk`; a dongle's raw view
streams inside the shell; the old `/admin/receivers` URL redirects.

**Phase 5: polish and docs.**
Keyboard-only pass (Tab order, Enter and Space on toggles and segments, focus
visible), contrast check of every colour in `admin.css`, README and
`docs/more-sources.md` updated (the `SETTING_UI` entry a source may add, the
Advanced page for simulate), this plan moved to `docs/completed/`.

**Screenshots for every phase.** A script, `scripts/admin-screenshots.cjs`, run
with the playwright already installed for doxx-www and the system Chrome:

```bash
cd ~/lookout-board
NODE_PATH=/path/to/a/project/with/playwright/node_modules \
  node scripts/admin-screenshots.cjs http://localhost:8080 ~/Desktop/lookout-admin
```

It launches `chromium.launch({ channel: 'chrome' })`, visits every admin page at
390 x 844 (phone) and 1280 x 800 (desktop), full page, and writes
`<page>-phone.png` and `<page>-desktop.png`. Review the images before calling a
phase done; the script is kept in the repo so later changes re-run it.

## 8. Open questions for the owner

1. Save on change (recommended, section 4) or one Save button per page? The
   markup supports both; the choice decides whether `admin.js` is 250 lines or
   50 and whether each field needs a saved state.
2. Should the extra sources get on and off switches on the Advanced page
   (recommended), which means the loop must stop a source on reload, or stay
   hand-edited in the file?
3. The debug page `/`: keep it as the engineering view linked from Advanced
   (recommended), or fold the LED preview into Advanced and retire `/`?
4. Branding: is "Lookout" the wordmark with the board name beside it, or should
   the configured name stand alone? And is a `/settings` alias wanted for people
   who will never guess `/admin`?
