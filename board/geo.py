"""Small geodesy helpers."""

import math

NM_PER_KM = 0.539957


def haversine_nm(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r_km = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r_km * math.asin(math.sqrt(a)) * NM_PER_KM


def bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    x = math.sin(dl) * math.cos(p2)
    y = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(x, y)) + 360) % 360


def local_xy_m(lat0: float, lon0: float, lat: float, lon: float) -> tuple[float, float]:
    """Flat-earth offset (east_m, north_m) of a point from an origin. Fine within ~50 km."""
    north = (lat - lat0) * 111_320.0
    east = (lon - lon0) * 111_320.0 * math.cos(math.radians(lat0))
    return east, north


def cross_track_m(lat: float, lon: float, lat1: float, lon1: float, lat2: float, lon2: float) -> tuple[float, float]:
    """Distance of a point from the infinite line through two points, in metres.

    Returns (cross_track_m, along_track_m): cross-track is unsigned; along-track
    is signed from point 1 toward point 2 (negative = before point 1).
    """
    px, py = local_xy_m(lat1, lon1, lat, lon)
    lx, ly = local_xy_m(lat1, lon1, lat2, lon2)
    length = math.hypot(lx, ly) or 1.0
    ux, uy = lx / length, ly / length
    along = px * ux + py * uy
    cross = abs(px * uy - py * ux)
    return cross, along


def compass(deg: float) -> str:
    names = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
    return names[int((deg + 22.5) // 45) % 8]


def sky_position(lat0: float, lon0: float, lat: float, lon: float, alt_ft: float) -> tuple[float, float]:
    """(azimuth, elevation) in degrees of something at lat, lon and alt_ft above
    the ground, seen from the location. The earth's curve drops a far aircraft
    by d^2 / 2R, which matters at the edge of radio range."""
    d_m = haversine_nm(lat0, lon0, lat, lon) / NM_PER_KM * 1000.0
    drop_m = d_m * d_m / (2 * 6371000.0)
    h_m = alt_ft * 0.3048 - drop_m
    el = math.degrees(math.atan2(h_m, max(1.0, d_m)))
    return bearing_deg(lat0, lon0, lat, lon), el
