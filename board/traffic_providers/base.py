"""What a traffic provider is (docs/traffic-providers.md).

One module per provider in this package, each defining a `PROVIDER`. A
provider fetches incidents near a point and returns them in the DriveNC
event shape that `board/sources/traffic.py` turns into tiles, so the tile
and its detail rows are written once for every feed. Modules here import
only the standard library, `requests` and `board.i18n`: `board.config` reads
the registry at import time to list the choices, so nothing here may import
it back.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable

import requests

from board.i18n import t

Fetch = Callable[[requests.Session, float, float, float, str], list]


def _anywhere(lat: float, lon: float) -> bool:
    return True


@dataclass(frozen=True)
class Provider:
    id: str                      # the value of sources.traffic.provider
    name: str                    # "TomTom", "NCDOT DriveNC"
    link: str                    # where the free key comes from
    help: str                    # one sentence for the setting's help
    fetch: Fetch                 # (session, lat, lon, radius_mi, key) -> events in the DriveNC shape
    poll_s: float = 600          # default seconds between requests
    region: str | None = None    # None: worldwide; else the place it covers, "North Carolina"
    covers: Callable[[float, float], bool] = field(default=_anywhere)   # is the point inside the region
    source_text: Callable[[dict], str] | None = None                    # the sheet's Source row; default below

    @property
    def worldwide(self) -> bool:
        return self.region is None

    @property
    def label(self) -> str:
        """The choice as the settings page names it."""
        return f"{self.name} ({self.region or 'worldwide'})"

    def source_row(self, ev: dict) -> str:
        if self.source_text:
            return self.source_text(ev)
        return t("{name} traffic, incident {id}", name=self.name, id=ev.get("ID"))


def iso_epoch(value) -> float | None:
    """An ISO 8601 time as Unix seconds, or None."""
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def midpoint(geometry: dict) -> tuple[float, float] | None:
    """(lat, lon) of a GeoJSON Point or the middle of a LineString."""
    coords = (geometry or {}).get("coordinates")
    if not coords:
        return None
    if (geometry or {}).get("type") == "Point":
        return float(coords[1]), float(coords[0])
    mid = coords[len(coords) // 2]
    return float(mid[1]), float(mid[0])
