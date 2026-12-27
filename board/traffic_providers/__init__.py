"""The traffic providers the board can ask (docs/traffic-providers.md).

Every module in this package that defines a `PROVIDER` is one: drop a file
in to add a state or national road feed. Worldwide providers are offered
everywhere; a regional one only where its `covers()` says the board is.
"""

from __future__ import annotations

import importlib
import logging
import pkgutil

from board.traffic_providers.base import Provider

log = logging.getLogger(__name__)

AUTO = "auto"               # the setting's "pick for me" value
_cache: list[Provider] | None = None


def providers() -> list[Provider]:
    """Every provider: TomTom, the other worldwide ones, then regional by name."""
    global _cache
    if _cache is None:
        found = []
        for m in pkgutil.iter_modules(__path__):
            if m.name == "base":
                continue
            try:
                mod = importlib.import_module(f"{__name__}.{m.name}")
            except Exception as e:          # one broken provider must not take the rest down
                log.warning("traffic provider %s not loaded: %s", m.name, e)
                continue
            p = getattr(mod, "PROVIDER", None)
            if isinstance(p, Provider):
                found.append(p)
        # Worldwide first with TomTom (auto's fallback) leading, then regional by name.
        _cache = sorted(found, key=lambda p: (not p.worldwide, p.id != "tomtom", p.name.lower()))
    return list(_cache)


def get(pid: str) -> Provider | None:
    return next((p for p in providers() if p.id == pid), None)


def offered(lat: float, lon: float) -> list[Provider]:
    """The providers a board at this point can use: worldwide ones and the
    regional ones that cover it."""
    return [p for p in providers() if p.worldwide or p.covers(lat, lon)]


def auto(lat: float, lon: float) -> Provider:
    """What `auto` means here: the first regional provider covering the
    point (it knows its roads best), else TomTom, else the first worldwide one."""
    regional = [p for p in providers() if not p.worldwide and p.covers(lat, lon)]
    if regional:
        return regional[0]
    return get("tomtom") or next(p for p in providers() if p.worldwide)
