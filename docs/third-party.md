# Third-party material

What in this repository came from somewhere else, where it came from, and
under what terms. The board's own code and documentation are the project's;
the files below are not.

## Bundled files

| Files | Source | License |
|---|---|---|
| `board/fonts/4x6.bdf`, `5x8.bdf`, `6x10.bdf`, `7x13.bdf` | The X11 "misc-fixed" bitmap fonts maintained by Markus Kuhn (the `ucs-fonts` package, https://www.cl.cam.ac.uk/~mgk25/ucs-fonts.html; `4x6` contributed by Janne V. Kujala). Copied from the `fonts/` directory of [hzeller/rpi-rgb-led-matrix](https://github.com/hzeller/rpi-rgb-led-matrix), which bundles the same files. | Public domain, as stated by the ucs-fonts package and by rpi-rgb-led-matrix's `fonts/README`. Each file's own header names its contributor. |
| `board/static/constellations.lines.json` | [d3-celestial](https://github.com/ofrohn/d3-celestial) by Olaf Frohn (`data/constellations.lines.json`). | BSD-3-Clause (see `board/static/CREDITS.txt`). |
| `board/static/planets/*.jpg` | Wikimedia Commons, one file per planet and the Moon; the page for each is listed in `board/static/planets/CREDITS.txt`. The planet images are NASA mission photographs (Mercury: MESSENGER; Venus: Mariner 10; Jupiter: Hubble OPAL; Saturn: Cassini) and a Mars image by Kevin M. Gill; the Moon is Gregory H. Revera's photograph. | As stated on each Commons page: NASA images are public domain; the Mars image is CC BY 2.0 (Kevin M. Gill); the Moon image is CC BY-SA 3.0 (Gregory H. Revera). |
| `board/static/satellites/*.jpg` | Wikimedia Commons, one file per satellite; the page for each is listed in `board/static/satellites/CREDITS.txt` (ISS from Crew Dragon, Hubble in 2009, the Tiangong station, the Terra and Aqua spacecraft models, Envisat, XRISM). | As stated on each Commons page (checked 2026-12-26): the NASA photographs and models and the Envisat model are public domain; Tiangong is CC BY-SA 4.0 (Shujianyang); XRISM is CC BY-SA 3.0 IGO (ESA). |
| `board/static/santa/world.jpg` | "Equirectangular projection SW" by Strebe, Wikimedia Commons, resized (see `board/static/santa/CREDIT.txt`). | CC BY-SA 3.0. |
| `board/static/sources/balloon.jpg`, `quake.jpg`, `ship.jpg`, `starlink.jpg`, `traffic.jpg` | Simple illustrations made for this project (a balloon and its sonde box, a seismograph trace, a boat at night, a Starlink train over a skyline, a night road with a warning triangle); placeholders until a real photo is available. | Part of this project, under its MIT license (see LICENSE). |
| `board/static/brand/mark.svg`, `icon-180.png` | Drawn for this project; the PNG is made from the SVG by `scripts/make-brand-icon.py`. | The project's own. |
| `board/static/borders.json` | Coastlines, country borders and US state lines from [Natural Earth](https://www.naturalearthdata.com/) 1:110m (`ne_110m_admin_0_countries`, `ne_110m_admin_1_states_provinces`), reduced to polylines by `scripts/make-borders.py`; the reference behind a followed flight's route map. | Public domain. |

The planet and satellite pictures are shown with a credit line and a link to
their Commons page on the board's tap-for-detail sheet; the Creative Commons
ones need that credit kept if they are reused.

## Programs the board runs as separate processes

None of these is in the repository. The install scripts fetch them.

| Program | What for | License |
|---|---|---|
| [readsb](https://github.com/wiedehopf/readsb) | ADS-B decoding for the `adsb` receiver preset. | GPL-3.0 |
| [traintap](https://github.com/trickv/traintap) | End-of-train telemetry decoding for the `eot` preset; installed by `scripts/install-traintap.sh` into its own virtual environment (`.venv-traintap`) and clone (`vendor/traintap`), both ignored by git. The board only ever runs it as a separate process and never imports it. | GPL-3.0 |
| [AIS-catcher](https://github.com/jvde-github/AIS-catcher) | AIS decoding for the `ais` preset. | GPL-3.0 |
| [librtlsdr](https://osmocom.org/projects/rtl-sdr/wiki) (`rtl_test`, `rtl_eeprom`) | Finding and labeling the dongles. | GPL-2.0 |
| [rpi-rgb-led-matrix](https://github.com/hzeller/rpi-rgb-led-matrix) | Driving HUB75 panels from a Raspberry Pi (the `matrix` renderer). | GPL-2.0 |

## Python packages

`requirements.txt`: requests (Apache-2.0), PyYAML (MIT), Pillow (MIT-CMU),
ruamel.yaml (MIT), ephem (MIT), segno (BSD-3-Clause).

## Data services

The board asks these over the network, within each one's published terms;
`docs/BUILD-PLAN.md` carries the terms and rate limits for each. Every
request carries a User-Agent naming the board and, when `enrich.contact` is
set, a way to reach whoever runs it.

- Aircraft positions: [adsb.fi](https://github.com/adsbfi/opendata) and [adsb.lol](https://api.adsb.lol/).
- Routes and aircraft: [adsbdb](https://github.com/mrjackwills/adsbdb); [FlightAware AeroAPI](https://www.flightaware.com/aeroapi/) with a key, under its [terms of use](https://www.flightaware.com/about/termsofuse/): routes the free database does not know, and the schedule, status, gates and delays of a followed flight (per-query fees, the first $5 a month free on the Personal tier; the Lookups page counts the month). A followed flight's position comes from the adsb.fi and adsb.lol callsign lookups while it flies.
- Aircraft photos: [planespotters.net](https://planespotters.net/photo/api), credited to the photographer and linked on every tile.
- Aircraft database for the military flag: [tar1090-db](https://github.com/wiedehopf/tar1090-db).
- Trains: the [Amtraker](https://amtraker.com/) tracker.
- Birds: [eBird](https://ebird.org/api/keygen) with a key; other wildlife: [iNaturalist](https://api.inaturalist.org/v1/docs/), photos credited to the observer with their license.
- Pictures of species and places: Wikipedia and Wikimedia Commons, credited on the tap sheet.
- Weather: [Open-Meteo](https://open-meteo.com/) and the US [National Weather Service](https://www.weather.gov/documentation/services-web-api).
- Sky: [Celestrak](https://celestrak.org/) orbital elements; planets and stars computed with PyEphem.
- Earthquakes: [USGS](https://earthquake.usgs.gov/fdsnws/event/1/). Launches: [Launch Library 2](https://ll.thespacedevs.com/docs/). Balloons: [SondeHub](https://sondehub.org/).
- Traffic: TomTom, HERE or NCDOT DriveNC, each with its own free key.
- Geocoding and the places around a location: [OpenStreetMap Nominatim](https://nominatim.org/) and Overpass; airports and runways: [OurAirports](https://ourairports.com/data/).
