# Lookout board: build plan

Date: 2026-12-17. The plan was written for the first board, a house in Cary,
North Carolina, under the RDU approach; that site is the worked example
throughout. Every place-specific fact it mentions lives in `config.yaml`.

**Principle: capture everything inside the radius.** Detection is only
"within N nautical miles of the address and below the ceiling", for any
aircraft: RDU traffic, the small strips nearby, helicopters, go-arounds and
diversions, overflights. Airports and rail lines are discovered from the
address and used only to word the tile ("Arriving RDU on 5L/5R", "Departing
Cox Airport", "Go-around at RDU", "Helicopter, level SW").

**Which runway.** RDU's parallels (5L/23R and 5R/23L) are 1,081 m apart at
the thresholds and ADS-B positions are good to about 10 m, so the exact
runway comes from geometry: the aircraft's cross-track distance to each
runway's extended centerline (runway ends from the OurAirports runways table,
in config). Within 400 m of one centerline and within 15 degrees of its
heading counts as established; the tile then says "on 5L" or "off 23R" and
the event latches that runway, because departures turn away from the
centerline within a mile or two. Until established, the tile shows the
configured pair ("5L/5R"). Verified 2026-12-17 on synthetic finals for both
parallels and both departure directions.

**The screen is checked at every size it is opened at.** The kiosk page is
sized from each box's smaller side with px floors on a phone; the matrix
(phone, tablet, laptop, TV, 4K), the rules and the capture script
(`scripts/kiosk-screenshots.cjs`) are in `docs/screens.md`.

**The web preview is pixelated on purpose.** It draws one block per LED at
the configured resolution, so it is an honest picture of the physical board.
Sharper text and photos come only from more panels or denser panels (for
example 128x64 at 2.5 mm pitch); change `display.width` and `height` and the
layout follows.

What discovery found around the example address (OurAirports dataset and
OpenStreetMap, 2026-12-17; distances rounded):

| Distance | What |
|---|---|
| about 3 nm S | Cox Airport (NC81), small strip |
| about 4 nm S | Apex Healthplex Heliport |
| about 5 nm SW | Deck Airpark (NC11), small strip |
| about 5 nm NE | RDU. Arrivals on 5L/5R and departures off 23L/23R cross the house. |
| about 6 nm SE | Western Wake Medical Center Heliport |
| about 1 km W | CSX D&S Spur (freight, the L615 Apex to Durham local) |
| about 3 km N | Norfolk Southern H Line main through Morrisville: NS freight plus Amtrak Piedmont and Carolinian, which have a public live tracker |
| about 6 km | CSX Aberdeen Subdivision main |

## 1. What the board does

- Dark when nothing is nearby.
- An aircraft enters the zone (within a radius of the house, below an altitude
  ceiling): the board lights up with airline, flight number, aircraft type,
  registration, origin and destination, altitude, speed, arriving or departing,
  and a photo thumbnail.
- A train is detected on the D&S Spur: the board lights up with railroad, train
  symbol, direction, and a photo.
- Two or more things at once (two aircraft, or a plane and a train) each get a
  tile. If there are more tiles than fit, the board rotates them.
- Priority (decided 2026-12-19): **military aircraft** first, at any altitude;
  then **trains, aircraft and ships** as equals, nearest first; then **birds**,
  which only fill the screen when nothing else is on. Satellite passes and
  high fliers are side content, never a reason to drop a tile.
- Each event lingers for a short time after the thing leaves the zone, then the
  board goes dark again.

## 2. Architecture

One Raspberry Pi does everything: receives aircraft signals, runs the logic,
drives the LED panels, and talks to the network over Wi-Fi.

```
  1090 MHz antenna ──► Pro Stick Plus (USB SDR) ──► readsb ──► aircraft.json (local, 1/s)
                                                                     │
  457.9375 MHz antenna ─► RTL-SDR #2 ──► traintap (EOT) ──┐          │
  162 MHz antenna ───────► RTL-SDR #3 ──► AIS-catcher ────┤          │
                                                          ▼          ▼
                                                   board.sources (aircraft, rail, ships)
                                                          │
                                                   board.tracker   zone, dwell, cooldown, N events
                                                          │
                                                   board.enrich    adsbdb, planespotters, AeroAPI (cached)
                                                          │
                                                   board.render    console (dev) / HUB75 matrix (Pi)
                                                          │
                                          Adafruit RGB Matrix Bonnet ──► 4x 64x64 HUB75 panels
```

Until the hardware arrives, `board.sources.adsb` reads the same aircraft data
from the public adsb.fi or adsb.lol API instead of the local receiver, and the
web renderer shows the board in a browser. The rest of the pipeline is identical.

### The words are decided once; each display does its own typography

`board/frame.py` turns an event into a display-neutral tile model: title,
airline, type, route, phase wording ("Arriving RDU on 5L"), stats, photo
URL, a running timer while live, and "12 min ago" afterwards. Two renderers
consume it:

- **LED panels**: the Composer paints a width x height RGB image, one pixel
  per LED, with the BDF pixel fonts rpi-rgb-led-matrix ships. An LED matrix
  is just a tiny screen; it shows exactly this image at its native
  resolution. The debugging page at `/` previews that image with an LED-dot
  overlay so you can see what the panels will show.
- **Real screens** (`/kiosk`): the browser lays the same tile model out in
  HTML at the screen's own resolution, with real fonts and the full-size
  photo. No fake pixelation. This is what a tablet, a bar LCD or a TV shows.

So the wording, the zone logic and the enrichment live in one place, and a
change there shows up on both kinds of display.

### Between events

`display.idle` chooses what the board does when nothing is in the zone:
`dark` (off), or `last_event` (the most recent event stays up, dimmed, with
its stats line replaced by how long ago it passed). Live tiles carry a
running timer since the thing entered the zone (`display.live_timer`).

### Running it without the Mac

The server has to run on something that is always on and, later, has the
ADS-B dongle in a USB port. That does not have to be the display:

