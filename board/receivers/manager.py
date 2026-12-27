"""One decoder process per dongle, supervised from the board loop.

The manager is tick-driven: `tick()` runs once per main-loop pass and does
only quick things (a USB descriptor scan every 10 s, `Popen`, `proc.poll()`,
a `stat`, one JSON parse, a 1 s local HTTP probe), so it needs no thread
and no locking around the shared config. Each tick it re-reads
`cfg.receivers` (the parent mutates that list in place on a config reload),
diffs the wanted receivers against the running ones, starts and stops
decoders, resolves serials to indices for decoders that take an index,
and reads each decoder's output to decide its state:

    no_library, absent, duplicate, missing_decoder, unsupported,
    starting, listening, quiet, down, stopped

`quiet` is a healthy decoder with nothing to decode, which is the normal
state for end-of-train and AIS most of the day; `down` is a dead process
or stale output and restarts with backoff. The board's sources ask
`healthy(kind)` and `adsb_aircraft()`; the admin page and the screen get
`status()`.

Child processes get their own session so the whole group can be signaled
at shutdown; their output goes to a per-receiver log file, never to the
board's log.
"""

from __future__ import annotations

import atexit
import json
import logging
import os
import signal
import subprocess
import time
import socket
import urllib.request
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from board.receivers import aircraft_db, devices, icao, presets
from board.receivers.tail import LineTail
from board.i18n import t

log = logging.getLogger(__name__)

SCAN_EVERY_S = 10
BINARY_RECHECK_S = 60
BACKOFF_S = (5, 10, 20, 40, 60)
HEALTHY_RESET_S = 600
STOP_WAIT_S = 3
LOG_TAIL_LINES = 3
RAW_LINES = 400                 # raw lines kept per receiver for the live view
RAW_LOG_MAX = 20 * 1024 * 1024  # a decoder log this large is truncated (AIS in a busy harbor)
CSV_ROTATE_AT = 20 * 1024 * 1024  # traintap's CSVs roll to .1 at a restart once this large
SWEEP_DWELL_S = 75              # per gain step: readsb settles in about 15 s, then a full minute of counting
BENIGN = ("PLL not locked", "Found Rafael Micro", "Exact sample rate", "Allocating", "Using device", "Detached kernel driver")
HEALTHY = ("listening", "quiet")
FAKE_DEVICE = "fake"


@dataclass
class Receiver:
    entry: dict
    preset: presets.Preset | None
    position: int
    paths: dict
    state: str = "stopped"
    state_text: str = ""
    hint: str | None = None
    hint_level: str | None = None
    index: int | None = None
    proc: subprocess.Popen | None = None
    started_at: float | None = None
    stopped_at: float | None = None
    restarts: int = 0
    failures: int = 0
    next_start: float = 0.0
    binary_checked: float = 0.0
    # Output bookkeeping.
    counter_hist: list[tuple[float, int]] = field(default_factory=list)   # (time, cumulative messages)
    last_decode: float | None = None
    weak_since: float | None = None
    json_mtime: float | None = None
    json_data: dict | None = None
    csv_size: int = 0
    db_file: str | None = None
    # The live raw view: the decoder's own line stream, newest RAW_LINES kept
    # with a running sequence number so a page can ask for what it missed.
    raw: deque = field(default_factory=lambda: deque(maxlen=RAW_LINES))
    raw_seq: int = 0
    raw_sock: socket.socket | None = None
    raw_buf: bytes = b""
    raw_tail: LineTail | None = None
    raw_csv: LineTail | None = None     # traintap: the packet CSV is the raw stream; the log adds its event lines
    # What the decoder has heard over the day, kept across restarts by reading
    # its own files back: decode times in the last 24 h and the last unit heard.
    csv_tail: LineTail | None = None
    heard: list[float] = field(default_factory=list)
    last_note: str | None = None
    raw_next_connect: float = 0.0

    @property
    def key(self) -> tuple:
        e = self.entry
        return (e["device"], e["listen"], e["gain"], e["ppm"])

    @property
    def is_fake(self) -> bool:
        return self.entry["device"] == FAKE_DEVICE

    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None


