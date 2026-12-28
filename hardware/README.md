# Hardware

What one running board is built from, and a printable tray that makes the
radio stack a single unit. None of this is required: the software runs on
any Linux box or Mac with no radios at all (see the main README). This is
what we use, written down so a builder has a known-good starting point.

## The parts

| Part | What we use | Notes |
| --- | --- | --- |
| Computer | Raspberry Pi 4, 4 GB, CanaKit kit with its case and 3.5 A USB-C supply | Raspberry Pi OS Lite. Setup in [docs/PI-SETUP.md](../docs/PI-SETUP.md). |
| USB hub | Atolla 4-port powered USB 3.0 hub (CH-204U3) with its 5 V / 3 A supply | A powered hub is not optional: three RTL-SDR dongles draw more than the Pi's USB ports are rated to supply. Lies flat with the ports facing up. |
| Receivers | 3 x Nooelec NESDR SMArt v5 | One per band. They ship with unique USB serials, so the board tells them apart without any labelling step. |
| Antennas | A 1090 MHz ADS-B whip, a UHF stubby for 457.9375 MHz, a VHF antenna for 162 MHz, each screwed straight onto its dongle's SMA socket | The dongles stand upright in the hub, so the whips are vertical. |
| Display | iPad mini 2 running the kiosk page in Safari | Any browser works; this is the oldest thing that does. |
| Tray | Printed, see below | Holds the Pi case, the hub and the dongles as one piece. |

What each receiver listens to is chosen on the board's Radios page, not by
which port it is in. Ours: aircraft (readsb), freight trains (traintap), ships
(AIS-catcher).

## Things we learned

- **Heat.** The aluminium shell is the dongle's heat sink, and it gets hot:
  about 47 C (116 to 117 F) on the two wide-band jobs and about 37 C (99 F)
  on the narrow EOT job. That is normal for an RTL2832U. Before the Pi, the
  same dongles sat touching each other on a bus-powered hub behind a Mac,
  and the Mac froze hard twice; USB power and heat were the lead suspects
  and the cause was never pinned down. Keep air between them: on a 4-port
  hub with three dongles, put the two hottest in ports 1 and 4.
- **Power.** The hub must have its own supply plugged in. Three dongles are
  past what the Pi's USB ports are rated for.
- **The Pi needs the DVB driver blacklisted.** Raspberry Pi OS Trixie ships
  without the usual blacklist, so the kernel grabs the dongles as TV tuners
  before the board can. `scripts/install-pi.sh --radios` writes the
  blacklist; [docs/PI-SETUP.md](../docs/PI-SETUP.md) covers it.
- **The ADS-B antenna wants a window.** 1090 MHz is line of sight; the other
  two bands are far less fussy about where they stand. The tray has a
  parking spot for the ADS-B antenna's magnetic base for moving the board,
  not for listening.

## The tray

[tray/](tray/) holds a parametric OpenSCAD model of a 193 x 186 mm base
plate that carries the Pi case and the hub side by side in low frames, so
the dongles' antennas cannot tip the hub over, with a trough between the
two boxes for the Pi's cords, a cable bay behind them with a cleat for the
hub's spare cable, and tie slots so everything leaves as one bundle. The
plate carries the board's mark and name in relief, engraved radar range
rings centred on the hub, the three bands on the cradle wall, and the
attribution underneath. It prints either as one piece with nothing to
assemble, or as a plate plus a frame and brackets screwed on, which is the
version for a plywood plate. Ready-to-slice STL files for both, for a 220 mm
bed, are in [tray/stl/](tray/stl/).
The dimensions are for the parts in the table above;
[tray/README.md](tray/README.md) says which values to measure if yours
differ.

<p align="center">
  <img src="tray/tray-one-piece.png" width="820" alt="The one-piece tray: a plate with the hub frame, the Pi corner brackets and two cleat posts grown out of it, the LOOKOUT mark and name on the front border, radar rings engraved across it">
  <img src="tray/tray-assembly.png" width="820" alt="The tray: the Pi case bracketed on the left, the hub in a low pocket on the right with three dongles standing in it and whip antennas above, two cleat posts in the cable bay behind">
  <img src="tray/tray-top.png" width="820" alt="The tray from above: Pi on the left, the trough with its tie slots, the hub pocket on the right, the cable bay and cleat posts along the back">
  <img src="tray/tray-plate.png" width="820" alt="The bare plate from above: the mark and the name on the front border, radar range rings engraved across the free plate, the repository address up the right border">
</p>
