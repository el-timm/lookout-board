"""Text rendering of the board, for development without hardware."""

from __future__ import annotations

import time

from board.config import Config
from board.geo import compass
from board.phase import classify
from board.tracker import Event


def describe_aircraft(ev: Event, cfg: Config) -> list[str]:
    a, i = ev.data, ev.info
    title = i.get("callsign") or i.get("registration") or ev.key.upper()
    airline = i.get("airline") or i.get("owner") or ""
    typ = i.get("type_name") or i.get("type") or "unknown type"
    reg = i.get("registration") or ""
    o, d = i.get("origin"), i.get("destination")
    route = f"{_ap(o)} -> {_ap(d)}" if o and d else "Route unknown"
    phase, _tone = classify(ev, cfg)
    line4 = f"{phase}: {int(a.get('alt_baro', 0)):,} ft, {int(a.get('gs') or 0)} kt, {a['dst']:.1f} nm {compass(a['dir'])}"
    lines = [f"{title}  {airline}".rstrip(), f"{typ} {reg}".strip(), route, line4]
    if i.get("photo"):
        lines.append(f"photo: {i['photo']}" + (f" (c) {i['photographer']}" if i.get("photographer") else ""))
    return lines


def describe_train(ev: Event, cfg: Config) -> list[str]:
    i = ev.info
    direction = i.get("direction") or "direction unknown"
    route = f"{i['origin_name']} -> {i['destination_name']}" if i.get("origin_name") else (i.get("description") or "")
    lines = [
        f"TRAIN  {i.get('railroad') or ''} {i.get('symbol') or ''}".rstrip(),
        f"{i.get('line') or ''}, {direction}" + (f", {i['speed_mph']} mph" if i.get("speed_mph") else ""),
        route,
        i.get("status") or i.get("typical_power") or "",
    ]
    if i.get("photo"):
        lines.append(f"photo: {i['photo']}")
    return [l for l in lines if l]


def _ap(ap: dict) -> str:
    return f"{ap.get('iata') or ap.get('icao')} {ap.get('city') or ''}".strip()


class ConsoleRenderer:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self._last = None

    def render(self, events: list[Event], idle: list[dict] | None = None) -> None:
        if not events:
            if self._last is not None:
                what = ", ".join(m["kind"] for m in (idle or [])) or "dark"
                print(f"[{_ts()}] board idle: {what}", flush=True)
                self._last = None
            return
        frame = []
        for ev in events:
            lines = describe_aircraft(ev, self.cfg) if ev.kind == "aircraft" else describe_train(ev, self.cfg)
            frame.append(lines)
        if frame == self._last:
            return
        self._last = frame
        width = self.cfg.display.width // 4
        print(f"[{_ts()}] " + "=" * width)
        for lines in frame:
            for l in lines:
                print("  " + l)
            print("  " + "-" * (width - 2), flush=True)


def _ts() -> str:
    return time.strftime("%H:%M:%S")