class ReceiverManager:
    def __init__(self, cfg, enabled: bool = True):
        self.cfg = cfg
        self.enabled = enabled
        self.receivers: list[Receiver] = []
        self.scan = devices.Scan()
        self._scan_at = 0.0
        self._db_file: str | None = None
        self._db_mtime: float | None = None
        self._shut = False
        # hex -> registration, from readsb's database lookups in aircraft.json
        # (military and foreign addresses the N-number formula cannot name).
        self._regs: dict[str, str] = {}
        # Tuning: a gain the page set for now (overrides the file until saved),
        # and a running sweep per device: {"gains", "i", "since", "results", "best", "done"}.
        self._gain_override: dict[str, str] = {}
        self._sweeps: dict[str, dict] = {}
        self.on_best = None             # callback(device, gain) when a sweep has a winner; main saves it
        atexit.register(self.shutdown)

    # Public ------------------------------------------------------------

    def tick(self) -> None:
        try:
            self._tick()
        except Exception as e:          # the supervisor must never take the board down
            log.warning("receivers: tick failed: %s", e, exc_info=log.isEnabledFor(logging.DEBUG))

    def state_of(self, listen: str) -> str | None:
        for r in self.receivers:
            if r.entry["listen"] == listen:
                return r.state
        return None

    def healthy(self, listen: str) -> bool:
        return any(r.entry["listen"] == listen and r.state in HEALTHY for r in self.receivers)

    def registration(self, hex_addr: str) -> str | None:
        """What the aircraft with this address is registered as: the FAA formula
        for a US civil address, else whatever readsb's database said when it
        last saw the address, else None."""
        h = (hex_addr or "").lower()
        return icao.n_number(h) or self._regs.get(h)

    # Tuning -----------------------------------------------------------------

    def set_gain(self, device: str, gain: str) -> None:
        """Run the decoder at this gain from the next tick (a restart); the file
        is not changed until the page saves."""
        self._gain_override[device] = presets.normalise({"device": device, "gain": gain})["gain"]

    def clear_gain(self, device: str) -> None:
        self._gain_override.pop(device, None)

    def start_sweep(self, device: str) -> bool:
        r = next((x for x in self.receivers if x.entry["device"] == device), None)
        if r is None or r.preset is None or r.preset.id != "adsb":
            return False
        self._sweeps[device] = {"gains": list(presets.SWEEP_GAINS), "i": 0, "since": None, "results": [], "best": None, "done": False}
        self.set_gain(device, presets.SWEEP_GAINS[0])
        return True

    def cancel_sweep(self, device: str) -> None:
        if device in self._sweeps and not self._sweeps[device]["done"]:
            self._sweeps.pop(device)
            self.clear_gain(device)

    def tune_stats(self, device: str) -> dict:
        """What the page shows while tuning: the decoder's own last-minute
        figures, the gain in force, and the sweep if one runs."""
        r = next((x for x in self.receivers if x.entry["device"] == device), None)
        if r is None:
            return {}
        out = {"device": device, "listen": r.entry["listen"], "state": r.state, "gain": r.entry["gain"],
               "gain_saved": next((e["gain"] for e in getattr(self.cfg, "receivers", []) if e["device"] == device), None),
               "started_epoch": r.started_at, "packets_min": round(self._rate(r, time.time())), "sweep": self._sweeps.get(device)}
        out.update(self._decoder_stats(r))
        return out

    def _decoder_stats(self, r: Receiver) -> dict:
        """Signal figures from the decoder: readsb's stats.json last minute."""
        if r.preset is None or r.preset.id != "adsb":
            return {}
        try:
            st = json.loads((Path(r.paths["dir"]) / "stats.json").read_text())
            m = st.get("last1min") or {}
            loc = m.get("local") or {}
            return {"messages_min": m.get("messages"), "signal_db": loc.get("signal"), "noise_db": loc.get("noise"),
                    "peak_db": loc.get("peak_signal"), "strong": loc.get("strong_signals"),
                    "aircraft": len((r.json_data or {}).get("aircraft") or []),
                    "aircraft_pos": sum(1 for a in (r.json_data or {}).get("aircraft") or [] if a.get("lat") is not None)}
        except (OSError, ValueError):
            return {}

    def _step_sweep(self, r: Receiver, now: float) -> None:
        sw = self._sweeps.get(r.entry["device"])
        if sw is None or sw["done"]:
            return
        gain = sw["gains"][sw["i"]]
        if r.entry["gain"] != gain or r.started_at is None:
            return                      # the restart at this gain has not happened yet
        if sw["since"] is None or sw["since"] < r.started_at:
            sw["since"] = r.started_at
        if now - sw["since"] < SWEEP_DWELL_S:
            return
        st = self._decoder_stats(r)
        sw["results"].append({"gain": gain, "messages_min": st.get("messages_min") or 0, "noise_db": st.get("noise_db"),
                              "signal_db": st.get("signal_db"), "aircraft": st.get("aircraft") or 0})
        sw["i"] += 1
        if sw["i"] < len(sw["gains"]):
            self.set_gain(r.entry["device"], sw["gains"][sw["i"]])
            return
        # The winner: most messages; ties go to the lower gain (less overload).
        best = max(sw["results"], key=lambda x: (x["messages_min"], -float(x["gain"])))
        sw["best"], sw["done"] = best["gain"], True
        self.clear_gain(r.entry["device"])
        log.info("receivers: gain sweep on %s: best %s dB (%s messages a minute)", r.entry["device"], best["gain"], best["messages_min"])
        if self.on_best:
            try:
                self.on_best(r.entry["device"], best["gain"])
            except Exception as e:
                log.warning("receivers: could not save the swept gain: %s", e)

    def raw_lines(self, device: str, since: int = 0) -> tuple[int, list[tuple[int, float, str]]]:
        """Raw lines a receiver's decoder produced after sequence `since`:
        (latest_seq, [(seq, epoch, line), ...]). Unknown device: (0, [])."""
        for r in self.receivers:
            if r.entry["device"] == device:
                return r.raw_seq, [x for x in r.raw if x[0] > since]
        return 0, []

    def receiver_of(self, device: str) -> dict | None:
        for row in self.status()["receivers"]:
            if row["device"] == device:
                return row
        return None

    def pids(self) -> dict:
        """The running decoders' process ids by preset, for the resource log."""
        return {r.entry["listen"]: r.proc.pid for r in self.receivers if r.alive()}

    def paths_of(self, listen: str) -> dict | None:
        """Where the decoder for that preset writes (csv, signal_csv, json, ...),
        or None when no such receiver is configured."""
        for r in self.receivers:
            if r.entry["listen"] == listen:
                return dict(r.paths)
        return None

    def adsb_aircraft(self) -> list[dict] | None:
        for r in self.receivers:
            if r.entry["listen"] == "adsb" and r.state in HEALTHY and r.json_data:
                return list(r.json_data.get("aircraft") or [])
        return None

    def status(self) -> dict:
        now = time.time()
        rows = []
        for r in self.receivers:
            rows.append({
                "device": r.entry["device"], "index": r.index, "listen": r.entry["listen"],
                "label": t(r.preset.label) if r.preset else r.entry["listen"], "name": r.entry["name"],
                "band": t(r.preset.band) if r.preset else "", "antenna": t(r.preset.antenna) if r.preset else "",
                "decoder": r.preset.decoder if r.preset else "",
                "state": r.state, "state_text": r.state_text, "hint": r.hint, "hint_level": r.hint_level,
                "packets_min": None if r.state not in HEALTHY else int(round(self._rate(r, now) / 10.0) * 10),
                "last_decode_epoch": None if r.last_decode is None else int(r.last_decode // 10 * 10),
                "started_epoch": None if r.started_at is None else int(r.started_at // 10 * 10),
                "restarts": r.restarts, "log_tail": self._log_tail(r) if r.state == "down" else [],
                "port": r.paths.get("port"), "gain_now": r.entry["gain"],
                "heard_day": len(r.heard) if r.preset and r.preset.id == "eot" else None, "last_note": r.last_note,
                "sweeping": r.entry["device"] in self._sweeps and not self._sweeps[r.entry["device"]]["done"],
            })
        return {"library": {"found": self.scan.library_found, "hint": self.scan.hint, "path": self.scan.path},
                "devices": [{"index": d.index, "serial": d.serial, "name": d.product or d.name} for d in self.scan.devices],
                "duplicates": list(self.scan.duplicates),
                "receivers": rows, "catalogue": presets.catalogue(), "excluded": t(presets.EXCLUDED_NOTE),
                "ts": int(now // 10 * 10)}

    def shutdown(self) -> None:
        if self._shut:
            return
        self._shut = True
        running = [r for r in self.receivers if r.alive()]
        for r in running:
            self._signal(r, signal.SIGTERM)
        deadline = time.time() + STOP_WAIT_S
        for r in running:
            self._wait(r, deadline)
        for r in running:
            if r.alive():
                self._signal(r, signal.SIGKILL)
                self._wait(r, time.time() + 1)
            r.proc = None
            r.state, r.state_text = "stopped", t("Stopped with the board.")

    # The tick ------------------------------------------------------------

    def _tick(self) -> None:
        if self._shut:
            return
        now = time.time()
        cache_dir = self.cfg.enrich.cache_dir
        self._sync_entries(cache_dir)
        # The scan runs even with nothing configured: the settings page lists
        # the dongles it finds so the first step is plug in, then pick.
        if now - self._scan_at >= SCAN_EVERY_S:
            self.scan = devices.enumerate()
            self._scan_at = now
        if not self.receivers:
            return
        self._refresh_db(cache_dir, now)
        for r in self.receivers:
            self._step(r, now)

    def _sync_entries(self, cache_dir: str) -> None:
        wanted = [presets.normalise(e) for e in (getattr(self.cfg, "receivers", None) or [])]
        wanted = [e for e in wanted if e["device"] and e["listen"] not in ("", "none", "off")]
        for e in wanted:
            if e["device"] in self._gain_override:
                e["gain"] = self._gain_override[e["device"]]
        keys = [(e["device"], e["listen"], e["gain"], e["ppm"]) for e in wanted]
        for r in list(self.receivers):
            if r.key not in keys:
                self._stop(r, t("Removed from the configuration."))
                self.receivers.remove(r)
        have = {r.key: r for r in self.receivers}
        new = []
        for pos, (e, k) in enumerate(zip(wanted, keys)):
            if k in have:
                r = have[k]
                r.entry["name"], r.position = e["name"], pos
                new.append(r)
            else:
                r = Receiver(entry=e, preset=presets.get(e["listen"]), position=pos, paths=presets.paths(cache_dir, e, pos))
                if r.is_fake:
                    r.paths = presets.paths(cache_dir, {"device": "fake", "listen": e["listen"]}, pos)
                new.append(r)
        self.receivers = new

    def _refresh_db(self, cache_dir: str, now: float) -> None:
        if not any(r.entry["listen"] == "adsb" for r in self.receivers):
            return
        f = aircraft_db.ensure(cache_dir)
        if f is None:
            return
        mtime = f.stat().st_mtime
        if self._db_file is None:
            self._db_file, self._db_mtime = str(f), mtime
            return
        if mtime != self._db_mtime:
            self._db_mtime = mtime
            # A refreshed database only applies at a restart; take it at
            # night so nobody watches the positions blink.
            at = datetime.now()
            if at.hour == 3 and at.minute < 10:
                self._db_file = str(f)
        for r in self.receivers:
            if r.entry["listen"] == "adsb" and r.alive() and r.db_file != self._db_file:
                self._stop(r, t("Restarting to load the aircraft database."))
                r.next_start = now

    def _step(self, r: Receiver, now: float) -> None:
        if r.preset is None:
            self._set(r, "unsupported", t("Unknown preset {listen}.", listen=repr(r.entry["listen"])))
            return
        if r.preset.status != "built":
            self._set(r, "unsupported", t("{label}: no decoder built into the board yet.", label=t(r.preset.label)),
                      hint=t("Listed so a dongle can be planned for it; see the table below."), level="info")
            return
        if r.is_fake:
            self._probe(r, now)
            return
        if not self.scan.library_found:
            self._stop(r, t("librtlsdr is not installed."))
            self._set(r, "no_library", t("Cannot see USB dongles: librtlsdr is not installed."), hint=self.scan.hint, level="error")
            return
        if r.entry["device"] in self.scan.duplicates:
            self._stop(r, t("Duplicate serial."))
            self._set(r, "duplicate", t("Two dongles report serial {device}; the board will not guess which is which.", device=r.entry["device"]),
                      hint=t("Run scripts/label-dongles.sh with one dongle plugged in at a time, then set the new serials here."), level="warning")
            return
        found = self._find_device(r)
        if found is None:
            if r.alive():
                self._stop(r, t("Dongle unplugged."))
            r.failures = 0                  # a replug starts clean
            serials = ", ".join(d.serial for d in self.scan.devices)
            self._set(r, "absent", t("No dongle with serial {device} is plugged in.", device=r.entry["device"]),
                      hint=t("Plug it in; the board starts the decoder by itself.") if not self.scan.devices
                      else t("Plugged in now: {serials}.", serials=serials), level="warning")
            return
        if not r.alive():
            self._raw_close(r)
            if r.proc is not None:          # it exited since the last tick
                code = r.proc.returncode
                r.proc = None
                r.failures += 1
                r.next_start = now + BACKOFF_S[min(r.failures - 1, len(BACKOFF_S) - 1)]
                self._scan_at = 0           # look at the bus again right away
                self._set(r, "down", t("{decoder} exited (code {code}); restarting in {s} s.", decoder=r.preset.decoder, code=code,
                                       s=int(r.next_start - now)), level="warning")
                return
            if now < r.next_start:
                return
            if now - r.binary_checked >= BINARY_RECHECK_S and r.preset.binary_path() is None:
                r.binary_checked = now
                self._set(r, "missing_decoder", t("{decoder} is not installed.", decoder=r.preset.decoder), hint=r.preset.install_hint, level="error")
                r.next_start = now + BINARY_RECHECK_S
                return
            self._start(r, found.index, now)
            return
        self._probe(r, now)
        self._tap(r, now)
        self._step_sweep(r, now)

    # The raw tap ----------------------------------------------------------

    def _tap(self, r: Receiver, now: float) -> None:
        """Pull whatever the decoder has said since the last tick into the ring:
        readsb over its BaseStation port, traintap and AIS-catcher from the log
        file their stdout goes to."""
        kind = r.preset.id if r.preset else ""
        try:
            try:
                if Path(r.paths["log"]).stat().st_size > RAW_LOG_MAX:
                    open(r.paths["log"], "w").close()      # the decoder appends, so it carries on at the top
                    if r.raw_tail is not None:
                        r.raw_tail.reset()
            except OSError:
                pass
            if kind == "eot" and r.alive() and self._files_need_roll(r):
                at = datetime.now()
                if at.hour == 3 and at.minute < 10:
                    self._stop(r, t("Restarting to roll the packet logs."))
                    r.next_start = now
                    return
            if kind == "adsb":
                self._tap_socket(r, now)
            elif kind in ("eot", "ais"):
                self._tap_log(r)
        except Exception as e:              # the tap is a convenience, never a reason to fail
            log.debug("receivers: raw tap for %s: %s", r.entry["device"], e)

    def _tap_socket(self, r: Receiver, now: float) -> None:
        if r.raw_sock is None:
            if now < r.raw_next_connect:
                return
            r.raw_next_connect = now + 5
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(0.3)
            try:
                sock.connect(("127.0.0.1", int(r.paths["sbs_port"])))
            except OSError:
                sock.close()
                return
            sock.setblocking(False)
            r.raw_sock, r.raw_buf = sock, b""
        try:
            while True:
                chunk = r.raw_sock.recv(65536)
                if not chunk:
                    self._raw_close(r)
                    return
                r.raw_buf += chunk
                if len(r.raw_buf) > 1 << 20:
                    r.raw_buf = r.raw_buf[-65536:]
        except BlockingIOError:
            pass
        except OSError:
            self._raw_close(r)
            return
        *lines, r.raw_buf = r.raw_buf.split(b"\n")
        for line in lines:
            text = line.decode("utf-8", "replace").strip()
            if text:
                self._raw_add(r, now, text)

    # traintap's console repeats each packet in prose; the CSV has the same
    # packet in fields. The raw view takes the CSV row and keeps only the
    # console lines that are not packets: the minute's stats, a PASS summary
    # when a train has gone by, errors.
    EOT_EVENT_MARKS = ("-- ", "== ", "rror", "Traceback", "Interrupted", "read error", "stopped")

    def _tap_log(self, r: Receiver) -> None:
        if r.raw_tail is None:
            r.raw_tail = LineTail(r.paths["log"])
            r.raw_tail.lines()              # skip what was there before (the argv line, startup chatter)
        now = time.time()
        is_eot = r.preset is not None and r.preset.id == "eot"
        for text in r.raw_tail.lines():
            if any(b in text for b in BENIGN):
                continue
            if is_eot and not any(m in text for m in self.EOT_EVENT_MARKS):
                continue                    # a packet line; the CSV row below carries it
            self._raw_add(r, now, text)
        if is_eot:
            if r.raw_csv is None:
                # First look: the day's packets come back from the file with
                # their own times, so the live view opens with history (a train
                # an hour ago is the most interesting thing it can show) and
                # then carries on live from the end of the file.
                r.raw_csv = LineTail(r.paths["csv"])
                for text in r.raw_csv.lines():
                    if text.startswith("timestamp,"):
                        continue
                    f = text.split(",")
                    try:
                        epoch = float(f[1])
                    except (IndexError, ValueError):
                        continue
                    if now - epoch < 86400:
                        r.raw_seq += 1
                        r.raw.append((r.raw_seq, round(epoch, 1), text[:400]))
                return
            for text in r.raw_csv.lines():
                if not text.startswith("timestamp,"):
                    self._raw_add(r, now, text)

    def _raw_add(self, r: Receiver, now: float, text: str) -> None:
        r.raw_seq += 1
        r.raw.append((r.raw_seq, round(now, 1), text[:400]))

    def _raw_close(self, r: Receiver) -> None:
        if r.raw_sock is not None:
            try:
                r.raw_sock.close()
            except OSError:
                pass
            r.raw_sock, r.raw_buf = None, b""

    # Processes -----------------------------------------------------------

    def _find_device(self, r: Receiver) -> devices.Device | None:
        dev = r.entry["device"]
        hits = self.scan.by_serial(dev)
        if not hits and dev.isdigit() and len(dev) < 4:         # an index, explicitly chosen
            hits = [d for d in self.scan.devices if d.index == int(dev)]
        return hits[0] if hits else None

    def _start(self, r: Receiver, index: int, now: float) -> None:
        if not self.enabled:
            self._set(r, "stopped", t("Decoders are not started in --once mode."))
            return
        argv = presets.command(r.preset, r.entry, self.cfg.location, r.paths, index, self._db_file)
        if argv is None:
            self._set(r, "missing_decoder", t("{decoder} is not installed.", decoder=r.preset.decoder), hint=r.preset.install_hint, level="error")
            r.next_start = now + BINARY_RECHECK_S
            return
        try:
            Path(r.paths["dir"]).mkdir(parents=True, exist_ok=True)
            Path(r.paths["log"]).parent.mkdir(parents=True, exist_ok=True)
            self._rotate_files(r)
            open(r.paths["log"], "w").close()
            logf = open(r.paths["log"], "a")
            logf.write(" ".join(argv) + "\n"); logf.flush()
            r.proc = subprocess.Popen(argv, stdout=logf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                      start_new_session=True, cwd=str(presets.PROJECT_ROOT))
            logf.close()
        except OSError as e:
            r.failures += 1
            r.next_start = now + BACKOFF_S[min(r.failures - 1, len(BACKOFF_S) - 1)]
            self._set(r, "down", t("Could not start {decoder}: {error}", decoder=r.preset.decoder, error=e), level="error")
            return
        r.index, r.db_file = index, self._db_file
        r.started_at, r.stopped_at = now, None
        if r.restarts or r.failures:
            r.restarts += 1
        r.counter_hist.clear()
        self._raw_close(r)
        r.raw_tail = r.raw_csv = r.csv_tail = None
        r.heard = []
        r.weak_since = r.json_mtime = None
        r.json_data = None
        r.csv_size = 0
        log.info("receivers: started %s for %s on device %s (index %d)", r.preset.decoder, r.entry["listen"], r.entry["device"], index)
        self._set(r, "starting", t("Starting {decoder} on {band}.", decoder=r.preset.decoder, band=t(r.preset.band)))

    def _rotate_files(self, r: Receiver) -> None:
        """Before a decoder starts: a CSV it appends to (traintap's packet and
        signal logs) that has grown past CSV_ROTATE_AT moves to .1, the older
        .1 goes, and the decoder writes a fresh file with a header. One
        generation back is kept so a pass that straddled the roll is not lost."""
        for key in ("csv", "signal_csv", "passes_csv"):
            f = Path(r.paths.get(key) or "")
            try:
                if f.is_file() and f.stat().st_size > CSV_ROTATE_AT:
                    old = f.with_name(f.name + ".1")
                    old.unlink(missing_ok=True)
                    f.rename(old)
                    log.info("receivers: rolled %s to %s", f.name, old.name)
            except OSError as e:
                log.warning("receivers: could not roll %s: %s", f, e)

    def _files_need_roll(self, r: Receiver) -> bool:
        return any(Path(r.paths.get(k) or "").is_file() and Path(r.paths[k]).stat().st_size > CSV_ROTATE_AT
                   for k in ("csv", "signal_csv", "passes_csv"))

    def _stop(self, r: Receiver, why: str) -> None:
        if not r.alive():
            r.proc = None
            return
        log.info("receivers: stopping %s for %s: %s", r.preset.decoder if r.preset else "?", r.entry["listen"], why)
        self._signal(r, signal.SIGTERM)
        self._wait(r, time.time() + STOP_WAIT_S)
        if r.alive():
            self._signal(r, signal.SIGKILL)
            self._wait(r, time.time() + 1)
        r.proc, r.stopped_at = None, time.time()
        r.json_data = None
        self._raw_close(r)
        self._set(r, "stopped", why)

    def _signal(self, r: Receiver, sig) -> None:
        try:
            os.killpg(os.getpgid(r.proc.pid), sig)
        except (ProcessLookupError, PermissionError, OSError):
            try:
                r.proc.send_signal(sig)
            except Exception:
                pass

    def _wait(self, r: Receiver, deadline: float) -> None:
        while r.alive() and time.time() < deadline:
            time.sleep(0.05)

    # Health ----------------------------------------------------------------

    def _probe(self, r: Receiver, now: float) -> None:
        p = r.preset
        kind = p.id
        if kind == "adsb":
            fresh, decodes = self._probe_json(r, now)
        elif kind == "eot":
            fresh, decodes = self._probe_eot(r, now)
        elif kind == "ais":
            fresh, decodes = self._probe_ais(r, now)
        else:
            fresh, decodes = r.alive(), 0
        if decodes and kind != "eot":
            r.last_decode = now
        in_grace = r.started_at is not None and now - r.started_at < p.grace_s
        if not fresh:
            if r.is_fake or not in_grace:
                if r.alive() and not r.is_fake:
                    self._stop(r, t("No output; restarting."))
                    r.failures += 1
                    r.next_start = now + BACKOFF_S[min(r.failures - 1, len(BACKOFF_S) - 1)]
                self._set(r, "down", t("No output from {decoder} for over {s} s.", decoder=p.decoder, s=int(p.stale_s)) if not r.is_fake
                          else t("The fake aircraft.json stopped updating."), level="warning")
            elif r.state != "starting":
                self._set(r, "starting", t("Starting {decoder} on {band}.", decoder=p.decoder, band=t(p.band)))
            return
        if r.started_at is not None and now - r.started_at > HEALTHY_RESET_S:
            r.failures = 0
        quiet = r.last_decode is None or now - r.last_decode > p.window_s
        if quiet:
            if r.last_decode is None:
                self._set(r, "quiet", t(p.quiet_text))
            else:
                m = int((now - r.last_decode) // 60)
                ago = t("{m} min ago", m=m) if m < 120 else t("{h} h ago", h=m // 60)
                if r.last_note:
                    text = t("Quiet now on {band}; last decode {ago} ({note}).", band=t(p.band), ago=ago, note=r.last_note)
                else:
                    text = t("Quiet now on {band}; last decode {ago}.", band=t(p.band), ago=ago)
                self._set(r, "quiet", text)
            return
        rate = self._rate(r, now)
        hint = level = None
        if p.weak_per_min is not None and rate < p.weak_per_min:
            r.weak_since = r.weak_since or now
            if now - r.weak_since >= p.weak_after_s:
                hint, level = t(p.weak_text), "warning"
        else:
            r.weak_since = None
        self._set(r, "listening", t("Listening on {band}: about {rate} messages a minute.", band=t(p.band), rate=int(rate)), hint=hint, level=level)

    def _probe_json(self, r: Receiver, now: float) -> tuple[bool, int]:
        """readsb (or the fake writer): aircraft.json freshness and the
        message counter. Returns (fresh, new_messages)."""
        f = Path(r.paths["json"])
        try:
            st = f.stat()
        except OSError:
            return False, 0
        if st.st_mtime != r.json_mtime:
            try:
                r.json_data = json.loads(f.read_text())
                r.json_mtime = st.st_mtime
                for a in r.json_data.get("aircraft") or []:
                    if a.get("r") and a.get("hex"):
                        self._regs[a["hex"].lower()] = a["r"]
                while len(self._regs) > 3000:       # a few hundred in view at once; this is plenty
                    self._regs.pop(next(iter(self._regs)))
            except (OSError, ValueError):
                pass                        # half-written; keep the last good copy
        data = r.json_data or {}
        gen = data.get("now") or st.st_mtime
        if now - gen > r.preset.stale_s or (not r.is_fake and not r.alive()):
            return False, 0
        total = int(data.get("messages") or 0)
        r.counter_hist.append((now, total))
        r.counter_hist[:] = [(t, c) for t, c in r.counter_hist if now - t <= 90]
        prev = r.counter_hist[-2][1] if len(r.counter_hist) > 1 else total
        return True, max(0, total - prev)

    def _probe_eot(self, r: Receiver, now: float) -> tuple[bool, int]:
        """traintap: a heartbeat file touched about once a minute, and a
        packets CSV that grows by one row per decoded packet. The CSV is also
        the receiver's memory: on the first look the day's rows are read back,
        so a restart does not forget the train that passed an hour ago."""
        if not r.alive():
            return False, 0
        hb = Path(r.paths["heartbeat"])
        try:
            fresh = now - hb.stat().st_mtime <= r.preset.stale_s
        except OSError:
            fresh = r.started_at is not None and now - r.started_at < r.preset.stale_s   # not written yet
        if r.csv_tail is None:
            r.csv_tail = LineTail(r.paths["csv"])
        new = 0
        for line in r.csv_tail.lines():
            f = line.split(",")
            if len(f) < 7 or f[0] == "timestamp" or f[4] != "1":
                continue
            try:
                epoch = float(f[1])
            except ValueError:
                continue
            r.heard.append(epoch)
            r.last_note = t("unit {unit}", unit=f[6]) if f[6] else None
            if r.last_decode is None or epoch > r.last_decode:
                r.last_decode = epoch
            if now - epoch < 120:
                new += 1                    # a packet now, not one read back from the file
        r.heard = [t for t in r.heard if now - t < 86400]
        if new:
            r.counter_hist.append((now, new))
        return fresh, new

    def _probe_ais(self, r: Receiver, now: float) -> tuple[bool, int]:
        """AIS-catcher: its local web server answers /stat.json with a
        message count while it runs."""
        if not r.alive():
            return False, 0
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{r.paths['port']}/stat.json", timeout=1) as resp:
                stat = json.loads(resp.read().decode())
        except Exception:
            return (r.started_at is not None and now - r.started_at < r.preset.stale_s), 0
        total = int((stat.get("total") or stat).get("count") or stat.get("msg") or stat.get("messages") or 0) \
            if isinstance(stat, dict) else 0
        r.counter_hist.append((now, total))
        r.counter_hist[:] = [(t, c) for t, c in r.counter_hist if now - t <= 90]
        prev = r.counter_hist[-2][1] if len(r.counter_hist) > 1 else total
        return True, max(0, total - prev)

    def _rate(self, r: Receiver, now: float) -> float:
        """Messages per minute from the cumulative counter over the last
        minute (readsb, AIS-catcher); packets in the window for the CSV one."""
        hist = [(t, c) for t, c in r.counter_hist if now - t <= 60]
        if r.preset and r.preset.id == "eot":
            return float(sum(c for _, c in hist))
        if len(hist) < 2:
            return 0.0
        (t0, c0), (t1, c1) = hist[0], hist[-1]
        return (c1 - c0) * 60.0 / max(1.0, t1 - t0)

    def _log_tail(self, r: Receiver) -> list[str]:
        try:
            lines = Path(r.paths["log"]).read_text(errors="replace").splitlines()
        except OSError:
            return []
        lines = [l.strip() for l in lines[1:] if l.strip() and not any(b in l for b in BENIGN)]
        return lines[-LOG_TAIL_LINES:]

    def _set(self, r: Receiver, state: str, text: str, hint: str | None = None, level: str | None = None) -> None:
        if state != r.state:
            log.info("receivers: %s on %s: %s -> %s (%s)", r.entry["listen"], r.entry["device"], r.state, state, text)
        r.state, r.state_text, r.hint, r.hint_level = state, text, hint, level


# A fake ADS-B writer for testing without hardware -----------------------

def _fake_adsb(out_dir: str) -> None:
    """Write a readsb-shaped aircraft.json every second with two aircraft
    near the example config's location and a rising message counter, until Ctrl-C."""
    import math
    d = Path(out_dir)
    d.mkdir(parents=True, exist_ok=True)
    f = d / "aircraft.json"
    t0 = time.time()
    messages = 0
    print(f"writing {f} every second (Ctrl-C to stop)")
    try:
        while True:
            now = time.time()
            dt = now - t0
            messages += 40
            ac = [{"hex": "a1b2c3", "flight": "FAKE01  ", "lat": 35.80 + 0.01 * math.sin(dt / 30), "lon": -78.86 - 0.02 * dt / 60,
                   "alt_baro": 2500, "gs": 140, "track": 230, "baro_rate": -600, "seen": 0.1, "seen_pos": 0.2, "rssi": -12.5,
                   "r": "N12345", "t": "B738", "category": "A3", "messages": messages // 2},
                  {"hex": "ae1234", "flight": "FAKE02  ", "lat": 35.86 - 0.02 * dt / 60, "lon": -78.80, "alt_baro": 12000,
                   "gs": 250, "track": 180, "baro_rate": 0, "seen": 0.3, "seen_pos": 0.3, "rssi": -20.1, "dbFlags": 1,
                   "r": "92-0345", "t": "C17", "category": "A5", "messages": messages // 2}]
            doc = {"now": round(now, 1), "messages": messages, "aircraft": ac}
            tmp = f.with_suffix(".tmp")
            tmp.write_text(json.dumps(doc))
            os.replace(tmp, f)
            time.sleep(1)
    except KeyboardInterrupt:
        print("stopped.")


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Receiver manager tools")
    ap.add_argument("--fake-adsb", metavar="DIR", help="write a synthetic aircraft.json into DIR every second")
    args = ap.parse_args()
    if args.fake_adsb:
        _fake_adsb(args.fake_adsb)
    else:
        ap.print_help()