- **Raspberry Pi Zero 2 W** (about $20) or any Pi, headless, running
  `board.main` as a systemd service. A tablet on the same Wi-Fi shows
  `/kiosk`. This is the normal answer, and the Pi 4 from the parts list does
  this job too before the panels arrive.
- **The tablet itself**: an Android tablet can run the server under Termux
  (Python plus `pip install -r requirements.txt`) and show its own
  `localhost:8080/kiosk`, but Android kills background processes under
  battery optimization and it cannot host the dongle. Fine for an
  experiment, not for the shelf. An iPad cannot run it at all.
- **A native Android app** is not needed: it would be a second implementation
  of the same logic for no gain while the Python server exists.
- **Hosted**: for the API-only phase (no local receiver) the server could run
  on any small VPS and the tablet point at it over the internet. That is also
  the shape a "type in your address" service for other people would take.

### Why a local ADS-B receiver instead of only an API

- Latency. The public feeds are 1 to 5 seconds behind and limited to one
  request per second. A local receiver updates every second with no limits.
- Reliability. No dependence on a third party being up or keeping the API free
  (airplanes.live started requiring a key in 2025).
- Feeding. Pointing the same receiver at FlightAware and adsb.fi costs nothing
  and raises the free AeroAPI allowance from $5 to $10 a month.
- It is a $40 dongle and a $45 antenna. Aircraft on final over the example
  house are around 2,000 ft, so an indoor antenna near a window is enough.

The public API stays as the fallback and as the development path.

### Multi-address support

Everything site-specific is in `config.yaml`: coordinates, airport, zone
radius and ceiling, the rail lines to watch. `scripts/setup_location.py`
geocodes an address with OpenStreetMap and lists the rail lines within a few
kilometers so a new user can pick theirs. Runway and approach-corridor
geometry is a later refinement; a radius plus altitude ceiling works for a
house under a final approach path.

### Receivers are the user's choice (direction set 2026-12-19)

The board must not assume which dongles are plugged in or what they listen to.
A builder may have one dongle, three, or none (public ADS-B feeds only), and
the mix changes with the location: trains at home, ships at a harbor. So the
radios become a configured list, driven from the settings page.

**Config.** A `receivers:` list in `config.yaml`, one entry per dongle:

```yaml
receivers:
  - device: "00000001"      # the dongle's serial (set once with rtl_eeprom), or its index
    listen: adsb            # what it decodes: adsb | eot | ais | atcs
    gain: auto
  - device: "00000002"
    listen: eot
```

Each `listen` value is a preset the board knows: the frequency, the decoder
process to run, the source that consumes its output, and the antenna it needs.

| Preset | Band | Decoder | Feeds | Antenna |
|---|---|---|---|---|
| `adsb` | 1090 MHz | readsb | aircraft, including military | 1090 MHz |
| `eot` | 457.9375 MHz (+ DPU 457.9250) | traintap | trains (freight) | UHF, dipole legs about 16 cm, vertical |
| `ais` | 161.975 / 162.025 MHz | AIS-catcher | ships | VHF for 162 MHz, dipole legs about 46 cm |
| `atcs` | 896 / 935 MHz | none usable on Linux yet | rail signal status (placeholder) | UHF |

One dongle takes one preset at a time: it tunes one center frequency and sees
about 2.4 MHz around it, so the two AIS channels fit together but the EOT and
HOT pair (5 MHz apart) do not.

**Settings page.** A "Receivers" section lists the dongles the Pi can see
(`rtl_test -t` or the USB serials), and for each: a dropdown of the presets, a
gain field, and a status line (listening on which frequency, packets in the
last minute, last decode time). Adding a dongle is plug it in, pick what it
listens to, save. The page also says which antenna the chosen preset wants,
since each dongle needs its own.

**Behavior.** The board starts one decoder process per receiver and stops it
when the entry is removed or the preset changes (hot reload, like every other
setting). A kind with no receiver falls back to a network source when one
exists (aircraft: the public ADS-B feeds; trains: the Amtrak tracker; ships:
none) and is otherwise simply absent, with nothing shown and nothing disabled
on screen. Public feeds and the AeroAPI route lookup stay as they are.

**Built 2026-12-21.** `board/receivers/` holds the pieces: `devices.py`
enumerates dongles through librtlsdr by USB serial (an antenna is passive and
invisible to software; the preset declares it and decoding verifies it),
`presets.py` is the catalog above plus the candidates (UAT 978 MHz, APRS,
radiosondes, 433 MHz sensors, ACARS, VDL2, HOT, NOAA SAME bursts; voice and
pagers excluded on purpose), and `manager.py` runs one decoder process per
entry from the board loop with the states absent, duplicate,
missing_decoder, starting, listening, quiet and down, restarting a dead
decoder with backoff and falling back per kind while it is down. The
Ships and radios settings page lists the dongles seen, a dropdown each,
the status line and the antenna wording. `scripts/label-dongles.sh` writes
unique serials (LKOUT001 and so on) because every dongle ships as 00000001.
With the 1090 receiver listening, the public position feeds become a
supplement asked every `aircraft.api_supplement_s` (30 s) only for aircraft
the antenna cannot hear; the radio wins for an aircraft both saw, and the
feeds come back at full cadence the moment the receiver is not listening.
Enrichment lookups (route, photo, type) are unchanged and immediate.

## 3. Aircraft data sources

