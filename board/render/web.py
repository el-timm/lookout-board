"""Browser view of the board: the composed frame scaled up with an LED look,
plus what the tracker sees and buttons to simulate traffic.

Stdlib HTTP server in a daemon thread. Endpoints:
  GET  /             the front page: the screen view and the LED view, previewed
  GET  /led          the LED frame alone, as large as the window allows
  GET  /admin/debug  active event data: LED frame, nearest aircraft, events
  GET  /admin        the settings pages (board/render/admin.py)
  GET  /kiosk        full-screen board only, for a tablet or TV
  GET  /frame.png    the current frame, 1 pixel per LED
  GET  /state.json   nearest sightings, active events
  GET  /events       the same, pushed as Server-Sent Events (docs/push-updates.md)
  POST /simulate/aircraft   inject a fake arrival for 45 s
  POST /simulate/train      inject a train detection
  GET  /flights.json        the followed flights (board/flights.py); /flights/lookup,
                            /flights/search, /flights/airports; POST /flights/follow, /flights/unfollow
"""

from __future__ import annotations

import html
import io
import json
import logging
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

from board import config as cfgmod
from board import i18n
from board.config import Config
from board.frame import Composer, tile_model
from board.i18n import t
from board.render import admin
from board.render.admin import ICON_TAGS, _parse_receivers, _parse_settings, _raw_page
from board.state import BoardState
from board.tracker import Event

log = logging.getLogger(__name__)

PAGE = (Path(__file__).parent / "web.html").read_text().replace("{{ICONS}}", ICON_TAGS).replace("{{MARK}}", admin.MARK)
# The kiosk file stays as it is (Safari 12 on the iPad); the brand icons are
# spliced in here so Add to Home Screen gets the mark rather than a screenshot.
KIOSK = (Path(__file__).parent / "kiosk.html").read_text().replace("<title>", ICON_TAGS + "<title>", 1)
LED = (Path(__file__).parent / "led.html").read_text().replace("{{ICONS}}", ICON_TAGS)

# /events: sections the kiosk never needs (the debug page asks with ?debug=1),
# and how long the stream may go quiet before a ": ping" comment.
# Sections only the debug page wants; "events" carries ages that change every loop.
SSE_DEBUG_ONLY = ("sightings", "uptime_s", "events")
# The env section is pushed one key at a time ("env.sun", "env.weather", ...):
# the sun part changes every loop but is tiny, while the weather, sky and
# details parts are large and change rarely. The client knows these names.
SSE_ENV_KEYS = ("weather", "sky", "sun", "satellites", "flow", "sky_events", "next_up", "last", "units", "timezone",
                "idle", "panel3", "mentions", "details", "upcoming", "nature", "receivers", "map", "santa", "lang", "flights",
                "notice", "tls_port")
SSE_PING_S = 15


def _keepalive(sock) -> None:
    """TCP keepalive on a stream's socket: idle 60 s, then a probe every 20 s,
    three misses and the connection fails, so a screen that vanished without
    closing (asleep, off the Wi-Fi) ends its stream within about two minutes
    instead of sitting in the viewer count until the socket buffer fills."""
    import socket
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        tcp = socket.IPPROTO_TCP
        if hasattr(socket, "TCP_KEEPIDLE"):
            sock.setsockopt(tcp, socket.TCP_KEEPIDLE, 60)
        elif hasattr(socket, "TCP_KEEPALIVE"):          # macOS names the idle time this way
            sock.setsockopt(tcp, socket.TCP_KEEPALIVE, 60)
        if hasattr(socket, "TCP_KEEPINTVL"):
            sock.setsockopt(tcp, socket.TCP_KEEPINTVL, 20)
        if hasattr(socket, "TCP_KEEPCNT"):
            sock.setsockopt(tcp, socket.TCP_KEEPCNT, 3)
    except OSError:
        pass
STATIC_TYPES = {".jpg": "image/jpeg", ".png": "image/png", ".svg": "image/svg+xml",
                ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".json": "application/json"}

# A Southwest 737 MAX 8 seen on final one evening in December 2026, as a stand-in.
# Placed 1.3 nm south-west of the location, tracking north-east and descending,
# so the phase logic reads it as an arrival at the nearest airport that way.
SIM_AIRCRAFT = {
    "hex": "ac3aa8", "flight": "SWA3012", "r": "N8873S", "t": "B38M",
    "desc": "BOEING 737 MAX 8", "ownOp": "SOUTHWEST AIRLINES CO",
    "alt_baro": 2100, "gs": 145, "track": 50, "baro_rate": -700,
    "dst": 1.3, "dir": 215,
}


