# Raspberry Pi setup

The Pi runs everything: the radio receivers, the board logic, the web pages
for tablets, and (once the panels are wired) the LED matrix. Steps are for
Raspberry Pi OS Lite (64-bit, Bookworm or later) on a Pi 4.

## 1. Flash and boot

1. Raspberry Pi Imager, "Raspberry Pi OS Lite (64-bit)".
2. In the Imager settings: hostname `board`, enable SSH, set the user, and
   enter the Wi-Fi name and password. That is what makes it Wi-Fi connected
   with no keyboard or monitor.
3. Boot, then from the Mac: `ssh <user>@board.local`.

```bash
sudo apt update && sudo apt full-upgrade -y && sudo reboot
```

Everything else the board needs is installed by the script in the next step.

## 2. The board software

Get the repository onto the Pi (a private GitHub clone is the path that
also gives you updates with one command; an `rsync` from the Mac works for
a first try), then run the installer:

```bash
git clone git@github.com:<you>/lookout-board.git ~/lookout-board
cd ~/lookout-board
scripts/install-pi.sh                 # the board: packages, venv, config, systemd service
scripts/install-pi.sh --radios        # the same plus librtlsdr, readsb, traintap, AIS-catcher
```

The installer makes `config.yaml` from the example if none is there; copy
the tuned one from the Mac over it instead (`scp` it across), since it
carries the location, the airports and the keys, none of which are in the
repository. It installs `deploy/lookout-board.service.in` as the
`lookout-board` service, running as your user, with `KillMode=mixed` so the
radio decoders stop with the board. Check it:

```bash
systemctl status lookout-board
journalctl -u lookout-board -f        # the board also keeps .cache/board.log
```

The Mac opens `http://board.local/admin`; the tablet gets
`http://board.local/kiosk` (port 8080 works too; the settings home page shows a QR code for
it). Updates arrive on their own: the board checks GitHub every ten minutes
(Advanced page: automatic, tell me first, or off), fast-forwards, installs any
new requirements, proves the code imports, and restarts when the screen is
quiet. The home page shows the version and the state. `scripts/update-pi.sh`
does the same by hand over SSH, for a board whose updates are off. When an
update touches `deploy/` or the install script, the home page says so: run
`scripts/install-pi.sh` once more.

`User=root` in the unit is needed only for the LED matrix (the GPIO driver
wants it); until the panels are wired, leave it as your user.

## 3. Radios

The board runs its own decoder for each RTL-SDR dongle: readsb for aircraft
on 1090 MHz, traintap for end-of-train telemetry on 457.9375 MHz, AIS-catcher
for ships on 162 MHz. `scripts/install-pi.sh --radios` installs all three and
disables the services their own installers set up, because the board starts
one decoder per dongle itself. Nothing else is configured by hand; which
dongle does what is chosen on the settings page. With no dongle plugged in
the board runs on the public feeds, as on the laptop.

What the radios step does, for the record:

- `rtl-sdr` and `librtlsdr0` from apt (the package installs the udev rules
  and blacklists the `dvb_usb_rtl28xxu` TV driver), and your user added to
  `plugdev`, which takes a log out and in. `rtl_test -t` then lists the
  dongles without sudo.
- readsb from apt on Trixie or later, the wiedehopf installer on Bookworm;
  its service disabled. The aircraft database readsb needs for the military
  flag (about 9 MB) is downloaded by the board itself and refreshed weekly,
  and readsb's `aircraft.json` goes to `/dev/shm` (RAM), not the SD card.
- `python3-numpy` and `python3-scipy` from apt, then `scripts/install-traintap.sh`
  makes traintap's own venv on top of them, so nothing compiles on the card;
  it ends with `traintap --selftest`.
- AIS-catcher's one-line installer with `-p` (a prebuilt package); its
  service disabled.

### Serials

The board assigns jobs by USB serial. Nooelec NESDR SMArt v5 dongles come
with a unique serial each and need nothing. Many other dongles all say
`00000001`, and two of those cannot be told apart; label each once, with only
that dongle plugged in:

```bash
scripts/label-dongles.sh              # writes LKOUT001, then LKOUT002, ...
```

It backs up the EEPROM to `.cache/eeprom/` first and asks for a replug
afterwards. The Radios page says which case applies to each dongle it sees.

### Assigning the dongles

Plug the dongles in (a powered hub: three dongles are past what the Pi's
own ports supply), open `http://board.local/admin/radios`, and pick what
each serial listens to. The page says which antenna each choice wants. Saving
writes a `receivers:` list into config.yaml and the running board starts the
decoders on its next poll; a dongle that is unplugged later shows as absent
and its kind falls back to the network source (aircraft to the public feeds,
trains to the Amtrak tracker, ships to nothing) until it comes back.

### Alternative: a readsb the board does not manage

If you would rather keep the wiedehopf readsb service (its tar1090 map at
`http://board.local/tar1090/`, and feeding FlightAware and adsb.fi through
piaware and the adsb.fi feeder), leave that service running, do not assign
the 1090 dongle on the Radios page, and point the board at its output:

```yaml
aircraft:
  source: local
  local_json_path: /run/readsb/aircraft.json
  poll_s: 1
```

