"""The catalog of what a dongle can listen to.

A preset is everything the board needs to know about one band: the
frequency, what the signal carries, the antenna it wants, the decoder
program and how to install it on each platform, which board kind the
decodes feed, which network source they replace, and how to tell a healthy
decoder from a dead one. The admin page's dropdown offers the `built`
presets; the whole table is shown beneath it so a freed dongle has a
visible menu, and the footnote says what is deliberately not on it.

Everything here is digital data. Nothing is voice (decided 2026-12-18):
railroad, airband, marine and public-safety voice, pagers and utility
meters are excluded, and that exclusion is printed with the table.

One dongle sees about 2.4 MHz around its center frequency, so channels
that fit together are one preset (EOT with DPU, both AIS channels, the
ACARS set) and ones that do not (EOT and HOT, 5 MHz apart) are two.
"""

from __future__ import annotations

import os
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

from board.i18n import t

PROJECT_ROOT = Path(__file__).resolve().parents[2]
# The R820T/R860 tuner in every supported dongle steps through these gains
# (rtl_test -t lists them); "auto" lets the decoder pick. readsb takes any
# value and uses the nearest step, AIS-catcher and traintap likewise.
GAIN_STEPS = ("0.0", "0.9", "1.4", "2.7", "3.7", "7.7", "8.7", "12.5", "14.4", "15.7", "16.6", "19.7", "20.7", "22.9",
              "25.4", "28.0", "29.7", "32.8", "33.8", "36.4", "37.2", "38.6", "40.2", "42.1", "43.4", "43.9", "44.5", "48.0", "49.6")
GAIN_CHOICES = ("auto",) + GAIN_STEPS
# The gains a sweep tries, from quiet to loud; the useful range for a 1090
# whip indoors. Lower steps only matter next to an airport fence.
SWEEP_GAINS = ("28.0", "33.8", "38.6", "40.2", "42.1", "44.5", "48.0", "49.6")
DARWIN = sys.platform == "darwin"

EXCLUDED_NOTE = ("Not on this list, on purpose: voice of any kind (railroad 160 to 161 MHz, airband 118 to 137 MHz, "
                 "marine 156 MHz, public safety) and personal messages (pagers 929 to 932 MHz, utility meters). "
                 "The board decodes digital data only and never records audio.")


@dataclass
class Preset:
    id: str
    label: str                      # dropdown wording
    band: str                       # human frequency text
    hears: str                      # what the signal carries
    antenna: str
    decoder: str                    # program name for the table
    replaces: str
    status: str                     # built | candidate | placeholder
    feeds: str = ""                 # board kind: aircraft | train | ship | ...
    binary: str = ""                # executable looked up on PATH (or a project-relative path)
    install_mac: str = ""
    install_linux: str = ""
    quiet_text: str = "Listening; nothing decoded yet."
    grace_s: float = 30             # time after start before "down" can be declared
    stale_s: float = 15             # decoder output older than this is "down"
    window_s: float = 120           # no decodes for this long is "quiet"
    weak_per_min: float | None = None   # under this many packets per minute for weak_after_s shows a hint
    weak_after_s: float = 300
    weak_text: str = ""
    capabilities: list[str] = field(default_factory=list)

    @property
    def install_hint(self) -> str:
        return self.install_mac if DARWIN else self.install_linux

    def binary_path(self) -> str | None:
        """Where the decoder is, or None when it is not installed."""
        if not self.binary:
            return None
        if "/" in self.binary:
            p = PROJECT_ROOT / self.binary
            if p.is_file() and os.access(p, os.X_OK):
                return str(p)
            return shutil.which(Path(self.binary).name)
        return shutil.which(self.binary)


