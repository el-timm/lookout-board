<p align="center">
  <img src="docs/images/banner.svg" width="720" alt="Lookout board">
</p>

<p align="center">
  A screen that knows what is flying over, rolling past, floating by and rising tonight,<br>
  and says who it is, where it came from and where it is going, with a picture.
</p>

<p align="center">
  <a href="https://github.com/el-timm/lookout-board/actions/workflows/check.yml"><img src="https://github.com/el-timm/lookout-board/actions/workflows/check.yml/badge.svg" alt="check"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="MIT license"></a>
  <img src="https://img.shields.io/badge/python-3.12%2B-blue.svg" alt="Python 3.12 or later">
</p>

<p align="center">
  <img src="docs/images/kiosk.jpg" width="900" alt="The board on a tablet: clock, weather and nature panels on top, the nature panel showing two Barred Owls, three woodpeckers and a beetle reported nearby with when and where; below, what is next (moonset, a Piedmont train from Charlotte, sunset, a weather balloon) beside a Delta A320 arriving on runway 5L with its photo and route, and a high-flying Piedmont regional jet in the bottom bar">
</p>

The Lookout board is a small Python service and a web page. The page goes on a
tablet or a TV on the wall. The service watches free public feeds, and
optionally three cheap USB radios, for anything passing the spot you give it,
and turns each pass into a tile: callsign, airline, type, route, the picture,
the direction it is coming from, and the seconds until it is overhead. Between
passes the screen is a calm dashboard of the day: the time and the sun's arc,
the weather and any warning, what is in bloom nearby, the next train, the next
satellite pass, and the sky tonight.

It runs on a laptop in a minute with no hardware and no account. It runs on a
Raspberry Pi as a service. The display works on any browser from the last
decade, including the iPad mini 2 from 2013 it was built on.

## What it shows

**Overhead.** Every aircraft entering your zone, from the public ADS-B feeds or
from your own 1090 MHz antenna. Each one is looked up as it appears: airline
and route from the free databases, the aircraft's photo from planespotters, a
type picture from Wikipedia when there is no photo of that airframe. Landing
traffic and departures are told apart by runway, go-arounds are called, and
military aircraft lead the board at any altitude. Arrivals bound for the local
airport queue up in Next up with minutes to go. High fliers get a one-line
strip rather than a tile.

**On the rails.** Amtrak trains, live from the tracker, with the next one due
at your station. Freight trains, which publish no positions anywhere, are
heard directly: the end-of-train device on the last car broadcasts its brake
pipe pressure and motion on 457.9375 MHz, and a UHF antenna picks that up as
the train goes by.

**On the water.** Ships and boats carrying AIS, from a VHF antenna: name,
class, speed, course and destination, for a harbor, a river or a lake with
patrol boats within sight.

**In the sky.** The planets up right now with their NASA images, direction
and height. The next visible pass of the ISS, Tiangong, Hubble and the other
bright satellites, computed from Celestrak orbit data, with a sky map of the
track. Constellations drawn as they sit in the sky tonight, with the horizon,
ecliptic and equator for bearings. Rocket launches within sight, with a
countdown. Starlink trains in the days after a launch. The weather balloon
from the nearest upper-air station as it drifts over at 20 km. And on the
night of December 24, Santa.

**Around you.** Weather from Open-Meteo with the feel, wind, humidity, UV and
air quality, a 24-hour temperature curve, rain or snow in the next two hours,
National Weather Service warnings in red, and a week ahead from the model you
choose. Birds reported nearby on eBird and everything else on iNaturalist,
with pictures, in a Nature panel that never takes a tile, with a favorite
kind and a cap on the rest. Earthquakes you
might have felt. Traffic incidents from TomTom or HERE anywhere, or a regional
road feed where one covers the board (NCDOT DriveNC in North Carolina; adding
one is a single file, docs/traffic-providers.md).