The board reads that file as if it were its own receiver and falls back to
the public feeds when the file goes stale. Feeding FlightAware raises the free
AeroAPI allowance to $10 a month. The readsb the board starts itself does not
open a Beast port for feeders yet (`board/receivers/presets.py` passes no
feeder `--net` ports), so the feeding setup needs this alternative for now.

## 4. LED panels

Wiring: bonnet on the Pi's GPIO header, HUB75 ribbon from the bonnet to
panel 1's input, panel 1 output to panel 2's input, and so on. Power: the
5 V supply's output to every panel's power lead (they are parallel), and
the supply's ground also to the bonnet's screw terminal so the Pi and the
panels share a ground. The bonnet needs the address-E jumper soldered for
64x64 panels.

Driver:

```bash
sudo apt install -y python3-dev cython3
git clone https://github.com/hzeller/rpi-rgb-led-matrix ~/rpi-rgb-led-matrix
cd ~/rpi-rgb-led-matrix && make build-python PYTHON=$(which python3)
# then install the bindings into the board's venv:
cd bindings/python && ~/lookout-board/.venv/bin/pip install .
```

Also add `isolcpus=3` to the end of the line in `/boot/firmware/cmdline.txt`
and disable onboard audio (`dtparam=audio=off` in `/boot/firmware/config.txt`),
both per the driver's README, to keep the panels flicker-free.

Test with the driver's own demo before touching the board:

```bash
sudo ~/rpi-rgb-led-matrix/examples-api-use/demo -D0 --led-rows=64 --led-cols=64 \
  --led-chain=4 --led-gpio-mapping=adafruit-hat --led-slowdown-gpio=4
```

Then in config.yaml:

```yaml
display:
  renderers: [matrix, web]
  chain_length: 4
  brightness: 60
```

and restart the service. `brightness` can be tuned later from the settings
page.

## 5. Taking the board somewhere

The board is built to travel: "Move the board" on the Location settings page
takes an address, or the tablet's own location, and finds the airports, rail
lines and time zone for the new spot. The part that needs preparing is the
network, because a Pi with no screen that cannot find a Wi-Fi it knows is
unreachable.

**Before you go, teach it the Wi-Fi it will meet.** NetworkManager can store
a network that is not in range yet:

```bash
scripts/install-pi.sh --wifi "Lake House" "the-password"
```

**Install the fallback hotspot, once.** With no known network to join, the
board raises its own:

```bash
scripts/install-pi.sh --hotspot lookout "a-password-you-choose"
```

From then on, when the board boots somewhere with no Wi-Fi it knows, about
90 seconds later a network called `lookout` appears. Join it from the tablet
and the board is at `http://10.42.0.1/` (`http://board.local/` works there
too). There is no internet through it, so the board runs on its radios and
what it has cached; the settings pages work. While anyone is on the hotspot
it stays up. Once it has been empty for ten minutes the board tries its known
networks again for 45 seconds, so a house whose Wi-Fi came up late is still
joined, and a board brought home is back on the home network at the next
boot with nothing to do. `deploy/lookout-hotspot.sh status` says what the
radio is doing; `up` and `down` force it either way.

**On arrival:**

1. Power the Pi. After a minute, open `http://board.local/` on the tablet,
   or join the `lookout` network and open `http://10.42.0.1/`.
2. For the location button, open `https://board.local:8443/admin/location`
   (or `https://10.42.0.1:8443/admin/location`) and accept the board's own
   certificate once. Browsers share a location only with a secure page.
3. With the address field empty, tap "Move the board here". The board reports
   how many airports and rail lines it found. Typing the address does the
   same without the location prompt.
4. Put the ADS-B antenna near a window.

Coming home, the same button or the home address moves it back, and the
settings you had at home come back with it. Each place the board has been
keeps its own distances, Amtrak station, nature and traffic choices and
runway crossings (the Saved places card on the Location page); the device's
location, when it lands nowhere known, is the roaming place, whose settings
follow it from stop to stop. Give a destination a name in the move form to
save it as a place to come back to.

## 6. Tablet

Point it at `http://board.local/kiosk`. iPad: add to home screen from
Safari's share menu, then Settings, Accessibility, Guided Access to pin it,
and Display, Auto-Lock, Never while plugged in. Android or Fire tablet: Fully
Kiosk Browser with the URL as its start page and "keep screen on".

**For a board that travels, use the https address instead.** The board
recognises a saved place by the router it is behind and either moves there
by itself (Home) or asks on the screen; on a network it does not know it
offers to use the tablet's own location. Browsers share a location only with
a secure page, and an iPad home-screen app will not open one it does not
trust, so once per tablet:

1. In Safari on the tablet open `http://board.local/ca.crt` and allow the
   profile download.
2. Settings, Profile Downloaded, Install.
3. Settings, General, About, Certificate Trust Settings: switch on
   "Lookout board CA".
4. Open `https://board.local:8443/kiosk` in Safari and add it to the home
   screen in place of the old icon.

The same steps are on the Location settings page under "Trust this board on
a tablet". The certificate authority is the board's own, made on first
start; the board's certificate under it is remade when its name changes, and
the tablet keeps trusting it.