PRESETS: list[Preset] = [
    Preset("adsb", "Aircraft: ADS-B 1090 MHz", "1090 MHz",
           "Airliners, jets and military aircraft broadcasting Mode S and ADS-B",
           "1090 MHz whip (the small ADS-B antenna; a quarter wave is about 7 cm)",
           "readsb", "adsb.fi and adsb.lol positions", "built", feeds="aircraft", binary="readsb",
           install_mac="brew install readsb", install_linux="sudo apt install readsb",
           quiet_text="Listening on 1090 MHz; no aircraft messages in the last two minutes.",
           grace_s=30, stale_s=15, window_s=120, weak_per_min=20, weak_after_s=300,
           weak_text="Very few messages: check that the 1090 MHz antenna is on this dongle and near a window."),
    Preset("eot", "Freight trains: end-of-train 457.9375 MHz", "457.9375 MHz (+ DPU 457.9250)",
           "End-of-train and distributed-power telemetry: brake pipe pressure, motion, marker light. A packet means a freight train is here.",
           "UHF antenna for 458 MHz (dipole legs about 16 cm), vertical, with a clear path toward the tracks",
           "traintap", "nothing: freight railroads publish no positions", "built", feeds="train", binary=".venv-traintap/bin/traintap",
           install_mac="scripts/install-traintap.sh", install_linux="scripts/install-traintap.sh",
           quiet_text="Listening on 457.9375 MHz; no train telemetry yet, which is normal until a train is in range.",
           grace_s=60, stale_s=180, window_s=600),
    Preset("ais", "Ships: AIS 162 MHz", "161.975 + 162.025 MHz",
           "Ships and boats carrying AIS: name, position, speed, destination. Harbors, rivers and lakes with patrol or working boats within line of sight.",
           "VHF antenna for 162 MHz (dipole legs about 46 cm), as high as possible; only useful within sight of water",
           "AIS-catcher", "nothing", "built", feeds="ship", binary="AIS-catcher",
           install_mac="scripts/install-radio-mac.sh ais",
           install_linux='sudo bash -c "$(curl -fsSL https://raw.githubusercontent.com/jvde-github/AIS-catcher/main/scripts/aiscatcher-install) -p"',
           quiet_text="Listening on 162 MHz; no AIS messages yet. Normal unless a boat with AIS is within line of sight of the antenna.",
           grace_s=30, stale_s=30, window_s=300),
    Preset("uat", "Aircraft: UAT 978 MHz", "978 MHz",
           "US general aviation below 18,000 ft that carries UAT instead of 1090 (Cessnas, helicopters at the small strips); the ground uplink adds FIS-B weather and TIS-B traffic when a station is in sight",
           "1090 MHz whip works", "dump978-fa", "the public feeds for small aircraft; part of the weather calls", "candidate", feeds="aircraft"),
    Preset("aprs", "Amateur beacons: APRS 144.39 MHz", "144.390 MHz (+ ISS 145.825)",
           "Amateur radio position beacons: balloons, chase cars, the Space Station digipeater when overhead",
           "VHF antenna", "direwolf", "aprs.fi", "candidate"),
    Preset("sonde", "Weather balloons: 400 to 406 MHz", "400 to 406 MHz",
           "The nearest weather service balloon's own telemetry as it drifts over", "UHF antenna",
           "radiosonde_auto_rx", "the SondeHub API", "candidate"),
    Preset("ism433", "Passing cars and sensors: 433.92 MHz", "433.92 MHz",
           "Tire-pressure sensors of passing cars, weather stations, doorbells (local only, never published)",
           "UHF antenna", "rtl_433", "nothing; new: a car just passed", "candidate"),
    Preset("acars", "Aircraft datalink: ACARS 131 MHz", "129 to 131.7 MHz, several channels",
           "Aircraft text datalink: gate times, weather requests", "VHF antenna", "acarsdec", "nothing", "candidate"),
    Preset("vdl2", "Aircraft datalink: VDL Mode 2", "136.975 MHz",
           "Aircraft digital datalink, the successor to ACARS", "VHF antenna", "dumpvdl2", "nothing", "candidate"),
    Preset("hot", "Freight trains: head-of-train 452.9375 MHz", "452.9375 MHz",
           "Head-of-train commands to the rear device (needs its own dongle; 5 MHz from EOT)",
           "UHF antenna", "traintap --mode hot", "nothing", "candidate", feeds="train"),
    Preset("same", "Weather alerts: NOAA SAME bursts", "162.400 to 162.550 MHz",
           "NOAA Weather Radio's digital alert bursts; the voice is ignored", "VHF antenna",
           "multimon-ng", "the NWS alerts API", "candidate"),
    Preset("atcs", "Rail signals: ATCS 896 / 935 MHz", "896 / 935 MHz",
           "Rail signal and switch status on lines that use ATCS", "UHF antenna",
           "none usable on Linux yet", "nothing", "placeholder", feeds="train"),
]
BY_ID = {p.id: p for p in PRESETS}
BUILT = [p for p in PRESETS if p.status == "built"]


def get(listen: str) -> Preset | None:
    return BY_ID.get((listen or "").lower())