**A flight you are waiting for.** Tap the corner of the screen, type a flight
number or search a route, and the board follows that flight the way a flight
tracker does, wherever it flies: a Next up row while it is hours out, then
the first tile from the moment it leaves the gate, with the route and the
track flown so far, the landing time counting down, how early or late it is,
the gate and the baggage claim. It stays up for a while after landing, then
drops to a line along the bottom. Follow a whole itinerary, remove a leg
that changed. With a FlightAware AeroAPI key (free up to $5 a month) the
schedule, gates and delays come too; without one the board follows the
flight number once it is in the air, from the public feeds.

**Everything is tappable.** A tile, a Next up row, a planet, a bird. A sheet
opens with the photo and every fact the board holds: for an aircraft, a plan
map with the runways, its trail and where it is headed; for a satellite, the
sky map; for a train or ship, its track. The sheet closes itself after a
minute, so a walk-away never leaves the board stuck.

## Settings for everyone

<p align="center">
  <img src="docs/images/settings-home.jpg" width="820" alt="The settings home page: online, a QR code for the tablet, where the board is, the three radios and their state, the last pass">
</p>

The settings pages are made for the person who owns the screen, not the
person who wrote the code. The home page says what the board is doing now and
shows a QR code for the tablet. Each thing on the board has a page: Screen,
Aircraft, Trains, Ships, Traffic, Radios, Weather, Space, Nature. Every control saves
itself as it changes and says its value in words ("within 3 nm, below 10,000
ft, heads-up 5 min"), and the running board applies it within seconds. The
config file keeps its comments, and editing it by hand works the same way.

**The board travels.** Type an address, or tap "Use this device's location"
on a phone, and the board moves: it geocodes the spot, finds the airports and
rail lines around it from OpenStreetMap, names the place, and starts watching
there. Each place keeps its own settings, the distances to watch, the Amtrak
station, the nature and traffic choices, the runway crossings, so a week of
tuning at a lake house never touches home, and coming home brings home's
settings back. Name a destination to save it; the device's location, when it
lands somewhere new, is the roaming place. The board also recognises a saved
place by the router it is behind: back on the home network it moves itself
to Home, on another saved place's network it asks on the screen, and on a
network it does not know it offers the tablet's own location, one tap on the
kiosk.

## Radios

<p align="center">
  <img src="docs/images/settings-radios.jpg" width="820" alt="The Radios page: three dongles, what each listens to, gain and ppm, and under each the state and what it has heard">
</p>

With no dongle plugged in the board runs on the public feeds. Plug in one or
more RTL-SDR dongles (the Nooelec NESDR SMArt, about $35 each) and it hears
things itself:

| Band | Antenna | Decoder | What you get |
|---|---|---|---|
| 1090 MHz | the small ADS-B whip | readsb | aircraft the public feeds cannot see, with no API in the loop |
| 457.9375 MHz | UHF | traintap | freight trains, which no feed anywhere reports |
| 162 MHz | VHF | AIS-catcher | ships and boats with AIS |

The Radios page lists every dongle it can see and lets you choose what each
listens to. It says which antenna each choice wants, shows whether anything is
decoding, and opens a live view of the raw data per receiver. A dongle that is
unplugged, or a decoder that dies, falls back to the network source on its own
and recovers when it is back. While the 1090 receiver is listening, the public
feed is asked only every 30 seconds, to add aircraft beyond the antenna's
reach; the lookups that no radio can provide (the route, the airline, the
photo) run as before. A catalog on the same page lists what else a dongle
could listen to. Everything is digital data; nothing is voice.

The exact hardware one board runs on, what we learned running it, and a
printable tray that carries the Pi, the hub and the dongles as one unit are
in [hardware/](hardware/).

## Quick start

```bash
git clone https://github.com/el-timm/lookout-board.git ~/lookout-board
cd ~/lookout-board
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp config.example.yaml config.yaml
python -m board.main
```

Then open http://localhost:8080/admin, go to Where the board is, and type your
address. The example config is a worked example for Cary, North Carolina,
under the RDU approach and beside a freight spur, so the board shows something
before you move it.

Put a way to reach you (an email address or a web page) in Contact for
lookups, on the Lookups and photos page. It goes into the User-Agent of every
lookup, and planespotters.net serves photos only to a board that names one.
Optional keys unlock more: a free eBird key for birds, a free TomTom, HERE or
DriveNC key for traffic, a FlightAware AeroAPI key for the rare route nobody
else knows.

Three pages:

- `/` is the front page: the screen view and the LED view, each with a live
  preview, and the way to the settings.
- `/kiosk` is the screen view: full screen, black, portrait or landscape,
  made to run as a kiosk. Open it on a tablet on the same Wi-Fi, scan the QR
  code on the settings home page, and Add to Home Screen gives it the Lookout
  mark as its icon.
- `/led` is the LED view: the panel frame alone, as large as the window
  allows, for a monitor.
- `/admin` is the settings. Under Advanced, Active event data shows the
  nearest aircraft the tracker can see and the active events as the board
  holds them.

## On a Raspberry Pi

```bash
git clone https://github.com/el-timm/lookout-board.git ~/lookout-board
cd ~/lookout-board
scripts/install-pi.sh            # packages, venv, config, the lookout-board systemd service
scripts/install-pi.sh --radios   # also librtlsdr, readsb, traintap and AIS-catcher
```

Copy your `config.yaml` across from the computer you set it up on (it is not
in the repository: it holds your keys and your exact location), and the
tablet opens `http://board.local/kiosk` (port 8080 works too). The full steps, the radios and
the LED matrix are in [docs/PI-SETUP.md](docs/PI-SETUP.md).

**Updates install themselves.** The board follows the branch it was cloned
from: push to GitHub, and within about ten minutes every board fetches the
change, installs it, checks that it imports, and restarts when its screen is
quiet. The settings home page shows the version that runs and whether an
update is waiting; the Advanced page sets it to automatic, tell me first, or
off. `scripts/update-pi.sh` does the same by hand over SSH.

On a Mac, `scripts/install-launchagent-mac.sh` keeps it running under launchd
the same way, and `scripts/install-radio-mac.sh` and
`scripts/install-traintap.sh` set up the radio tools with Homebrew.

## How it is built

Plain Python 3 on the standard library's HTTP server, with requests, PyYAML,
Pillow, PyEphem and segno. No framework, no build step, no database, no
cloud: the board is one process on your network, and the page it serves
loads nothing from the internet. Updates reach the screen over Server-Sent
Events, so a pass appears the second it is detected and the tablet costs
about a kilobyte a second to keep current. The screen page is written to the
2017 JavaScript an old iPad can run, and is checked at phone, tablet, laptop
and TV sizes ([docs/screens.md](docs/screens.md)).

```
board/
  sources/        one module per feed: adsb, rail, ships, birds, inaturalist, quakes,
                  launches, sondes, starlink, traffic (docs/more-sources.md for the contract)
  receivers/      RTL-SDR dongles: enumeration, the band catalog, one decoder process each
  tracker.py      zone entry and exit, dwell, cooldown, several events at once
  enrich.py       route, airline, type and photo lookups, cached
  phase.py        arriving, departing or going around, and which runway
  weather.py      Open-Meteo conditions, NWS forecast and alerts, moon phase
  sky.py          planets, bright stars, constellations overhead
  satellites.py   visible passes from Celestrak orbit data
  details.py      every fact on the tap-for-detail sheet
  render/         the HTTP server, the kiosk page, the settings pages, the LED matrix
  static/         bundled pictures, the settings stylesheet and script, the brand mark
scripts/          install and setup helpers for the Mac and the Pi
deploy/           the systemd unit
docs/             the build plan, the Pi setup, the source contract, third-party notices
```

The board knows when nobody is watching: with no screen connected for half
an hour (a setting) it slows its feed polling and pauses the photo and route
lookups, while the radios and the pass log carry on; the first screen to
connect wakes it at once.

Photos are downloaded once, downscaled, served from the board itself and kept
while in use, so regular visitors stay cached and third-party sites are not
hit on every pass. Every outside call is a free public service, named with
its terms in [docs/third-party.md](docs/third-party.md).

## License and third-party material

MIT, see [LICENSE](LICENSE). The pixel fonts, the constellation lines, the
planet and satellite pictures and the Santa map come from other people; their
sources and licenses are in [docs/third-party.md](docs/third-party.md),
together with the external tools the board runs (readsb, traintap,
AIS-catcher) and the data services it asks.