| Need | Source | Cost | Notes |
|---|---|---|---|
| Positions, callsign, type, registration, operator | Local `readsb` (`/run/readsb/aircraft.json`) | free | Primary once hardware is in. |
| Positions (dev / fallback) | `https://opendata.adsb.fi/api/v2/lat/{lat}/lon/{lon}/dist/{nm}` | free, no key, 1 req/s | Verified working 2026-12-17. |
| Positions (dev / fallback 2) | `https://api.adsb.lol/v2/point/{lat}/{lon}/{nm}` | free, no key | Verified working 2026-12-17. |
| Airline + origin + destination by callsign | `https://api.adsbdb.com/v0/callsign/{CALLSIGN}` | free | Covers scheduled airline routes. Returns "unknown callsign" for many regional and charter flights (FFL1397 was unknown). |
| Aircraft type, owner, airport-data photo by registration | `https://api.adsbdb.com/v0/aircraft/{REG}` | free | Also gives a thumbnail URL. |
| Aircraft photo | `https://api.planespotters.net/pub/photos/hex/{HEX}` | free, non-commercial | User-Agent must include a contact URL or email. Credit the photographer and link back. Cache JSON up to 24 h; load images from their URLs. |
| Actual origin/destination for any flight | FlightAware AeroAPI `GET /flights/{ident}` | $0.005 per result set, first $5/month free ($10 if you feed FlightAware) | Personal tier, 10 result sets per minute. Fallback when adsbdb has no route. $5 = 1,000 lookups a month, far more than this house sees. |

Enrichment order: readsb fields (free, instant) → adsbdb (free) → AeroAPI
(cached per flight, only when the route is still unknown). Everything is cached
on disk by callsign and hex so a plane is looked up once, not every second.

adsbdb routes are keyed by callsign and airlines reuse flight numbers, so a
route can be stale (SWA3012 came back as Burbank to Sacramento while the plane
was on final to RDU). A flight in the zone must involve the configured airport,
so any route that does not is discarded and AeroAPI is asked instead.
Planespotters' terms ask that photos be loaded by the viewer's browser and
credited; the board caches the thumbnail for the LED panel (it has no browser)
and keeps the photographer credit and link in the event data.

FlightAware's position data is not needed at all; it would cost money to get
what the dongle gives for free.

## 4. Rail: what is and is not possible

The line is the CSX **D&S Spur**, the former Durham & Southern, running
Apex to Durham. It is a freight-only branch with slow track (10 to 20 mph in
railfan reports). The regular job is the CSX **L615** local, Apex to Durham
and back, Monday to Friday, usually with older GP38-2 / GP40-2 locomotives.
Nearest track to the example house: about 1 km west.

**Amtrak is the one rail source with live positions.** The Norfolk Southern
line about 3 km north carries the Piedmont (Charlotte to Raleigh, several daily)
and the Carolinian (Charlotte to New York). The public tracker at
`https://api-v3.amtraker.com/v3/trains` returns every active train with
position, heading, speed, origin, destination, next stop and scheduled versus
estimated times, no key needed. The `amtrak` detector polls it every 30 s and
raises a train event when one is within `amtrak_radius_nm` of the house, with
the real train number, route and delay on the tile. Verified 2026-12-17 with
Piedmont 78 en route to Raleigh.

**Freight railroads publish no public real-time train positions.** There is no
"FlightAware for trains" for CSX or NS freight. So the freight side is a
detection problem plus a lookup table, not an API call.

### Radio: digital data only, never voice (decided 2026-12-18)

The train receiver decodes the **end-of-train (EOT) and head-of-train (HOT)
telemetry**, not voice. Every freight train without a caboose carries an EOT
device on the last car. It transmits a short unencrypted digital packet
(1200-baud FSK) on **457.9375 MHz** about once a minute and immediately on
any change, carrying:

- the device ID (stable per unit, so the board learns which unit the L615 carries),
- rear brake-pipe pressure,
- whether the train is moving,
- marker light state and battery condition.

The locomotive's HOT unit answers on **452.9375 MHz** with its own packets,
including the arm/apply commands for an emergency brake from the rear.
Distributed-power locomotives use the same channels.

From these the board gets: a train within radio range (several miles), its
ID, whether it is moving, and from signal strength rising or falling across
packets, whether it is approaching or leaving. That is the countdown tile
for freight, the same way aircraft get one.

**Not in scope:** the railroad voice channels (around 160 to 161 MHz, crews
and dispatcher) and air traffic control voice. The board never tunes them,
never records audio, and never transmits. Receiving the telemetry is legal:
it is unencrypted and broadcast in the clear.

**Implementation (built 2026-12-21):** the `eot` receiver preset runs
[traintap](https://github.com/trickv/traintap) (GPL-3, in its own
`.venv-traintap`, installed by `scripts/install-traintap.sh`), which decodes
EOT and DPU packets natively from I/Q and appends them to a CSV; the
`EotDetector` in `board/sources/rail.py` tails that CSV and traintap's signal
log, keys detections by unit address, and emits a live detection (tier
"near") for a packet at or above `rail.eot_near_db` and a heads-up (tier
"soon") for a weaker unit getting louder. The hand-logged `/train` page was
removed the same day; mapping unit addresses to train symbols is a later
refinement from traintap's packet CSV.

### Other radio bands, asked about 2026-12-19

With a USB hub a third dongle is possible. What each band would give:

| Band | What it is | Digital? | Verdict |
|---|---|---|---|
| 161.975 / 162.025 MHz (AIS) | The marine equivalent of ADS-B: ships broadcast position, name, destination. Decoded free with AIS-catcher. | yes | **Built as the `ais` preset (2026-12-21).** Cary is about 120 miles from salt water, but the U.S. Coast Guard Auxiliary works Jordan Lake, 5 miles west, and its facility boats and some recreational craft carry Class B AIS. At 162 MHz that is line of sight, so a VHF antenna at a west window may hear the lake; harbors when the board travels are the sure case. The `ships` source takes the decoded list and gives each boat within 8 nm a tile. |
| 156.8 MHz (marine channel 16) | Coast Guard and distress voice. | no | Voice, and out of range. Never. |
| ADS-B (already have) | Coast Guard MH-60, MH-65 and C-130 aircraft from Air Station Elizabeth City fly inland and appear on ADS-B with the military flag and the operator name. | yes | **Done:** military aircraft with no operator in the databases are labeled "Military aircraft"; Coast Guard aircraft carry their operator name. |
| 160.905 / 160.515 MHz (NS road channels), 160.215 to 161.565 MHz (AAR band) | Railroad voice: crews and dispatchers. | no | Voice. Never, by the rule above. |
| 457.9375 / 452.9375 MHz (EOT, HOT, DPU) | End-of-train and distributed-power telemetry. | yes | The second dongle's job (above). |
| 896 and 935 MHz (ATCS) | Signal and switch status reports on signaled lines, decoded with ATCS Monitor. | yes | Possible third dongle later. Useful on the NS H Line (signaled) for "a train is lined through Morrisville" minutes ahead; the CSX spur is likely dark territory with nothing to hear. |
| 220 MHz (PTC) | Positive train control data. | yes, but encrypted | Nothing to decode. |

