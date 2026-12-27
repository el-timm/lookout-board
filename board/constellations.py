"""Constellation stick figures as SVG, drawn as they sit in the sky right now.

Line data is d3-celestial's constellations.lines.json (Olaf Frohn, BSD-3),
bundled in board/static: for each IAU abbreviation, polylines in right
ascension and declination. Each figure is converted to the observer's
altitude and azimuth and projected on a tangent plane around its center, so
it appears the way it does when you face it: up is up, right is to your
right. Overlays give the bearings: the horizon (if it is in frame), the
ecliptic (the path of the Sun, Moon and planets), the celestial equator, and
any planet or the Moon that falls inside the frame.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import ephem

from board.i18n import t

DATA = Path(__file__).parent / "static" / "constellations.lines.json"
_lines: dict[str, list[list[list[float]]]] | None = None

COMPASS = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]


def _load() -> dict[str, list[list[list[float]]]]:
    global _lines
    if _lines is None:
        feats = json.loads(DATA.read_text())["features"]
        _lines = {f["id"]: f["geometry"]["coordinates"] for f in feats}
    return _lines


def _altaz(obs: ephem.Observer, ra_deg: float, dec_deg: float) -> tuple[float, float]:
    b = ephem.FixedBody()
    b._ra, b._dec, b._epoch = math.radians(ra_deg), math.radians(dec_deg), ephem.J2000
    b.compute(obs)
    return math.degrees(float(b.alt)), math.degrees(float(b.az))


class _Frame:
    """Gnomonic projection around a center direction, scaled to a square viewBox."""

    def __init__(self, alt_c: float, az_c: float, size: int, height: int | None = None):
        self.a0, self.z0, self.size = math.radians(alt_c), math.radians(az_c), size
        self.height = height or size
        self.scale, self.ox, self.oy = 1.0, 0.0, 0.0

    def tangent(self, alt: float, az: float) -> tuple[float, float] | None:
        a, z = math.radians(alt), math.radians(az)
        cosc = math.sin(self.a0) * math.sin(a) + math.cos(self.a0) * math.cos(a) * math.cos(z - self.z0)
        if cosc <= 0.15:            # behind or too far round the sphere to draw sensibly
            return None
        x = math.cos(a) * math.sin(z - self.z0) / cosc
        y = (math.cos(self.a0) * math.sin(a) - math.sin(self.a0) * math.cos(a) * math.cos(z - self.z0)) / cosc
        return x, -y                # SVG y grows downward

    def fit(self, pts: list[tuple[float, float]], pad: float, min_span: float = 0.55) -> None:
        # min_span (tangent-plane units, about radians) keeps a small
        # constellation from being blown up to fill the frame, so figures keep
        # a sense of their real size and the overlays show some sky around them.
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        span_x = max(max(xs) - min(xs), min_span)
        span_y = max(max(ys) - min(ys), min_span)
        self.scale = min((self.size - 2 * pad) / span_x, (self.height - 2 * pad) / span_y)
        self.ox, self.oy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2

    def to_svg(self, tp: tuple[float, float]) -> tuple[float, float]:
        return self.size / 2 + (tp[0] - self.ox) * self.scale, self.height / 2 + (tp[1] - self.oy) * self.scale

    def inside(self, p: tuple[float, float], margin: float = 0) -> bool:
        return -margin <= p[0] <= self.size + margin and -margin <= p[1] <= self.height + margin


def sky_figure(abbr: str, obs: ephem.Observer, bodies: list[dict], size: int = 100, height: int = 150) -> dict | None:
    """SVG of the constellation as seen now, plus where to look.

    bodies: [{name, alt, az}] for the planets and Moon that are up.
    Returns {"svg": str, "alt": int, "az": int, "dir": str} or None if unknown
    or below the horizon.
    """
    lines = _load().get(abbr)
    if not lines:
        return None
    segs = [[_altaz(obs, ra, dec) for ra, dec in line] for line in lines]
    pts = [p for s in segs for p in s]
    # Center: mean direction vector (robust to azimuth wrap).
    vx = sum(math.cos(math.radians(a)) * math.sin(math.radians(z)) for a, z in pts)
    vy = sum(math.cos(math.radians(a)) * math.cos(math.radians(z)) for a, z in pts)
    vz = sum(math.sin(math.radians(a)) for a, z in pts)
    alt_c = math.degrees(math.atan2(vz, math.hypot(vx, vy)))
    az_c = math.degrees(math.atan2(vx, vy)) % 360
    if alt_c < 0:
        return None
    fr = _Frame(alt_c, az_c, size, height)
    proj = [[fr.tangent(a, z) for a, z in s] for s in segs]
    flat = [p for s in proj for p in s if p]
    fr.fit(flat, pad=14)

    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {height}" font-family="-apple-system, Helvetica, sans-serif">',
           f'<rect width="{size}" height="{height}" fill="#000"/>']

    def polyline(samples: list[tuple[float, float]], style: str, label: str | None = None, color: str = "#888") -> None:
        """Draw the in-frame runs of a sampled great-circle-ish curve."""
        run: list[tuple[float, float]] = []
        runs: list[list[tuple[float, float]]] = []
        for alt, az in samples:
            tp = fr.tangent(alt, az)
            p = fr.to_svg(tp) if tp else None
            if p and fr.inside(p, margin=size):
                run.append(p)
            elif run:
                runs.append(run)
                run = []
        if run:
            runs.append(run)
        for r in runs:
            if len(r) < 2:
                continue
            d = " ".join(f"{'M' if i == 0 else 'L'}{x:.1f},{y:.1f}" for i, (x, y) in enumerate(r))
            out.append(f'<path d="{d}" {style}/>')
            if label:
                # Put the label on the first in-frame point of the run.
                for x, y in r:
                    if 0 <= x <= size and 0 <= y <= height:
                        out.append(f'<text x="{min(max(x, 2), size - 22):.1f}" y="{min(max(y - 1.5, 5), height - 1):.1f}" '
                                   f'font-size="4" fill="{color}">{label}</text>')
                        break

    # Horizon: the ground line, with a darker band below it.
    horizon = [(0.0, az) for az in range(int(az_c) - 120, int(az_c) + 121, 2)]
    below = [(-6.0, az) for az in range(int(az_c) - 120, int(az_c) + 121, 2)]
    polyline(below, 'stroke="#333" stroke-width="12" fill="none" opacity="0.9"')
    polyline(horizon, 'stroke="#bbb" stroke-width="1.4" fill="none"', t("horizon"), "#ccc")
    # Celestial equator and ecliptic.
    equator = [_altaz(obs, ra, 0.0) for ra in range(0, 361, 3)]
    polyline(equator, 'stroke="#7fa7ff" stroke-width="1" stroke-dasharray="2,2" fill="none"', t("equator"), "#9fbfff")
    ecl = []
    for lon in range(0, 361, 3):
        eq = ephem.Equatorial(ephem.Ecliptic(math.radians(lon), 0.0, epoch=ephem.J2000), epoch=ephem.J2000)
        ecl.append(_altaz(obs, math.degrees(float(eq.ra)), math.degrees(float(eq.dec))))
    polyline(ecl, 'stroke="#ffcc33" stroke-width="1.1" stroke-dasharray="3,2" fill="none"', t("ecliptic"), "#ffd54a")

    # The figure itself.
    out.append('<g stroke="#fff" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round" fill="none">')
    for s in proj:
        ps = [fr.to_svg(tp) for tp in s if tp]
        if len(ps) >= 2:
            out.append('<path d="' + " ".join(f"{'M' if i == 0 else 'L'}{x:.1f},{y:.1f}" for i, (x, y) in enumerate(ps)) + '"/>')
    out.append('</g><g fill="#fff">')
    seen = set()
    for s in proj:
        for tp in s:
            if not tp:
                continue
            x, y = fr.to_svg(tp)
            key = (round(x, 1), round(y, 1))
            if key not in seen:
                seen.add(key)
                out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="2.2"/>')
    out.append("</g>")

    # Planets and the Moon that fall inside the frame.
    for b in bodies:
        tp = fr.tangent(b["alt"], b["az"])
        if not tp:
            continue
        x, y = fr.to_svg(tp)
        if 0 <= x <= size and 0 <= y <= height:
            out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3" fill="#ffb000"/>'
                       f'<text x="{min(x + 4, size - 20):.1f}" y="{y + 1.5:.1f}" font-size="4.5" fill="#ffb000">{b["name"]}</text>')

    out.append("</svg>")
    return {"svg": "".join(out), "alt": int(round(alt_c)), "az": int(round(az_c)),
            "dir": COMPASS[int((az_c + 22.5) // 45) % 8]}
