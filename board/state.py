"""Shared state between the main loop and the web server."""

from __future__ import annotations

import threading
import time


class BoardState:
    def __init__(self):
        self.lock = threading.Lock()
        # Push streams (/events) sleep on this and wake on every publish();
        # `version` counts publishes so a client can tell a fresh snapshot from
        # the one it already has.
        self.cond = threading.Condition(self.lock)
        self.version = 0
        self.frame_png: bytes = b""
        self.sightings: list[dict] = []
        self.events: list[dict] = []
        self.tiles: list[dict] = []
        self.idle: list[dict] = []
        self.env: dict = {}          # weather, sky, last event: the environment panels
        self.figures: dict = {}      # constellation abbr -> SVG as the sky looks now
        self.started = time.time()
        self.published = 0.0         # when the loop last published: the admin page's online test
        self._sim_aircraft: list[dict] = []     # fake sightings with an "expires" stamp
        self._sim_trains: list[dict] = []
        self._sim_birds: list[dict] = []
        self._sim_generic: list[dict] = []      # detections for tracker.add_generic
        self.sources: dict = {}                 # name -> source object, for /simulate/<name>
        self.receivers = None                   # the ReceiverManager, for the live raw view
        self.updater = None                     # the Updater, for the home page's version and update lines
        self.flights = None                     # the FlightFollower, for the /flights endpoints
        self.restart_requested = ""             # set by the updater; the loop exits cleanly when the screen is quiet
        self.restart_requested_at = 0.0
        # Screens watching: one open /events stream each. The loop goes quiet
        # after display.quiet_after_min minutes with none (board/main.py); an LED
        # matrix renderer counts as a screen that never goes away.
        self.viewers = 0
        self.always_watched = False
        self.last_viewer_at = time.time()      # from boot, so a fresh board waits the full period
        # The place watch's offer to the kiosk (board/placewatch.py): one notice at
        # a time, drawn as a bar with buttons; dismissed ones by fingerprint key.
        self.notice: dict | None = None
        self._dismissed: set[str] = set()
        self.placewatch = None

    def viewer_opened(self) -> None:
        with self.lock:
            self.viewers += 1
            self.last_viewer_at = time.time()

    def viewer_closed(self) -> None:
        with self.lock:
            self.viewers = max(0, self.viewers - 1)
            self.last_viewer_at = time.time()

    def viewer_count(self) -> int:
        with self.lock:
            return self.viewers + (1 if self.always_watched else 0)

    def set_notice(self, notice: dict | None) -> None:
        """A new offer, or none: screens hear about it at once (a tapped button
        must not wait for the loop's next pass to take the bar down)."""
        with self.lock:
            self.notice = notice
            if "notice" in self.env:
                self.env = dict(self.env, notice=notice)
                self.version += 1
                self.cond.notify_all()

    def notice_now(self, now: float | None = None) -> dict | None:
        """The current notice, dropping one that has timed out."""
        now = time.time() if now is None else now
        with self.lock:
            n = self.notice
            if n and n.get("until") and now > n["until"]:
                self.notice = n = None
            return n

    def dismiss_notice(self, nid: str) -> None:
        with self.lock:
            self._dismissed.add(nid)
        if self.notice and self.notice.get("id") == nid:
            self.set_notice(None)

    def notice_dismissed(self, nid: str) -> bool:
        with self.lock:
            return nid in self._dismissed

    def request_restart(self, reason: str, wait: bool = True) -> None:
        """Ask the loop for a clean exit; `wait` lets it hold for a quiet screen."""
        with self.lock:
            if not self.restart_requested:
                self.restart_requested = reason
                self.restart_requested_at = time.time() if wait else 0.0

    # Simulation inputs from the web UI -------------------------------------

    def simulate_aircraft(self, sighting: dict, seconds: float) -> None:
        with self.lock:
            sighting = dict(sighting, expires=time.time() + seconds)
            self._sim_aircraft = [s for s in self._sim_aircraft if s["hex"] != sighting["hex"]]
            self._sim_aircraft.append(sighting)

    def simulate_train(self, direction: str | None, source: str = "simulated", key: str = "local", **fields) -> None:
        with self.lock:
            self._sim_trains.append({"key": key, "source": source, "direction": direction, **fields})

    def simulate_bird(self, detection: dict) -> None:
        with self.lock:
            self._sim_birds.append(detection)

    def simulate_generic(self, detection: dict) -> None:
        with self.lock:
            self._sim_generic.append(detection)

    def take_generic_simulations(self) -> list[dict]:
        with self.lock:
            out, self._sim_generic = self._sim_generic, []
            return out

    def take_simulations(self) -> tuple[list[dict], list[dict], list[dict]]:
        now = time.time()
        with self.lock:
            self._sim_aircraft = [s for s in self._sim_aircraft if s["expires"] > now]
            aircraft = [dict(s) for s in self._sim_aircraft]
            trains, self._sim_trains = self._sim_trains, []
            birds, self._sim_birds = self._sim_birds, []
        return aircraft, trains, birds

    # Outputs ---------------------------------------------------------------

    def publish(self, frame_png: bytes, sightings: list[dict], events: list[dict],
                tiles: list[dict] | None = None, idle: list[dict] | None = None,
                env: dict | None = None) -> None:
        with self.lock:
            self.frame_png = frame_png
            self.sightings = sightings
            self.events = events
            self.tiles = tiles or []
            self.idle = idle or []
            self.env = env or {}
            self.published = time.time()
            self.version += 1
            self.cond.notify_all()

    def snapshot(self) -> dict:
        with self.lock:
            return {"sightings": self.sightings, "events": self.events,
                    "tiles": self.tiles, "idle": self.idle, "env": self.env,
                    "uptime_s": int(time.time() - self.started),
                    "server_started": int(self.started)}

    def wait_for_change(self, seen: int, timeout: float) -> int:
        """Block until a publish() after version `seen`, or `timeout` seconds;
        returns the current version. The lock is released while waiting and
        before the caller does anything with the result."""
        with self.cond:
            if self.version == seen:
                self.cond.wait(timeout=timeout)
            return self.version

    def frame(self) -> bytes:
        with self.lock:
            return self.frame_png
