# Lookout board

A flat, wide LED "ticket board" that stays dark until an aircraft flies overhead
or a train passes nearby, then lights up with who it is, where it came from,
where it is going, and a picture.

Built first for one house in Cary, North Carolina, under the RDU approach and
next to a CSX freight spur, but every location-specific fact lives in
`config.yaml` (which is not in the repository), so anyone can point it at
their own address. `config.example.yaml` keeps that first house as a worked
example.

## Status

Prototype. Runs on a laptop against free public ADS-B feeds, or with RTL-SDR
dongles plugged in for aircraft, freight trains and ships heard directly off
the air. No hardware required to start. See [docs/BUILD-PLAN.md](docs/BUILD-PLAN.md)
for the architecture, the parts list, and the phased plan.

## Quick start (laptop, no hardware)

```bash
git clone https://github.com/<you>/lookout-board.git ~/lookout-board
cd ~/lookout-board
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp config.example.yaml config.yaml      # then edit location + zones, or use the settings page
python -m board.main                    # web view at http://localhost:8080/
```

Put a way to reach you (an email address or a web page) in `enrich.contact`,
on the Lookups and photos settings page or in the file: it goes into the
User-Agent of every lookup, and planespotters.net serves photos only to a
board that names one.

Three pages:

- `/` is the engineering view: the screen view embedded, a preview of the LED
  frame (one block per LED), the nearest aircraft the tracker can see and the
  active events.
- `/kiosk` is the board for a real screen: full-screen, black background,
  native fonts and the full-size photo, portrait or landscape. Open it on a
  tablet on the same Wi-Fi (`http://<this machine>:8080/kiosk`) and pin it
  with Guided Access or a kiosk browser. The settings home page shows this
  address as a QR code to scan, and Add to Home Screen gives it the Lookout
  mark as its icon.
- `/admin` is the settings. The home page says what the board is doing now
  (online, where, the radios, the last pass) and then one page per thing on
  the board: Screen, Aircraft, Trains, Ships, Radios, Weather, Space,
  Nature, Where the board is, Lookups and photos, Advanced. Every control
  saves itself as it changes, with the value said in words, and the running
  board applies it within a few seconds; the file keeps its comments. Advanced
  has the switches for the extra feeds and the buttons that put a fake pass
  on the screen. Editing config.yaml by hand works the same way.
- Birds (eBird reports nearby) are not passes and never take a tile. The
  third top panel is theirs: by default birds by day and the sky by night,
  or the sky all day for a board with no eBird key (`display.panel3`).
- More feeds, each a module under `board/sources/` on one contract
  (`docs/more-sources.md`) and switched on under `sources:` in config.yaml:
  iNaturalist sightings (plants, insects, fungi and the rest, merged with the
  birds into "Nature nearby"), USGS earthquakes (a tile, leading the board
  when it could be felt here), rocket launches within sight (Launch Library,
  a countdown in Next up and a tile around liftoff), NWS weather balloons
  (SondeHub, a tile when one drifts near), NC DOT traffic incidents (a free
  DriveNC developer key goes in the settings), and Starlink trains in the
  days after a launch. Lightning has no free, terms-compliant feed; see the
  build plan. Each has `POST /simulate/<name>` for a fake one.
- Moving the board: type an address on the settings page, or tap "Use this
  device's location" on a phone. Browsers only share a location with a secure
  page, so the same pages are also served at `https://<this machine>:8443/`
  with a self-signed certificate made on first start (accept it once on the
  phone). A typed address always wins over the device's location.

Everything on the screen can be tapped: a tile, a Next up row, a Sky card,
the Weather or Now panel, a bird or constellation in the column. A sheet opens
with the photo and every fact the board holds for it (for an aircraft: route,
altitude, speed, heading, squawk, position, data source, photo credit, and so
on). Tapping anywhere closes it, and it closes itself after a minute so a
walk-away never leaves the board stuck. The rows come from `board/details.py`.

On a screen the top strip is always the environment, in three panels:

- **Now**: the clock (coloured by day, twilight, night), the date, sunrise and
  sunset, and a moon drawn at its real phase.
- **Weather** (Open-Meteo, no key): condition icon, temperature coloured by
  feel, feels-like, a wind arrow, humidity, today's high, low and rain chance;
  then any National Weather Service warning in red, rain or snow expected in
  the next two hours, the UV index by day, and the air quality index.
- **Sky**: by day, the sun's arc across the sky with its position now, how
  much daylight is left and when golden hour starts; by night, the planets up
  right now with NASA images, direction and height; and the next visible
  satellite pass (ISS, Tiangong, Hubble and other bright ones, computed from
  Celestrak orbit data), or the one overhead right now.

