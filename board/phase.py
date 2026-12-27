"""Say what an aircraft in the zone is doing, relative to the nearby airports.

The zone itself is just "within the radius, below the ceiling": everything is
captured. This module only chooses the wording: arriving at or departing from
whichever nearby airport fits the aircraft and its track, on which runway, a
go-around, a helicopter, or an overflight.

Airport kinds matter: a jet climbing at 2,500 fpm did not leave a grass strip,
and only a helicopter is going to a hospital helipad.
"""

from __future__ import annotations


from board.config import Airport, Config
from board.geo import bearing_deg, compass, cross_track_m, haversine_nm
from board.i18n import t
from board.tracker import Event

CLIMB_FPM = 250
ARRIVE_CONE_DEG = 40
DEPART_CONE_DEG = 70            # departures turn on course soon after takeoff

# How far from an airport of each kind an aircraft can be and still be
# "arriving" or "departing" there, in nm.
RANGE_NM = {"large_airport": 15, "medium_airport": 12, "small_airport": 6, "heliport": 4}
RANK = {"large_airport": 0, "medium_airport": 1, "small_airport": 2, "heliport": 3}

# Established on a runway's extended centerline: within this cross-track
# distance and this many degrees of the runway heading. Parallel runways at a
# big airport are typically 1,000 m or more apart, so 400 m is unambiguous.
RUNWAY_CROSS_M = 400
RUNWAY_ALIGN_DEG = 15


def classify(ev: Event, cfg: Config) -> tuple[str, str]:
    """Returns (text, tone). tone is one of arrival, departure, alert, info."""
    a = ev.data
    rate = a.get("baro_rate") or a.get("geom_rate") or 0
    alt = a.get("alt_baro") or 0
    gs = a.get("gs") or 0
    track = a.get("track")
    heli = a.get("category") == "A7"
    cands = _candidates(a, cfg, heli, alt, gs)

    if ev.saw_descent and rate > CLIMB_FPM and alt < 6000 and cands:
        return t("Go-around at {airport}", airport=cands[0][1].label), "alert"

    # Pass 1: the track points at (or away from) the airport. Pass 2: close to
    # a big airport and low, which covers base legs and early turns on departure.
    if rate < -CLIMB_FPM:
        for relaxed in (False, True):
            for dist, ap in cands:
                if relaxed:
                    # Descending through 7,000 ft within 12 nm of a major airport is an
                    # arrival being vectored (AAL1159, 2026-12-17: turned north at 7,000 ft).
                    hit = ap.kind in ("large_airport", "medium_airport") and dist <= 12 and alt < 8000
                else:
                    hit = track is not None and \
                        _angle_diff(track, bearing_deg(a["lat"], a["lon"], ap.lat, ap.lon)) <= ARRIVE_CONE_DEG
                if hit:
                    rw = _runway(ev, a, ap, ap.arrival_runways)
                    text = t("Arriving {airport} on {runway}", airport=ap.label, runway=rw) if rw \
                        else t("Arriving {airport}", airport=ap.label)
                    return text, "arrival"
    elif rate > CLIMB_FPM:
        for relaxed in (False, True):
            for dist, ap in cands:
                if relaxed:
                    hit = ap.kind in ("large_airport", "medium_airport") and dist <= 10 and alt < 9000
                else:
                    hit = track is not None and \
                        _angle_diff(track, bearing_deg(ap.lat, ap.lon, a["lat"], a["lon"])) <= DEPART_CONE_DEG
                if hit:
                    rw = _runway(ev, a, ap, ap.departure_runways)
                    text = t("Departing {airport} off {runway}", airport=ap.label, runway=rw) if rw \
                        else t("Departing {airport}", airport=ap.label)
                    return text, "departure"

    return _overflight_text(heli, rate, track), "info"


def _overflight_text(heli: bool, rate: float, track: float | None) -> str:
    """'Overflying, climbing NE' and its kin: one whole sentence per case, so a
    language pack can reorder the words (docs/languages.md). The compass
    letters are a placeholder and stay as they are."""
    d = compass(track) if track is not None else None
    if heli:
        if rate < -CLIMB_FPM:
            return t("Helicopter, descending {dir}", dir=d) if d else t("Helicopter, descending")
        if rate > CLIMB_FPM:
            return t("Helicopter, climbing {dir}", dir=d) if d else t("Helicopter, climbing")
        return t("Helicopter, level {dir}", dir=d) if d else t("Helicopter, level")
    if rate < -CLIMB_FPM:
        return t("Overflying, descending {dir}", dir=d) if d else t("Overflying, descending")
    if rate > CLIMB_FPM:
        return t("Overflying, climbing {dir}", dir=d) if d else t("Overflying, climbing")
    return t("Overflying, level {dir}", dir=d) if d else t("Overflying, level")


def runway_for(a: dict, ap: Airport) -> str | None:
    """The runway whose extended centerline this aircraft is established on, e.g. '5L'."""
    track = a.get("track")
    if track is None or a.get("lat") is None:
        return None
    best = None
    for rw in ap.runways:
        try:
            cross, _along = cross_track_m(a["lat"], a["lon"], rw["le_lat"], rw["le_lon"], rw["he_lat"], rw["he_lon"])
        except (KeyError, TypeError):
            continue
        if cross > RUNWAY_CROSS_M:
            continue
        le_hdg = bearing_deg(rw["le_lat"], rw["le_lon"], rw["he_lat"], rw["he_lon"])
        if _angle_diff(track, le_hdg) <= RUNWAY_ALIGN_DEG:
            ident = rw["le"]
        elif _angle_diff(track, (le_hdg + 180) % 360) <= RUNWAY_ALIGN_DEG:
            ident = rw["he"]
        else:
            continue
        if best is None or cross < best[0]:
            best = (cross, ident)
    return _pretty(best[1]) if best else None


def _runway(ev: Event, a: dict, ap: Airport, fallback: str) -> str:
    """The runway to name, e.g. '5L', or '' when none can be worked out."""
    # Latch the runway once seen: a departure turns away from the centerline
    # within a mile or two, but it still left from that runway.
    if ev.runway is None:
        ev.runway = runway_for(a, ap)
    return ev.runway or fallback


def _pretty(ident: str) -> str:
    return ident.lstrip("0") or ident


def _candidates(a: dict, cfg: Config, heli: bool, alt: float, gs: float) -> list[tuple[float, Airport]]:
    """Airports this aircraft could plausibly be using, best first."""
    out = []
    for ap in cfg.airports:
        if ap.kind == "heliport" and not heli:
            continue
        if ap.kind == "small_airport" and not heli and (alt > 3500 or gs > 160):
            continue
        d = haversine_nm(a["lat"], a["lon"], ap.lat, ap.lon)
        if d <= RANGE_NM.get(ap.kind, 12):
            out.append((d, ap))
    if heli:
        # A helicopter goes to the pad, not the airline runway, when both fit.
        return sorted(out, key=lambda x: (-RANK[x[1].kind], x[0]))
    return sorted(out, key=lambda x: (RANK[x[1].kind], x[0]))


def _angle_diff(x: float, y: float) -> float:
    return abs((x - y + 180) % 360 - 180)