Earlier options, for the record:

1. **End-of-train (EOT) radio telemetry.** Freight trains carry an EOT device
   on the last car that transmits brake pressure and motion on 457.9375 MHz
   roughly once a minute (the head-of-train unit replies on 452.9375 MHz).
   A second RTL-SDR dongle and a UHF antenna decode it with open-source
   software (PyEOT, EOTDecode). The packet carries the EOT unit ID, which is
   stable per device, so after a few sightings the board can learn
   "EOT 12345 = L615". Range is a few miles, so this also gives a few minutes
   of warning before the train reaches the house. Cost: about $50.
2. **Audio: rejected (2026-12-18).** A microphone only hears the horn at the
   crossing, with no warning, needs to be outdoors or at an open window, and
   the horn is only audible at the house on cold days. Not a viable detector.
3. **Camera at the tracks** with a small object detector and OCR to read the
   locomotive number. Only possible with a line of sight to the track, which
   at a kilometer means a friendly neighbor or a trackside mount. Deferred.
4. **Scanner audio** of the CSX road channel transcribed with Whisper to catch
   the train symbol spoken by the crew. Fun, unreliable, deferred.
5. **ATCS Monitor** (dispatcher signal data). The spur appears to be dark
   territory under track-warrant rules, so there is likely nothing to decode.

What the board can honestly show for a train: railroad, train symbol (L615),
direction (northbound toward Durham in the morning, southbound back to Apex in
the afternoon; confirmed by the order of two detections), typical power, a
stock photo, and the time. With a camera it can also show the real locomotive
number and a live photo.

## 5. Display hardware

**Recommended: HUB75 RGB LED matrix panels driven by a Raspberry Pi 4.**

- Panels are the same modules used in commercial LED signs. They chain
  end-to-end, so a wide ticket-board shape is natural.
- The hzeller `rpi-rgb-led-matrix` library drives them from a Pi with a
  $15 Adafruit bonnet, with Python bindings. It supports the Pi 4 fully. The
  Pi 5 works through Adafruit's separate `piomatter` library, but hzeller's
  README still lists the Pi 5 as not officially supported (as of 2025-11),
  so buy a Pi 4.
- 64x64 pixels per panel at 3 mm pitch (P3) is 192 mm square. Four in a row
  give 256x64 pixels in a 768 mm x 192 mm board, which fits a 64x64 photo
  thumbnail plus three lines of text per tile, two tiles side by side. Six
  panels give 384x64 in 1152 mm, three tiles.
- A black acrylic or LED diffusion film in front turns the pixel grid into the
  "ticket board" look and hides the panels when dark.

### Lower-effort displays

The software always runs on one always-on computer with the ADS-B dongle in
it (a Pi, or the Mac). The display can be that computer or a dumb screen
pointed at it. In rising order of effort:

| Option | Cost | Build | Trade-off |
|---|---|---|---|
| **Tablet in kiosk mode** at `http://<server>:8080/kiosk` (old iPad with Guided Access, Fire HD 10 with Fully Kiosk Browser) | $0 to $140 | none | Works today. LCD black is a dim glow, not off; OLED tablets are better. 16:10 shape, so the 4:1 board sits in a band. |
| **Pi 4 + 8.8-inch 1920x480 bar LCD** (Elecrow about $65, HDMI, exactly the ticket-board shape) in Chromium kiosk | about $170 | flash an SD card, plug in HDMI | Crisp photos at full resolution or the LED look, your choice. Still an LCD. |
| **Divoom Pixoo-64** (64x64 real LEDs, Wi-Fi, onboard controller, documented LAN API; two side by side give 128x64) | about $110 to $150 each | none; the server pushes frames over Wi-Fi | Small (20 cm). A second renderer that posts the frame to the device's LAN API is a short piece of work. |
| **Tidbyt** (64x32 LEDs, Wi-Fi) | $199 secondhand | none | Company sold to Modal and stopped making hardware in late 2024; cloud still up but not something to build on. |
| **Adafruit MatrixPortal S3** (ESP32-S3 that plugs onto HUB75 panels, Wi-Fi) | $25 + panels + PSU | same panels and power supply as the Pi build, no Pi | Adafruit's own flight-tracker guide uses it. The composer still runs on a server; the board just fetches the frame. Saves the Pi, not the assembly. |
| **HUB75 panels + Pi 4** (the main plan) | $400 to $450 | panels, bonnet, power supply, frame | The real ticket-board look, dark when idle, any width. |

Alternatives considered and rejected:

- 64x32 P4 panels: wider and cheaper per meter, but 32 rows is too few for a
  photo and three text lines. Fine if the board should be text only.
- Flip-dot or split-flap: beautiful, expensive, and cannot show a photo.
- Off-the-shelf "programmable Wi-Fi LED signs": closed phone apps, text only.

## 6. Bill of materials

**Decision 2026-12-18: compact screen build, not LED panels.** The page is
native on a screen, the screen is cheaper than four panels plus bonnet and
power supply, and it needs no soldering or wiring. The LED list below stays
for reference. Everything after purchase is free: own ADS-B receiver, own
end-of-train radio receiver, and free data services; the only paid service,
FlightAware route lookups, stays inside its free allowance and can be blanked.

### Compact screen build (order this)