The bottom shows the events: aircraft and trains as tiles, high-altitude
overflights as a one-line strip, and bird sightings reported nearby on eBird
(filler, with the species' picture, only when nothing is passing). When
nothing is on, it shows **Next up**, aircraft heading for the zone with
minutes to go and the next Amtrak due at the nearby station, beside stick
figures of the constellations overhead drawn as they sit in the sky right now,
with the horizon, ecliptic and celestial equator for bearings. The LED board
shows the idle content as tiles, chosen by `display.idle` (any of
`last_event`, `weather`, `sky`; empty for dark).

Photos (planespotters.net for aircraft, configured stock photos for trains)
are downloaded once, downscaled, served from the board itself, and kept while
in use: each use resets a photo's clock and photos untouched for
`enrich.photo_cache_days` are deleted, so regular visitors stay cached and
third-party sites are not hit on every pass.

## Running it on the Mac all the time

`scripts/install-launchagent-mac.sh` registers the board with launchd so it starts at
login and is restarted if it ever dies, the way systemd runs it on the Pi. Restart it
after a code change with `launchctl kickstart -k gui/$(id -u)/net.lookout.board`; remove
it with the script's `remove` argument. The board's log is `.cache/board.log`, with a
line every five minutes on what the board and each decoder weigh.

## Radios

With no dongle plugged in the board runs exactly as above, on the public
feeds. With RTL-SDR dongles it hears things itself: aircraft on 1090 MHz
(readsb), freight trains from their end-of-train radio on 457.9375 MHz
(traintap), ships and boats with AIS on 162 MHz (AIS-catcher). On a Mac:

```bash
scripts/install-radio-mac.sh            # librtlsdr (rtl_test, rtl_eeprom) and readsb
scripts/install-radio-mac.sh ais        # also build AIS-catcher, for ships
scripts/install-traintap.sh             # traintap in its own venv, for trains
scripts/label-dongles.sh                # once per dongle, one plugged in at a time
```

The board tells dongles apart by USB serial. Nooelec NESDR SMArt dongles
come with a unique one; dongles that all say `00000001` get their own from
the last script (LKOUT001 and so on), run once per dongle. Then
plug them all in, open `/admin/radios` (Radios), and pick what each
dongle listens to. The page cannot see which antenna is on which dongle (an
antenna is passive metal), so it says which antenna each choice wants and
shows whether anything is decoding. A dongle that is unplugged or whose
decoder dies shows as absent or down, and its kind falls back to the network
source until it is back: aircraft to the public feeds, trains to the Amtrak
tracker, ships to nothing.

Radio and the feeds share the aircraft work. While the 1090 receiver is
listening, the radio's positions are the board's; the public feed is asked
every 30 seconds (`aircraft.api_supplement_s`) only to add aircraft the
antenna cannot hear, for the arrivals watch, or not at all with
`api_supplement: off`. Lookups that the radio can never provide (route,
airline, the photo) run as before.

## Running it on a Raspberry Pi

Clone the repository onto the Pi and run `scripts/install-pi.sh` (add
`--radios` for the dongle tools); it installs the packages, the venv, and
the `lookout-board` systemd service from `deploy/`. `scripts/update-pi.sh`
pulls and restarts. `config.yaml` is not in the repository (it holds the
keys and the exact location), so copy it across from the computer you set
it up on. The full steps, the radios and the LED panels are in
[docs/PI-SETUP.md](docs/PI-SETUP.md).

To set up a new location from an address (geocodes it and discovers nearby
rail lines from OpenStreetMap):

```bash
python scripts/setup_location.py "123 Main St, Anytown, NC" --write config.yaml
```

## Layout

```
board/            the service: sources -> tracker -> enrich -> render
  sources/adsb.py   aircraft positions (local readsb, or public adsb.fi / adsb.lol)
  sources/rail.py   train detectors (Amtrak tracker; end-of-train radio via traintap)
  receivers/        RTL-SDR dongles: enumeration, the band catalogue, one decoder process each
  tracker.py        zone entry/exit, dwell, cooldown, multiple simultaneous events
  enrich.py         route, airline, aircraft type, photo lookups (cached)
  phase.py          arriving / departing / go-around wording, which runway
  frame.py          tile content model, idle tiles, and the LED image (pixel fonts, photo)
  weather.py        Open-Meteo conditions and forecast, moon phase
  sky.py            planets, bright stars, constellations overhead (PyEphem)
  state.py          shared state between the loop and the web server
  render/web.py     the HTTP server: /kiosk for screens, the engineering view, the settings routes
  render/admin.py   the settings pages, rendered from the metadata in config.py
  static/           bundled pictures, the admin stylesheet and script, the brand mark
  render/kiosk.html native full-screen layout for tablets and TVs
  render/console.py text board for logs
  render/matrix.py  HUB75 LED matrix renderer (Raspberry Pi)
  fonts/            BDF pixel fonts from rpi-rgb-led-matrix
scripts/          setup helpers
docs/             build plan, parts list, data-source notes
```

## Licence and third-party material

The board is MIT licensed (see [LICENSE](LICENSE)).

The pixel fonts, the constellation lines, the planet and satellite pictures
and the Santa map come from other people; their sources and licences are in
[docs/third-party.md](docs/third-party.md), together with the external tools
the board runs (readsb, traintap, AIS-catcher) and the data services it asks.