def catalogue() -> list[dict]:
    """The table for the admin page, worded in the active language; the
    status stays the key the page compares."""
    return [{"id": p.id, "label": t(p.label), "band": t(p.band), "hears": t(p.hears), "antenna": t(p.antenna),
             "decoder": t(p.decoder), "replaces": t(p.replaces), "status": p.status} for p in PRESETS]


def _nearest_gain(value) -> str:
    """A gain as one of the tuner's steps, so the form and the file agree."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return "auto"
    return min(GAIN_STEPS, key=lambda g: abs(float(g) - v))


def normalise(entry: dict | None) -> dict:
    """A config.yaml receivers entry with every key present and typed."""
    e = dict(entry or {})
    device = e.get("device", "")
    device = "" if device is None else str(device).strip()
    listen = str(e.get("listen") or "none").strip().lower()
    gain = e.get("gain", "auto")
    gain = "auto" if gain in (None, "", "auto") else _nearest_gain(gain)
    try:
        ppm = int(e.get("ppm") or 0)
    except (TypeError, ValueError):
        ppm = 0
    return {"device": device, "listen": listen, "gain": gain, "ppm": ppm, "name": str(e.get("name") or "")}


def safe_name(entry: dict) -> str:
    dev = "".join(c if c.isalnum() else "-" for c in entry["device"]) or "none"
    return f"{entry['listen']}-{dev}"


def paths(cache_dir: str | Path, entry: dict, position: int = 0) -> dict:
    """Where this receiver's decoder writes. readsb rewrites aircraft.json
    every second, so on Linux it goes to /dev/shm (RAM) to spare the Pi's SD
    card; everything else lives under the cache directory."""
    name = safe_name(entry)
    base = Path(cache_dir) / "receivers" / name
    out = base
    if entry["listen"] == "adsb" and not DARWIN and Path("/dev/shm").is_dir():
        out = Path("/dev/shm/lookout-receivers") / name
    return {"dir": out, "log": base.with_suffix(".log"), "json": out / "aircraft.json",
            "csv": out / "eot.csv", "signal_csv": out / "signal.csv", "passes_csv": out / "passes.csv",
            "heartbeat": out / "heartbeat", "port": 8100 + position, "sbs_port": 30003 + position}


def command(preset: Preset, entry: dict, loc, p: dict, index: int | None, db_file: str | None) -> list[str] | None:
    """The decoder's argv, or None for presets without one."""
    binary = preset.binary_path()
    if binary is None:
        return None
    gain, ppm = entry["gain"], entry["ppm"]
    lat, lon = f"{loc.lat:.4f}", f"{loc.lon:.4f}"
    if preset.id == "adsb":
        # The BaseStation text port on localhost is the raw-data tap for the
        # receivers page: one line per decoded message. Nothing else listens.
        # readsb's own "auto" is an adaptive algorithm that, on a noisy desk,
        # walked the gain down to zero and heard nothing. "auto" here leaves the
        # tuner's hardware AGC in charge (no --gain), and a number is a fixed step.
        argv = [binary, "--device-type", "rtlsdr", f"--device={entry['device']}"] + ([] if gain == "auto" else [f"--gain={gain}"]) + [
                f"--lat={lat}", f"--lon={lon}", "--max-range=120", f"--write-json={p['dir']}",
                "--write-json-every=1", "--json-location-accuracy=1", "--quiet",
                "--net", "--net-bind-address=127.0.0.1", f"--net-sbs-port={p['sbs_port']}"]
        if ppm:
            argv.append(f"--ppm={ppm}")
        if db_file:
            argv += [f"--db-file={db_file}", "--db-file-lt"]
        return argv
    if preset.id == "eot":
        argv = [binary, "--device", str(index if index is not None else 0), "--gain", gain, "--mode", "eot",
                "--csv", str(p["csv"]), "--signal-csv", str(p["signal_csv"]), "--passes-csv", str(p["passes_csv"]),
                "--heartbeat", str(p["heartbeat"])]          # not --quiet: the console line per packet is the raw tap
        if ppm:
            argv += ["--ppm", str(ppm)]
        return argv
    if preset.id == "ais":
        argv = [binary, "-d", entry["device"], "-gr", "tuner", gain, "rtlagc", "on",
                "-N", str(p["port"]), "lat", lat, "lon", lon, "share_loc", "on", "api", "on", "-o", "1"]   # -o 1: NMEA lines on stdout, the raw tap
        if ppm:
            argv += ["-p", str(ppm)]
        return argv
    return None