def sim_aircraft(cfg: Config) -> dict:
    import math
    loc = cfg.location
    d_nm, brg = SIM_AIRCRAFT["dst"], math.radians(SIM_AIRCRAFT["dir"])
    return dict(SIM_AIRCRAFT,
                lat=loc.lat + d_nm / 60 * math.cos(brg),
                lon=loc.lon + d_nm / 60 * math.sin(brg) / math.cos(math.radians(loc.lat)))


def _tls_context(cert_dir: Path):
    """An SSL context for the board's https port. The board keeps its own tiny
    certificate authority (ca.pem, ten years) and serves a certificate signed
    by it for its names (the hostname, hostname.local, localhost, the hotspot
    address). A tablet that installs and trusts the CA once, from /ca.crt,
    then opens the kiosk over https without warnings, which a home-screen web
    app on iOS needs, and a secure page is what lets the kiosk ask the device
    for its location. The certificate is remade when the names change or it
    is within a month of expiry; the CA stays, so the tablet trusts it still."""
    import socket
    import ssl
    import subprocess
    cert_dir.mkdir(parents=True, exist_ok=True)
    ca, ca_key = cert_dir / "ca.pem", cert_dir / "ca.key"
    cert, key = cert_dir / "cert.pem", cert_dir / "key.pem"
    host = (socket.gethostname().split(".")[0] or "lookout").lower()
    sans = f"DNS:{host},DNS:{host}.local,DNS:localhost,IP:127.0.0.1,IP:10.42.0.1"
    sans_file = cert_dir / "sans.txt"

    def run(*args: str) -> None:
        subprocess.run(list(args), check=True, capture_output=True)

    if not (ca.is_file() and ca_key.is_file()):
        run("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "3650", "-keyout", str(ca_key), "-out", str(ca),
            "-subj", "/CN=Lookout board CA", "-addext", "basicConstraints=critical,CA:TRUE", "-addext", "keyUsage=critical,keyCertSign,cRLSign")
        for f in (cert, key):
            f.unlink(missing_ok=True)
        log.info("made the board's certificate authority in %s", cert_dir)
    fresh = (cert.is_file() and key.is_file() and sans_file.is_file() and sans_file.read_text() == sans
             and subprocess.run(["openssl", "x509", "-checkend", str(30 * 86400), "-noout", "-in", str(cert)], capture_output=True).returncode == 0)
    if not fresh:
        csr, ext = cert_dir / "leaf.csr", cert_dir / "leaf.ext"
        ext.write_text(f"subjectAltName={sans}\nextendedKeyUsage=serverAuth\nkeyUsage=digitalSignature,keyEncipherment\nbasicConstraints=CA:FALSE\n")
        run("openssl", "req", "-new", "-newkey", "rsa:2048", "-nodes", "-keyout", str(key), "-out", str(csr), "-subj", f"/CN={host}.local")
        run("openssl", "x509", "-req", "-in", str(csr), "-CA", str(ca), "-CAkey", str(ca_key), "-CAcreateserial", "-days", "800",
            "-out", str(cert), "-extfile", str(ext))
        sans_file.write_text(sans)
        csr.unlink(missing_ok=True); ext.unlink(missing_ok=True)
        log.info("made the board's https certificate for %s", sans)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(str(cert), str(key))
    return ctx