| Qty | Item | Approx | Amazon search / notes |
|---|---|---|---|
| 1 | Raspberry Pi 4 Model B, 4 GB | $55 to $65 | "Raspberry Pi 4 Model B 4GB". Four USB ports take three dongles without a hub; the USB hub keeps them apart and off the Pi's own noise. |
| 1 | Official Pi 4 USB-C power supply, 5 V 3 A | $10 | "Raspberry Pi 4 USB-C power supply 15W". |
| 1 | microSD card, 32 GB, A2 | $10 | "SanDisk 32GB A2 microSD". |
| 1 | Flirc or Argon NEO aluminum Pi 4 case | $15 to $20 | Passive cooling, no fan noise; or print one. |
| 1 | Display, one of: Elecrow 8.8-inch 1920x480 bar (HDMI, 4:1 ticket-board shape, about $65); official Raspberry Pi Touch Display 2, 7-inch 1280x720 (about $60, plugs into the Pi's display connector, no HDMI cable); Waveshare 10.1-inch 1280x800 HDMI (about $90, easiest to read across a room) | $60 to $90 | The layout adapts to all three. |
| 1 | FlightAware Pro Stick Plus | $40 to $46 | "FlightAware Pro Stick Plus" (sold by FlightAware). Aircraft receiver. |
| 1 | 1090 MHz ADS-B antenna, SMA male, magnetic base | $15 to $25 | "1090MHz ADS-B antenna SMA magnetic". Windowsill is enough. |
| 1 | RTL-SDR Blog V4 dongle with dipole antenna kit | $40 to $45 | "RTL-SDR Blog V4 kit". Train receiver: end-of-train telemetry on 457.9375 MHz; the kit's dipole tunes to it. |
| 2 | Short USB-A extension cables, 6 to 12 inch | $8 | Both dongles are wide; extensions keep them off each other and away from the Pi's noise. |
| 1 | Micro-HDMI to HDMI cable (bar or 10-inch display only) | $8 | The Pi 4 has micro-HDMI. |

About **$280 to $340** all in. Enclosure: 3D printed around the chosen display.

### LED panel build (reference only)


Prices are approximate US retail as of December 2026; check the links.

### Phase 1: aircraft + display

Everything below is on Amazon US except where noted; the search term is the
one to type. Prices are approximate (December 2026) and move around.

| Qty | Item | Approx | Amazon search / notes |
|---|---|---|---|
| 1 | Raspberry Pi 4 Model B, 4 GB | $55 to $65 board; $90 to $100 as a CanaKit starter kit | "Raspberry Pi 4 Model B 4GB" (CanaKit or Vilros). Pi 4, not Pi 5. The kit bundles the power supply, microSD and case below. |
| 1 | Official Pi 4 USB-C power supply, 5 V 3 A | $10 | "Raspberry Pi 4 USB-C power supply 15W". Powers the Pi only. |
| 1 | microSD card, 32 GB, A2 | $10 | "SanDisk 32GB A2 microSD". |
| 1 | Adafruit RGB Matrix Bonnet (product 3211) | $15 at adafruit.com, about $20 on Amazon | "Adafruit RGB Matrix Bonnet" (sold by Adafruit Industries). One solder blob joins the address-E jumper for 64x64 panels; no other soldering. |
| 4 | Waveshare RGB-Matrix-P3-64x64 (64x64 pixels, 3 mm pitch, HUB75) | $30 at waveshare.com, $35 to $40 on Amazon | "Waveshare 64x64 RGB LED matrix 3mm" (ASIN B0B3F7WKJ1). Buy all four from the same listing. Each ships with a HUB75 ribbon and a power lead. Six panels give 384x64. Adafruit 4732 is the same thing at $60. |
| 1 | Mean Well LRS-150-5 (5 V 30 A) or LRS-100-5 (5 V 18 A) | $30 / $22 | "Mean Well LRS-150-5". Each 64x64 panel can draw about 4 A at full white, so 16 A peak for four; the 150 gives headroom for six. Needs an AC cord with bare ends: "NEMA 5-15P to bare wire pigtail". |
| 1 | FlightAware Pro Stick Plus | $40 to $46 | "FlightAware Pro Stick Plus" (sold by FlightAware). Built-in 1090 MHz filter and amplifier, SMA female socket. |
| 1 | 1090 MHz ADS-B antenna with SMA male plug, magnetic base | $15 to $25 | "1090MHz ADS-B antenna SMA magnetic". Plugs straight into the Pro Stick; on a windowsill is enough for aircraft at 2,000 ft. FlightAware's 26-inch antenna ($45) is better but has an N connector and needs an N-to-SMA cable. |
| 1 | Enclosure: 3D-printed frame plus a dark gray acrylic front | $15 to $30 for the acrylic | "smoked acrylic sheet 2mm". Dark acrylic in front hides the panels when the board is off. Print the frame as one 192 mm segment per panel (fits a 220 mm bed) that bolt together, with end caps that house the Pi and the power supply. Each Waveshare panel has four M3 magnet holes on the back for mounting. |

Phase 1 total: roughly **$380 to $450** with four panels.

### Phase 2: trains

| Qty | Item | Approx | Notes |
|---|---|---|---|
| 1 | RTL-SDR Blog V4 dongle with dipole antenna kit | $45 | "RTL-SDR Blog V4 kit". For 457.9375 MHz EOT telemetry; the kit's telescopic dipole tunes to 457 MHz. |
| 0 | USB microphone | dropped | Audio confirmation was rejected on 2026-12-18 (no warning, and the horn only carries on cold days); the end-of-train radio does the job. |

Phase 2 total: roughly **$60 to $85**.

## 7. Phases

1. **Laptop prototype** (this repo today): public ADS-B API, console board,
   adsbdb + planespotters enrichment, multi-event tracker. Proves the zone
   tuning (radius, ceiling, linger, cooldown) against real traffic.
2. **Hardware display**: Pi 4, bonnet, panels; `render/matrix.py`; a small
   phone-friendly web page showing the same frame for debugging.
3. **Local receiver**: readsb on the Pi, feed FlightAware and adsb.fi, switch
   the source to local, AeroAPI fallback with the feeder credit.
4. **Trains**: EOT decoder on a second dongle (done, traintap), L615 lookup
   table, learn EOT IDs over time. Audio confirmation was dropped.
5. **Polish**: enclosure, brightness by time of day, quiet hours, a rail and
   aircraft history log, and the address setup wizard for other builders.

## Sources

- [airplanes.live API guide](https://airplanes.live/api-guide) (now requires a key)
- [adsb.fi open data API](https://github.com/adsbfi/opendata/blob/main/README.md)
- [adsbdb public API](https://github.com/mrjackwills/adsbdb)
- [Planespotters photo API terms](https://planespotters.net/photo/api)
- [FlightAware AeroAPI tiers and per-query fees](https://www.flightaware.com/aeroapi/)
- [FlightAware Pro Stick Plus](https://flightaware.com/adsb/prostick/)
- [hzeller rpi-rgb-led-matrix](https://github.com/hzeller/rpi-rgb-led-matrix)
- [Adafruit RGB Matrix Bonnet](https://www.adafruit.com/products/3211)
- [Waveshare RGB-Matrix-P3-64x64](https://www.waveshare.com/rgb-matrix-p3-64x64.htm) ([Amazon listing](https://www.amazon.com/Matrix-4096-Individual-Adjustable-Pitch/dp/B0B3F7WKJ1))
- [Mean Well LRS-100-5 (5 V 18 A)](https://bravoelectro.com/lrs-100-5.html)
- [Adafruit: RGB matrix panels with Raspberry Pi 5 (piomatter)](https://learn.adafruit.com/rgb-matrix-panels-with-raspberry-pi-5)
- [PyEOT end-of-train decoder](https://github.com/ereuter/PyEOT)
- [rtl-sdr.com: decoding HOT, EOT and DPU train data](https://www.rtl-sdr.com/decoding-hot-eot-dpu-train-data/)
- [rtl-sdr.com: isTRAIN crossing detector](https://www.rtl-sdr.com/?p=66425)
- [Durham and Southern Railway (Wikipedia)](https://en.wikipedia.org/wiki/Durham_and_Southern_Railway)
- [CSX Florence Division timetable 2005 (D&S Spur rules)](http://www.multimodalways.org/docs/railroads/companies/CSX/CSX%20ETTs/CSX%20Florence%20Div%20ETT%20%234%201-1-2005.pdf)
- [Broadcastify: CSX/NS Research Triangle feed (lists L615 Apex to Durham)](https://www.broadcastify.com/listen/feed/38785)
- [RailPictures: L615 at Apex](https://www.railpictures.net/photo/810719)
- [RadioReference: North Carolina railroad frequencies](https://www.radioreference.com/db/aid/1845)

### iNaturalist (`board/sources/inaturalist.py`)

- Feed: [iNaturalist API v1](https://api.inaturalist.org/v1/docs/) `GET /observations` around the location, with photos, for the iconic taxa in `sources.inaturalist.taxa` (everything but birds by default; eBird has those). Free, no key.
- Terms: the [API recommended practices](https://www.inaturalist.org/pages/api+recommended+practices) ask for a User-Agent naming the application, at most about one request a second and 10,000 a day, and no bulk harvesting; the board sends one request every `poll_s` (15 min by default, about 100 a day). Photos are the observers' own, credited by login and license; the card links to the observation page.
- Shown: one card per observation in the Nature panel (the Birds panel, by day; sightings are not shown by night), merged with the eBird reports by observation time: common name, scientific name, "Seen today 10:40am, 1.3 mi N", the place at neighborhood grain, the observer's photo, and a tap sheet with the observer, quality grade and license. Observations with obscured or missing coordinates are skipped.

### Earthquakes, USGS (`board/sources/quakes.py`)

- Feed: [USGS FDSN event web service](https://earthquake.usgs.gov/fdsnws/event/1/) in GeoJSON, the last day within `radius_km` of the location at `min_mag` and up. Free, no key, no stated per-client limit; the board sends one request every `poll_s` (2 min by default).
- Shown: a tile for `hold_min` after the quake, counting up from the quake time: "Magnitude 3.4 earthquake", distance and bearing, the USGS place, depth and local time. A quake within the felt radius (about 10^(0.5 M + 0.5) km) leads the board as "Felt here" in the arrival tone; farther ones say "Too far to feel" in the info tone. The picture is a bundled seismograph trace; the tap sheet carries the magnitude, depth, time, felt rule, tsunami flag and the USGS event page. `POST /simulate/quakes` injects a magnitude 3.4 quake 20 km away.

### Rocket launches, Launch Library 2 (`board/sources/launches.py`)

- Feed: [Launch Library 2](https://ll.thespacedevs.com/docs/) by The Space Devs, `launch/upcoming/` in detailed mode. Free, no key, 15 requests an hour on the free tier (the [API tiers](https://thespacedevs.com/llapi) page); the board asks every `poll_s` (30 min by default) and backs off to an hour after a 429. Data is CC BY-NC-SA; the launch pictures are the feed's own and are cached like every other photo.
- Shown: a launch from a pad within `max_km` whose NET is inside `horizon_days` goes into Next up and the bottom strip as "Antares from Wallops Island" with the direction to look and whether it is a night launch (Sun more than 6 deg down here at the NET, by PyEphem). Placeholders dated to a month or a quarter are skipped until the NET firms up to a day. From ten minutes before the NET to fifteen after, a tile counts down to liftoff then up from it ("Lifting off now: look NE"). The tap sheet carries the mission, rocket, provider, pad, distance and bearing, window, status, weather probability and the Launch Library page. `POST /simulate/launches` injects an Antares from Wallops eight minutes out.

### Weather balloons, SondeHub (`board/sources/sondes.py`)

- Feed: [SondeHub](https://sondehub.org/) `sondes` (positions reported by amateur receivers, within a radius, heard in the last 20 minutes), `sites` (the station list, once a day into the cache) and `sondes/site/<station>` (which sondes a station launched, asked only when a balloon is about to be shown, cached ten minutes). Free, no key, no stated limit; the project asks third parties to be gentle, so one request every `poll_s` (2 min by default). Data is CC BY-SA.
- Shown: a radiosonde within `radius_km` gets a tile when it is within `near_km`, or above 15 km and drifting this way: "Weather balloon 26056388", distance and bearing, altitude in feet, climbing or descending, and the launch site when one of the nearest official stations claims the serial ("launched from NWS Greensboro" for the example house). The picture is a bundled drawing of a balloon and its sonde box. With `launch_schedule` on, the next release from the nearest official station in SondeHub's site list (its sounding hours less an hour; for the example house NWS Greensboro at 11:00 and 23:00 UTC, 100 km west) sits in Next up with the station, distance and bearing worked out from the configured location; the balloon usually passes an hour or so later, 15 to 30 km up. `POST /simulate/sondes` injects a balloon 12 km NW at 18 km.

### Traffic incidents, NCDOT DriveNC (`board/sources/traffic.py`)

- Feed: [DriveNC Events API](https://www.drivenc.gov/help/endpoint/event), `GET https://www.drivenc.gov/api/v2/get/event?key=<developer key>` (JSON by default, `format=xml` optional). Every current event statewide in one list; no spatial filter, so the board filters by distance. The older TIMS endpoint (`eapps.ncdot.gov/services/traffic-prod/v1/incidents`) now only answers with a pointer to that page (since 2026-05-27) and `tims.ncdot.gov/tims/API` is gone. The site's own map uses undocumented marker endpoints (`/map/mapIcons/Incidents`: ids and coordinates only); the board does not use them.
- Terms and limits: a developer key is required and free ([developer page](https://www.drivenc.gov/developers/doc): sign up for a DriveNC account, log in, request the key there). Throttling is ten calls a minute; the board sends one request every `poll_s` (2 min). Without a key the API returns `{"message": "Invalid Key"}`, the source shows nothing and logs one warning an hour. The WZDx work-zone feed (`/api/wzdx`) needs the same key.
- Fields: `ID`, `SourceId`, `Organization`, `RoadwayName`, `DirectionOfTravel`, `Description` ("Crash on I-73 Northbound near Black Ankle Road. 1 Right lane closed."), `Reported`, `LastUpdated`, `StartDate`, `PlannedEndDate` (Unix seconds), `LanesAffected`, `Latitude`, `Longitude`, `LatitudeSecondary`, `LongitudeSecondary`, `EventType` (roadwork, closures, accidentsAndIncidents), `EventSubType` (free text), `IsFullClosure`, `Severity`, `Comment`, `EncodedPolyline`, `Restrictions` (width, height, length, weight, speed), `DetourPolyline`, `DetourInstructions`, `Recurrence`, `RecurrenceSchedules`, `MajorEvent`, `County`, `OriginalEventType`.
- Shown: a tile for each event within `radius_mi` (5) while the feed lists it (and 10 min after): "Crash on I-540", the road, direction and cross street from the description, distance and bearing, lanes affected, "Started 12 min ago" or "Expected to clear by 5:40pm", counting up from the start time, yellow for crashes and closures, teal for roadwork and the rest. The picture is a bundled night road with a warning triangle; the tap sheet carries every field above in plain words. Scheduled roadwork that has not started is skipped. `POST /simulate/traffic` injects a crash on I-540 two miles north-east.

### Starlink trains, Celestrak (`board/sources/starlink.py`)

- Feed: Celestrak GP elements for the [last 30 days' launches](https://celestrak.org/NORAD/elements/gp.php?GROUP=last-30-days&FORMAT=json) in JSON (about 60 KB), plus one [SATCAT](https://celestrak.org/satcat/records.php?INTDES=2026-256&FORMAT=JSON) lookup per batch for the launch date, cached for good. Free, no key. JSON rather than TLE because objects cataloged since 2026 have six-digit catalog numbers and Celestrak returns "No GP data found" for them in TLE format; this is also why the `starlink` group and the supplemental `sup-gp.php?FILE=starlink` set (checked 2026-12-20) stop at launch 2026-159 of July and cannot show a fresh batch. The JSON elements are formatted into TLE lines for PyEphem with the catalog number folded to five digits.
- Terms and limits: Celestrak asks that element sets not be fetched more often than every 2 h; the board fetches at most every 6 h, keeps the file under `enrich.cache_dir` and uses it however old when a fetch fails. Passes are recomputed every 30 min.
- Shown: the newest batch (highest launch number among STARLINK objects) launched within `max_age_days` (10; the group covers 30 at most). Each of its satellites gets the same visibility test as the other satellites (above 10°, peak at least 15°, sunlit while the Sun is 6° down), and passes of the batch that start within 20 min of each other are one train: "Starlink train (24 satellites)", "SW to NE, up to 48°, a string of lights", in Next up and the bottom strip from the first satellite's rise to the last one's set, with a tap sheet giving launch date, count, altitude, rise, peak and set with directions, and a brightness note. On 2026-12-20 the newest batch was 2026-256 (26 satellites, launched 2026-11-13, at 348 km), 37 days old: outside the window, so nothing was listed; the pass machinery was checked against it directly. `POST /simulate/starlink` injects a train 6 min from now.

### Followed flights (`board/flights.py`)

- What: a flight someone at home is waiting for (a family member's inbound leg, a whole itinerary), followed from the kiosk's corner button or the Aircraft settings page, by flight number for a day or by searching a route. Kept in `.cache/flights.json` across restarts; auto-removed three hours after landing, or a day and a half after a departure that never happened.
- Feeds: [FlightAware AeroAPI](https://www.flightaware.com/aeroapi/) (the key on the Lookups page; Personal tier $5 a month free, $0.005 per status call, $0.02 per schedule search, 10 result sets a minute) for the schedule, gates, delays, the estimated landing and the route search; [adsb.lol](https://api.adsb.lol/) and [adsb.fi](https://github.com/adsbfi/opendata) `/v2/callsign/` for the position every 30 s while it flies, free; [adsbdb](https://github.com/mrjackwills/adsbdb) for a flight number's ICAO callsign, airline and usual route; the cached OurAirports file for codes, names and coordinates. AeroAPI's own position only when the feeds have not seen the aircraft for ten minutes (over the ocean). Every AeroAPI call goes through one helper that counts the month (`.cache/aeroapi-usage.json`, shown on the Lookups page). Cadence: status every 30 min while the departure is far, every 10 min within two hours of it and in the air, every 5 min taxiing, in the last twenty minutes and after landing; about 50 calls, a quarter, for a three-hour flight followed six hours ahead.
- Without a key: a flight number is resolved through adsbdb and the public feeds are watched; the tile appears once the aircraft is in the air, with position, speed and distance to go, and landing is judged from the feed (low near the destination, then gone). No times, gates or searches.
- Shown: a Next up row while scheduled (departs, lands, a delay); the first tile from `flights.tile_before_min` (30) before it leaves the gate (the departure counting down, the gate), kept from the gate on (priority above military, never rotated out) with the route map (the great circle dashed, the way flown solid, the aircraft, both airports, the house when inside the box), "Lands 5:42pm in 48:12, 8 min early", the gate and the baggage claim; after landing the tile stays `flights.landed_hold_min` (30 min), then a line in the bottom bar. The same aircraft passing the house gets no second tile. The tap sheet holds every fact; the dialog and the Aircraft page share the list. `POST /simulate/flight` runs the whole life cycle in about four minutes.

### Lightning, Blitzortung: not implemented (`board/sources/lightning.py` is a stub)

- Finding: there is no free, terms-compliant lightning feed for a non-participant, so the source is a stub that shows nothing and stays `enabled: false`.
  - [Blitzortung.org terms](https://www.blitzortung.org/en/contact.php): "The use of our raw lightning data is allowed only to the participants of the project or to those we explicitly have allowed it"; the site's data is "provided only for private and entertainment purposes"; it "is not allowed to use our lightning data for storm warning systems". The [compendium](https://www.blitzortung.org/en/compendium.php): "It is not the intention of the project to publish raw data, to provide access to raw data, or to market raw data to others"; "A commercial use of data from Blitzortung.org is prohibited". Participants get the raw data at `data.blitzortung.org/Data/Protected` with their station login and may use it for anything non-commercial.
  - map.blitzortung.org's page is fed by WebSockets (`ws1`, `ws5`, `ws7`, `ws8.blitzortung.org`) carrying a deliberately obfuscated, LZW-packed stream with no documented API. Reading it from the board would be the raw-data access the terms reserve for participants, so no scraper was written.
  - [LightningMaps.org](https://www.lightningmaps.org/about) shows the same network's data, licenses only its CC BY-SA map images, and forbids including "the real-time maps, the Google map or other raw lightning data in external websites". No API.
  - The Home Assistant Blitzortung integration ([README](https://github.com/mrk-its/homeassistant-blitzortung)) relays strikes through an MQTT broker its author runs and pays for, for that integration only; the README notes the Blitzortung policy that third-party apps must serve their own clients from their own servers. Not a public API.
  - NOAA's GOES Geostationary Lightning Mapper is public domain but arrives as netCDF on AWS (`noaa-goes19`, `GLM-L2-LCFA`, 20 s files) and would need netCDF/HDF5 libraries the project does not carry. Commercial feeds (Vaisala, Earth Networks, Xweather) are paid.
- Alternatives: a Blitzortung System Blue receiver kit (about 300 USD with antennas, ordered through the project's forum and assembled by hand) makes the house a participant with raw-data access; the stub's docstring records the intended tile (kind `lightning`, "Lightning 8 mi SW", strikes in the last 10 min, "Storm approaching" from the trend of the nearest strike) so it can be finished then. Until then the NWS alerts the board already shows cover severe storms.

### APRS on 144.39 MHz (later, hardware)

- What it is: amateur radio position packets (APRS, AX.25 at 1200 baud) on the North American channel 144.390 MHz: cars and trucks of licensed hams, home weather stations, high-altitude balloons, SOTA hikers, and digipeaters. Digital data only, which keeps to the project's radio rule; no voice is ever decoded.
- What the board would show: "Ham station K4ABC, 1.2 mi NW, heading S at 35 mph" as a tile while a mobile station is within the radius, a weather station's wind and rain nearby, and a balloon ("student balloon at 24,000 m, 40 mi W, climbing") in Next up as it drifts over. The tap sheet would carry the callsign, comment, symbol, course, speed, altitude and the path it was heard through.
- What it needs: an RTL-SDR dongle of its own tuned to 144.39 MHz (the ADS-B dongle is busy at 1090 MHz), a 2 m antenna, and [direwolf](https://github.com/wb2osz/direwolf) decoding to a KISS or AGW socket the board reads; aprs.fi's API is the same data over the internet (needs a key, requires attribution, and the terms forbid automated polling faster than every few minutes), useful to check the decoder. Reception only, no license needed.

### Drone Remote ID (later, hardware)

- What it is: since 2024 the FAA's Part 89 requires most drones to broadcast Remote ID: the drone's serial or session id, its position, altitude, speed and the operator's position, over Wi-Fi Beacon or Wi-Fi NAN and Bluetooth 4 and 5 advertisements (the ASTM F3411 format). Digital, open, and sent in the clear for anyone within a few hundred meters.
- What the board would show: "A drone 300 m north, 40 m up, flying W at 12 m/s", the operator's distance and bearing, the aircraft's make where the serial prefix gives it away, and the time it has been up; a tile while it is within the radius, with a tap sheet of every field broadcast.
- What it needs: the Pi's own Wi-Fi and Bluetooth radios in monitor mode (so a second Wi-Fi adapter if the Pi is on Wi-Fi), an [OpenDroneID](https://github.com/opendroneid) receiver such as the opendroneid-core-c based sniffers or the Python `dronesniffer` tools, and a line-of-sight window: Bluetooth 4 reaches about 100 m, Wi-Fi Beacon and Bluetooth 5 long range several hundred. No license; receive only.