class WebRenderer:
    def __init__(self, cfg: Config, state: BoardState):
        self.cfg = cfg
        self.state = state
        self.composer = Composer(cfg)
        self.port = cfg.display.web_port
        handler = _handler(cfg, state)
        server = ThreadingHTTPServer(("0.0.0.0", self.port), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        log.info("web view at http://localhost:%d/", self.port)
        front = getattr(cfg.display, "web_front_port", 0)
        if front and front != self.port:
            # The name alone (http://board.local/) reaches the board on the Pi;
            # elsewhere the port is privileged and the board just says so.
            try:
                plain = ThreadingHTTPServer(("0.0.0.0", front), handler)
                threading.Thread(target=plain.serve_forever, daemon=True).start()
                log.info("and http://localhost:%d/ (the name alone works)", front)
            except OSError as e:
                log.info("port %d not taken (%s); the board answers on %d", front, e.strerror or e, self.port)
        self.tls_port = cfg.display.web_tls_port
        if self.tls_port:
            try:
                ctx = _tls_context(Path(cfg.enrich.cache_dir) / "tls")
                tls = ThreadingHTTPServer(("0.0.0.0", self.tls_port), handler)
                tls.socket = ctx.wrap_socket(tls.socket, server_side=True)
                threading.Thread(target=tls.serve_forever, daemon=True).start()
                log.info("and https://localhost:%d/ (self-signed)", self.tls_port)
            except Exception as e:
                log.warning("https listener not started: %s", e)
                self.tls_port = 0

    def render(self, events: list[Event], idle: list[dict] | None = None) -> None:
        img = self.composer.compose(events, idle)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        self._png = buf.getvalue()

    def publish(self, sightings: list[dict], tracker_events: list[Event],
                visible: list[Event] | None = None, idle: list[dict] | None = None,
                env: dict | None = None) -> None:
        ceiling = self.cfg.aircraft.max_alt_ft
        zone = lambda a: a.get("alt_baro") not in (None, "ground") and \
            a["dst"] <= self.cfg.aircraft.radius_nm and (ceiling is None or a["alt_baro"] <= ceiling)
        nearest = sorted(sightings, key=lambda a: a["dst"])[:8]
        rows = [{
            "hex": a["hex"], "flight": a.get("flight") or "", "type": a.get("t") or "",
            "alt": a.get("alt_baro"), "gs": a.get("gs"), "rate": a.get("baro_rate") or a.get("geom_rate"),
            "dst": round(a["dst"], 1), "dir": int(a["dir"]), "in_zone": bool(zone(a)),
            "simulated": "expires" in a, "src": a.get("src"),
        } for a in nearest]
        evs = [{
            "kind": e.kind, "key": e.key, "age_s": int(e.age_s), "enriched": e.enriched,
            "title": e.info.get("callsign") or e.info.get("symbol") or e.key,
            "info": {k: v for k, v in e.info.items() if k != "photo_path"},
        } for e in tracker_events]
        # Tiles for native screens: the words are decided here, the layout there.
        tiles = [_public(tile_model(e, self.cfg)) for e in (visible or [])]
        env = dict(env or {})
        if env.get("last"):
            env["last"] = _public(env["last"])
        env["mentions"] = [_public(m) for m in env.get("mentions", [])]
        env["nature"] = [_public(m) for m in env.get("nature", [])]      # the bird tile models carry a photo_path
        if env.get("sky") and "figures" in env["sky"]:
            # The SVGs are served by URL, not shipped in every state poll.
            sky = dict(env["sky"])
            self.state.figures = sky.pop("figures") or {}
            env["sky"] = sky
        self.state.publish(self._png, rows, evs, tiles, [_public(m) for m in (idle or [])], env)


def _public(m: dict) -> dict:
    return {k: v for k, v in m.items() if k != "photo_path"}


def _handler(cfg: Config, state: BoardState):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # quiet
            pass

        def _send(self, code: int, body: bytes, ctype: str):
            try:
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                self.close_connection = True        # the client left mid-reply; nothing to log

        def _redirect(self, location: str, permanent: bool = False):
            self.send_response(301 if permanent else 303)
            self.send_header("Location", location)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def _move(self, address: str, source: str = "typed", name: str = "") -> str:
            """Move the board (board/places.py) and return the banner text."""
            from board import netid
            from board import places as placesmod
            return placesmod.move(cfg, address, source=source, name=name, ids=netid.fingerprint())

        def do_GET(self):
            path = self.path.split("?")[0]
            if path == "/":
                # The front door: the screen or the LED view, each with a live preview, and the settings.
                page = PAGE.replace("{{NAME}}", html.escape(cfgmod.board_name(cfg))).replace("{{WIDTH}}", str(cfg.display.width)) \
                           .replace("{{HEIGHT}}", str(cfg.display.height)) \
                           .replace("{{LABEL}}", html.escape(cfgmod.place_name(cfg) if cfg.location.place else cfg.location.label))
                self._send(200, page.encode(), "text/html; charset=utf-8")
            elif path == "/led":
                page = LED.replace("{{NAME}}", html.escape(cfgmod.board_name(cfg))).replace("{{WIDTH}}", str(cfg.display.width)) \
                          .replace("{{HEIGHT}}", str(cfg.display.height))
                self._send(200, page.encode(), "text/html; charset=utf-8")
            elif path == "/admin/debug":
                self._send(200, admin.debug_page(cfg).encode(), "text/html; charset=utf-8")
            elif path == "/kiosk":
                page = KIOSK.replace("{{WIDTH}}", str(cfg.display.width)).replace("{{HEIGHT}}", str(cfg.display.height)) \
                            .replace("{{NAME}}", html.escape(cfgmod.board_name(cfg)))
                self._send(200, page.encode(), "text/html; charset=utf-8")
            elif path.startswith("/admin/receivers/") and path.endswith("/raw"):
                self._raw_stream(unquote(path[len("/admin/receivers/"):-len("/raw")]))
            elif path.startswith("/admin/receivers/") and path.endswith("/stats.json"):
                device = unquote(path[len("/admin/receivers/"):-len("/stats.json")])
                self._send(200, json.dumps(state.receivers.tune_stats(device) if state.receivers else {}).encode(), "application/json")
            elif path.startswith("/admin/radios/"):
                device = unquote(path[len("/admin/radios/"):])
                row = state.receivers.receiver_of(device) if state.receivers else None
                self._send(200, _raw_page(cfg, device, row).encode(), "text/html; charset=utf-8")
            elif path == "/admin/receivers" or path.startswith("/admin/receivers/"):
                # The receivers page became Radios; old links (the README, bookmarks) still land.
                self._redirect("/admin/radios" + path[len("/admin/receivers"):], permanent=True)
            elif path == "/admin":
                status = admin.board_status(cfg, state, self.headers.get("Host") or f"localhost:{cfg.display.web_port}")
                self._send(200, admin.home_page(cfg, status).encode(), "text/html; charset=utf-8")
            elif path == "/admin/status.json":
                status = admin.board_status(cfg, state, self.headers.get("Host") or f"localhost:{cfg.display.web_port}")
                self._send(200, json.dumps(status).encode(), "application/json")
            elif path.startswith("/admin/") and path[7:] in admin.PAGES:
                q = parse_qs(self.path.split("?", 1)[1] if "?" in self.path else "")
                saved = "saved" in q
                extra = admin.page_extra(cfg, path[7:], moved=unquote(q.get("moved", [""])[0]), saved=saved,
                                         rx=state.snapshot()["env"].get("receivers") or {}, sources=state.sources, flights=state.flights)
                self._send(200, admin.settings_page(cfg, path[7:], saved=saved, extra=extra).encode(), "text/html; charset=utf-8")
            elif path == "/frame.png":
                self._send(200, state.frame(), "image/png")
            elif path == "/ca.crt":
                # The board's certificate authority, for a tablet to install and trust (docs/PI-SETUP.md).
                ca = Path(cfg.enrich.cache_dir) / "tls" / "ca.pem"
                if ca.is_file():
                    self.send_response(200)
                    self.send_header("Content-Type", "application/x-x509-ca-cert")
                    self.send_header("Content-Disposition", 'attachment; filename="lookout-board-ca.crt"')
                    body = ca.read_bytes()
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self._send(404, b"no certificate authority yet", "text/plain")
            elif path.startswith("/static/"):
                # Bundled files: images (planets, satellites, sources), the brand
                # mark, and the admin pages' stylesheet and script. Resolved
                # inside board/static only. Images are cached for a week; the
                # stylesheet, script and mark for a minute, so an edit shows soon.
                root = (Path(__file__).parent.parent / "static").resolve()
                p = (root / path[len("/static/"):]).resolve()
                if p.is_file() and str(p).startswith(str(root)) and p.suffix in STATIC_TYPES:
                    self.send_response(200)
                    self.send_header("Content-Type", STATIC_TYPES[p.suffix])
                    self.send_header("Content-Length", str(p.stat().st_size))
                    self.send_header("Cache-Control", "max-age=604800" if p.suffix in (".jpg", ".png") else "max-age=60")
                    self.end_headers()
                    self.wfile.write(p.read_bytes())
                else:
                    self._send(404, b"not found", "text/plain")
            elif path.startswith("/constellation/"):
                # Stick figure of a constellation as it sits in the sky now, by
                # IAU abbreviation: /constellation/Ori.svg (generated by the sky source).
                name = Path(path).name
                body = state.figures.get(name[:-4]) if name.endswith(".svg") else None
                if body:
                    self.send_response(200)
                    self.send_header("Content-Type", "image/svg+xml")
                    self.send_header("Content-Length", str(len(body.encode())))
                    self.send_header("Cache-Control", "no-store")   # redrawn as the sky turns
                    self.end_headers()
                    self.wfile.write(body.encode())
                else:
                    self._send(404, b"not found", "text/plain")
            elif path.startswith("/photo/"):
                # The local photo cache (aircraft and trains), downscaled by the enricher.
                name = Path(path).name
                p = Path(cfg.enrich.cache_dir) / name
                if name.startswith("photo-") and name.endswith(".jpg") and p.is_file() and p.stat().st_size > 0:
                    os.utime(p, None)       # in use: restart its expiry clock
                    self.send_response(200)
                    self.send_header("Content-Type", "image/jpeg")
                    self.send_header("Content-Length", str(p.stat().st_size))
                    self.send_header("Cache-Control", "max-age=86400")
                    self.end_headers()
                    self.wfile.write(p.read_bytes())
                else:
                    self._send(404, b"not found", "text/plain")
            elif path == "/state.json":
                self._send(200, json.dumps(state.snapshot()).encode(), "application/json")
            elif path == "/events":
                self._events()
            elif path == "/flights.json" or path.startswith("/flights/"):
                self._flights_get(path)
            else:
                self._send(404, b"not found", "text/plain")

        # Followed flights (board/flights.py) ---------------------------------

        def _flights_allowed(self) -> bool:
            """The kiosk may follow flights unless the Aircraft page says not;
            the settings pages always may (the request names them)."""
            if cfg.flights.screen_add:
                return True
            return "/admin" in (self.headers.get("Referer") or "")

        def _json(self, code: int, obj) -> None:
            self._send(code, json.dumps(obj).encode(), "application/json")

        def _flights_get(self, path: str) -> None:
            fl = state.flights
            if fl is None:
                self._json(503, {"ok": False, "message": "flights are not available"}); return
            q = parse_qs(urlparse(self.path).query, keep_blank_values=True)
            arg = lambda k: (q.get(k) or [""])[0].strip()
            if path == "/flights.json":
                self._json(200, dict(fl.summary(), lines=state.snapshot()["env"].get("flights", {}).get("lines", [])))
            elif path == "/flights/airports":
                self._json(200, {"ok": True, "results": [{"code": fl.airports.code(a), "icao": a["icao"], "name": a["name"], "city": a["city"], "region": a["region"], "country": a["country"]}
                                                        for a in fl.airports.search(arg("q"))]})
            elif not self._flights_allowed():
                self._json(403, {"ok": False, "message": t("Following flights from the screen is switched off on the Aircraft settings page.")})
            elif path == "/flights/lookup":
                rows, msg = fl.lookup(arg("ident"), arg("date"))
                self._json(200, {"ok": bool(rows), "results": rows, "message": msg})
            elif path == "/flights/search":
                rows, msg = fl.search(arg("from"), arg("to"), arg("date"))
                self._json(200, {"ok": bool(rows), "results": rows, "message": msg})
            else:
                self._send(404, b"not found", "text/plain")

        def _flights_post(self, path: str) -> None:
            fl = state.flights
            if fl is None:
                self._json(503, {"ok": False, "message": "flights are not available"}); return
            if not self._flights_allowed():
                self._json(403, {"ok": False, "message": t("Following flights from the screen is switched off on the Aircraft settings page.")}); return
            length = int(self.headers.get("Content-Length") or 0)
            form = parse_qs(self.rfile.read(length).decode(), keep_blank_values=True)
            arg = lambda k: (form.get(k) or [""])[0].strip()
            if path == "/flights/follow":
                fid, msg = fl.follow(fa_flight_id=arg("fa_flight_id") or None, ident=arg("ident") or None, when=arg("date") or None)
                self._json(200, {"ok": fid is not None, "id": fid, "message": msg, "flights": fl.summary()})
            elif path == "/flights/unfollow":
                ok = fl.unfollow(arg("id"))
                self._json(200, {"ok": ok, "message": "" if ok else t("That flight is no longer in the list."), "flights": fl.summary()})
            else:
                self._send(404, b"not found", "text/plain")

        def _raw_stream(self, device: str):
            """Server-Sent Events: the raw lines a receiver's decoder produces,
            as the manager taps them (about twice a second), until the page goes."""
            since = int(parse_qs(urlparse(self.path).query).get("since", ["0"])[0] or 0)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            out = self.wfile
            try:
                out.write(b"retry: 2000\n\n")
                quiet = 0.0
                while True:
                    seq, lines = state.receivers.raw_lines(device, since) if state.receivers else (0, [])
                    if lines:
                        since = lines[-1][0]
                        # ADS-B lines name the aircraft by address only; add what it is registered as.
                        lines = [(q, t, text, state.receivers.registration(text.split(",")[4]) if text.startswith("MSG,") and text.count(",") > 4 else None)
                                 for q, t, text in lines]
                        out.write(f"event: lines\ndata: {json.dumps(lines)}\n\n".encode())
                        quiet = 0.0
                    else:
                        quiet += 0.5
                        if quiet >= SSE_PING_S:
                            out.write(b": ping\n\n")
                            quiet = 0.0
                    out.flush()
                    time.sleep(0.5)
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            finally:
                self.close_connection = True

        def _events(self):
            """Server-Sent Events: the full state once, then each top-level section
            of the snapshot again whenever its JSON changes (docs/push-updates.md).
            One thread per screen; the thread ends quietly when the screen goes."""
            debug = parse_qs(urlparse(self.path).query).get("debug", [""])[0] == "1"
            skip = () if debug else SSE_DEBUG_ONLY
            _keepalive(self.connection)             # a tablet that sleeps is noticed within two minutes, not never
            state.viewer_opened()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "keep-alive")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()
            out = self.wfile

            def emit(name: str, data: str) -> None:
                out.write(f"event: {name}\ndata: {data}\n\n".encode())

            try:
                out.write(b"retry: 2000\n\n")
                with state.lock:
                    version = state.version
                if version == 0:
                    # Just started: the loop has not published yet, and a screen handed
                    # the empty state would paint a black board. Say so, then wait.
                    emit("waiting", json.dumps({"reason": "starting"}))
                    out.flush()
                    deadline = time.time() + 120
                    while version == 0 and time.time() < deadline:
                        version = state.wait_for_change(0, timeout=5)
                        if version == 0:
                            out.write(b": ping\n\n")
                            out.flush()
                snap = state.snapshot()                 # never hold the lock while writing to the socket
                emit("hello", json.dumps({"server_started": int(state.started), "now": time.time(), "version": version}))
                emit("state", json.dumps(snap))
                out.flush()
                def sections(snap):
                    """(name, value) pairs the stream diffs: top-level keys, with env split per key."""
                    for key, value in snap.items():
                        if key in skip:
                            continue
                        if key == "env" and isinstance(value, dict):
                            # Known keys go one at a time; anything new rides as one "env.other" event
                            # so an unlisted key never makes the whole env resend every loop.
                            for k, v in value.items():
                                if k in SSE_ENV_KEYS:
                                    yield f"env.{k}", v
                            other = {k: v for k, v in value.items() if k not in SSE_ENV_KEYS}
                            if other:
                                yield "env.other", other
                        else:
                            yield key, value
                # Fields that tick every loop and that the screen now computes for
                # itself from epochs do not count as a change.
                volatile = ("age_s", "timer", "timer_short", "ago", "start_in_s", "in_min", "in_s", "eta_min")
                def fingerprint(v):
                    if isinstance(v, dict):
                        return {k: fingerprint(x) for k, x in v.items() if k not in volatile}
                    if isinstance(v, list):
                        return [fingerprint(x) for x in v]
                    return v
                last = {k: json.dumps(fingerprint(v), sort_keys=True) for k, v in sections(snap)}
                last_write = time.time()
                while True:
                    version = state.wait_for_change(version, timeout=SSE_PING_S)
                    snap = state.snapshot()
                    changed = []
                    for key, value in sections(snap):
                        fp = json.dumps(fingerprint(value), sort_keys=True)
                        if fp != last.get(key):
                            last[key] = fp
                            changed.append((key, json.dumps(value)))
                    if changed:
                        # Coalesce: a section goes out at most once a second, however
                        # often the board publishes.
                        time.sleep(max(0.0, 1.0 - (time.time() - last_write)))
                        for key, s in changed:
                            emit(key, s)
                    elif time.time() - last_write < SSE_PING_S:
                        continue
                    # The server's clock rides along with every write (and stands in
                    # for the keepalive when there is nothing else to say), so a screen
                    # that took its offset from hello while the clock was wrong (a Pi
                    # has no battery clock: it boots on its last saved time and NTP
                    # steps it minutes later) re-anchors within one push, not on the
                    # next reconnect.
                    emit("now", json.dumps({"now": time.time()}))
                    out.flush()
                    last_write = time.time()
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass                                    # the screen went away
            finally:
                state.viewer_closed()
                self.close_connection = True

        def do_POST(self):
            if self.path.startswith("/flights/"):
                self._flights_post(self.path.split("?")[0])
                return
            if self.path == "/simulate/flight":
                # A followed flight most of the way here (board/flights.py).
                det = state.flights.simulate() if state.flights else None
                if det:
                    state.simulate_generic(det)
                self._send(200, b"ok" if det else b"nothing to simulate", "text/plain")
                return
            if self.path == "/admin/location/main-airport":
                length = int(self.headers.get("Content-Length") or 0)
                form = parse_qs(self.rfile.read(length).decode(), keep_blank_values=True)
                icao = (form.get("icao") or [""])[0].strip()
                if icao and admin.set_main_airport(cfg, icao):
                    cfgmod.reload_if_changed(cfg)
                    log.info("main airport is now %s", icao)
                    self._redirect("/admin/location?moved=" + quote(t("{icao} is the main airport now.", icao=icao)))
                else:
                    self._redirect("/admin/location?moved=" + quote(t("Move failed: that airport is not in the list.")))
                return
            if self.path == "/admin/move":
                length = int(self.headers.get("Content-Length") or 0)
                form = parse_qs(self.rfile.read(length).decode(), keep_blank_values=True)
                address = (form.get("address") or [""])[0].strip()
                if not address:
                    self._send(400, b"address needed", "text/plain"); return
                note = self._move(address, source=(form.get("source") or ["typed"])[0], name=(form.get("name") or [""])[0])
                state.set_notice(None)                  # any move answers the place watch's question
                if (self.headers.get("Accept") or "").startswith("text/plain") or "fetch" in (self.headers.get("X-Requested-With") or "").lower():
                    self._send(200, note.encode(), "text/plain; charset=utf-8")
                else:
                    self._redirect("/admin/location?moved=" + quote(note))
                return
            if self.path == "/admin/notice/dismiss":
                length = int(self.headers.get("Content-Length") or 0)
                form = parse_qs(self.rfile.read(length).decode(), keep_blank_values=True)
                state.dismiss_notice((form.get("id") or [""])[0])
                self._send(200, b"ok", "text/plain")
                return
            if self.path.startswith("/admin/places/"):
                # The saved places card: go to one, save the current spot under a name, rename, forget.
                from board import places as placesmod
                length = int(self.headers.get("Content-Length") or 0)
                form = parse_qs(self.rfile.read(length).decode(), keep_blank_values=True)
                name = (form.get("name") or [""])[0].strip()
                action = self.path[len("/admin/places/"):]
                if action in ("go", "switch"):
                    p = placesmod.by_name(cfgmod.places(cfg), name)
                    note = self._move(f"{p['lat']}, {p['lon']}", name=p["name"]) if p else t("Move failed: no saved place called {name}.", name=name)
                    if p:
                        state.set_notice(None)
                elif action == "here":
                    # "We are at <name>": this network is that place's, no move.
                    from board import netid
                    ok = placesmod.learn_place(cfg, name, netid.fingerprint())
                    if ok:
                        cfgmod.reload_if_changed(cfg)
                        state.set_notice(None)
                    note = t("This network now belongs to {name}.", name=name) if ok else t("Move failed: no saved place called {name}.", name=name)
                elif action == "forget-network":
                    nid = (form.get("id") or [""])[0].strip()
                    ok = placesmod.forget_network(cfg, name, nid)
                    if ok:
                        cfgmod.reload_if_changed(cfg)
                    note = t("{name} no longer knows that network.", name=name) if ok else t("Move failed: no saved place called {name}.", name=name)
                elif action == "save":
                    # The place the board is at now becomes a saved place under this name.
                    note = self._move(f"{cfg.location.lat}, {cfg.location.lon}", name=name) if name else t("Move failed: a name is needed.")
                elif action in ("rename", "forget"):
                    new = (form.get("new_name") or [""])[0].strip()
                    ok = admin.edit_places(cfg, action, name, new)
                    if ok:
                        cfgmod.reload_if_changed(cfg)
                        note = t("{old} is now called {new}.", old=name, new=new) if action == "rename" else t("Forgot {name}.", name=name)
                    else:
                        note = t("Move failed: no saved place called {name}.", name=name) if action == "forget" else t("Move failed: that name is taken or blank.")
                else:
                    self._send(404, b"no such action", "text/plain"); return
                self._redirect("/admin/location?moved=" + quote(note))
                return
            if self.path.startswith("/admin/receivers/") and self.path.endswith(("/gain", "/sweep")) and state.receivers:
                device, action = unquote(self.path[len("/admin/receivers/"):]).rsplit("/", 1)
                length = int(self.headers.get("Content-Length") or 0)
                form = parse_qs(self.rfile.read(length).decode(), keep_blank_values=True)
                if action == "gain":
                    gain = (form.get("gain") or ["auto"])[0]
                    from board.receivers.presets import GAIN_CHOICES
                    if gain not in GAIN_CHOICES:
                        self._send(400, b"bad gain", "text/plain"); return
                    # Apply now and save: the tune page is the receiver's own settings.
                    entries = [dict(e, gain=gain) if e["device"] == device else e for e in cfg.receivers]
                    state.receivers.clear_gain(device)
                    cfgmod.save_receivers(cfg, entries)
                    cfgmod.reload_if_changed(cfg)
                    log.info("receivers: gain on %s set to %s from the tune page", device, gain)
                else:
                    if (form.get("action") or ["start"])[0] == "cancel":
                        state.receivers.cancel_sweep(device)
                    elif not state.receivers.start_sweep(device):
                        self._send(400, b"no ADS-B receiver on that dongle", "text/plain"); return
                self._send(200, b"ok", "text/plain")
                return
            if self.path in ("/admin/radios/receivers", "/admin/receivers"):
                length = int(self.headers.get("Content-Length") or 0)
                form = parse_qs(self.rfile.read(length).decode(), keep_blank_values=True)
                try:
                    entries = _parse_receivers(form)
                    cfgmod.save_receivers(cfg, entries)
                    cfgmod.reload_if_changed(cfg)      # the manager diffs the new list on its next tick
                    log.info("receivers saved: %s", ", ".join(f"{r['device']}:{r['listen']}" for r in entries) or "none")
                except ValueError as e:
                    extra = admin.page_extra(cfg, "radios", rx=state.snapshot()["env"].get("receivers") or {}, sources=state.sources, flights=state.flights)
                    self._send(400, admin.settings_page(cfg, "radios", error=str(e), extra=extra).encode(), "text/html; charset=utf-8")
                    return
                self._redirect("/admin/radios?saved=1")
                return
            if self.path in ("/admin/update/check", "/admin/update/now", "/admin/update/restart"):
                up = getattr(state, "updater", None)
                ok = bool(up) and {"check": up.check_now, "now": up.update_now, "restart": up.restart_now}[self.path.rsplit("/", 1)[1]]()
                self._send(200 if ok else 409, b"ok" if ok else b"updates are off here", "text/plain")
                return
            if self.path == "/admin/set":
                # One row saved by admin.js: the row's own fields, validated as a
                # page save would, written and applied; the answer is JSON with
                # the page's intro re-rendered so the page reads the change back.
                length = int(self.headers.get("Content-Length") or 0)
                form = parse_qs(self.rfile.read(length).decode(), keep_blank_values=True)
                pid = (form.get("_page") or [""])[0]
                try:
                    values = admin.changed_only(cfg, _parse_settings(form, only=admin.set_keys(form)))
                    if values:
                        cfgmod.save_settings(cfg, values)
                        cfgmod.reload_if_changed(cfg)
                        i18n.activate(cfg.display.language)        # the reply and the next page render in the new language
                        log.info("settings saved and applied: %s", {f"{s}.{k}": v for (s, k), v in values.items()})
                    reply = {"ok": True, "summary": admin.page_intro(pid, cfg) if pid in admin.PAGES else "",
                             "values": {f"{s}.{k}": v for (s, k), v in values.items()}}
                except admin.BadValue as e:
                    reply = {"ok": False, "name": e.name, "message": e.message}
                except ValueError as e:
                    reply = {"ok": False, "message": str(e)}
                self._send(200, json.dumps(reply).encode(), "application/json")
                return
            if self.path.startswith("/admin/") and self.path[7:] in admin.PAGES:
                # A page's Save button (a browser without JavaScript): every
                # row on that page, then back to the page.
                pid = self.path[7:]
                length = int(self.headers.get("Content-Length") or 0)
                form = parse_qs(self.rfile.read(length).decode(), keep_blank_values=True)
                try:
                    values = admin.changed_only(cfg, _parse_settings(form, only=admin.page_keys(pid)))
                    if values:
                        cfgmod.save_settings(cfg, values)
                        cfgmod.reload_if_changed(cfg)      # apply now, so the page re-renders with the new values
                        log.info("settings saved and applied: %s", {f"{s}.{k}": v for (s, k), v in values.items()})
                except ValueError as e:
                    extra = admin.page_extra(cfg, pid, rx=state.snapshot()["env"].get("receivers") or {}, sources=state.sources, flights=state.flights)
                    self._send(400, admin.settings_page(cfg, pid, error=str(e), extra=extra).encode(), "text/html; charset=utf-8")
                    return
                self.send_response(303)
                self.send_header("Location", f"/admin/{pid}?saved=1")
                self.end_headers()
            elif self.path == "/simulate/aircraft":
                state.simulate_aircraft(sim_aircraft(cfg), seconds=45)
                self._send(200, b"ok", "text/plain")
            elif self.path == "/simulate/high":
                # A Copa 737 MAX at cruise, 5 nm out: above the ceiling, inside the high radius.
                state.simulate_aircraft(dict(sim_aircraft(cfg), hex="0c21e0", flight="CMP403", r="HP-9901CMP", t="B38M",
                                             desc="BOEING 737 MAX 8", ownOp="COPA AIRLINES", alt_baro=28000, gs=459,
                                             track=181, baro_rate=0, dst=5.0, dir=25), seconds=45)
                self._send(200, b"ok", "text/plain")
            elif self.path == "/simulate/bird":
                from board.sources.birds import BirdDetector
                from board.config import place_name
                d = {"key": f"sim-{int(time.time())}", "source": "simulated", "name": "Northern Cardinal",
                     "sci_name": "Cardinalis cardinalis", "count": 2, "where": t("{place} (simulated)", place=place_name(cfg)),
                     "when": t("just now"), "link": None}
                d.update(BirdDetector(cfg)._photo("Northern Cardinal") or {})
                state.simulate_bird(d)
                self._send(200, b"ok", "text/plain")
            elif self.path == "/simulate/train":
                state.simulate_train("northbound")
                self._send(200, b"ok", "text/plain")
            elif self.path == "/simulate/eot":
                # What the end-of-train decoder would report for the local
                # freight: a moving rear-end device with a healthy brake pipe.
                state.simulate_train(None, source="eot", key="eot-69686", unit_addr=69686, pressure_psig=78,
                                     moving=True, marker_light=True, battery="OK 92%", signal_db=18.5, dpu=False)
                self._send(200, b"ok", "text/plain")
            elif self.path.startswith("/simulate/") and self.path[10:] in state.sources and hasattr(state.sources[self.path[10:]], "simulate"):
                # An extra source's own fake detection (docs/more-sources.md).
                det = state.sources[self.path[10:]].simulate()
                if det:
                    state.simulate_generic(det)
                self._send(200, b"ok" if det else b"nothing to simulate", "text/plain")
            else:
                self._send(404, b"not found", "text/plain")

    return Handler
