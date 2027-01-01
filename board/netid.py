"""Which network the board is on, as identifiers a place can remember.

A place is recognised by the router it sits behind: the default gateway's
hardware address, which the Pi and the Mac both read, and on the Pi the Wi-Fi
name as well. The board's own hotspot has no default route, so it gives no
identifiers and matches nothing. `LOOKOUT_NETID` in the environment (comma
separated) overrides the answer, for tests and a scratch board.
"""

from __future__ import annotations

import os
import platform
import re
import subprocess
import time

CACHE_S = 30
_cache: tuple[float, list[str]] = (0.0, [])
_MAC = re.compile(r"\b([0-9a-f]{1,2}(?::[0-9a-f]{1,2}){5})\b", re.I)


def _run(args: list[str], timeout: float = 3) -> str:
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=timeout).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def _mac(text: str) -> str | None:
    m = _MAC.search(text)
    return ":".join(p.zfill(2) for p in m.group(1).lower().split(":")) if m else None


def _linux() -> list[str]:
    route = _run(["ip", "-4", "route", "show", "default"]).split()
    if "via" not in route:
        return []
    gw = route[route.index("via") + 1]
    dev = route[route.index("dev") + 1] if "dev" in route else ""
    ids = []
    mac = _mac(_run(["ip", "neigh", "show", gw]))
    if mac:
        ids.append("gw:" + mac)
    if dev.startswith("wl"):
        for line in _run(["nmcli", "-t", "-f", "ACTIVE,SSID", "dev", "wifi"]).splitlines():
            if line.startswith("yes:") and line[4:].strip():
                ids.append("ssid:" + line[4:].strip())
                break
    return ids


def _darwin() -> list[str]:
    gw = _run(["ipconfig", "getoption", "en0", "router"]).strip()
    if not gw:
        return []
    mac = _mac(_run(["arp", "-n", gw]))
    return ["gw:" + mac] if mac else []


def fingerprint(now: float | None = None) -> list[str]:
    """The identifiers of the network the board is on now; empty with no network."""
    global _cache
    env = os.environ.get("LOOKOUT_NETID")
    if env is not None:
        return [x.strip() for x in env.split(",") if x.strip()]
    now = time.time() if now is None else now
    if now - _cache[0] < CACHE_S:
        return list(_cache[1])
    ids = _darwin() if platform.system() == "Darwin" else _linux()
    _cache = (now, ids)
    return list(ids)


def key(ids: list[str]) -> str:
    """One string for a fingerprint, for dismissals."""
    return "|".join(sorted(ids))


def describe(ids: list[str]) -> str:
    """The network in words: the Wi-Fi name if known, else the router's address tail."""
    for x in ids:
        if x.startswith("ssid:"):
            return x[5:]
    for x in ids:
        if x.startswith("gw:"):
            return "router " + x[-8:]
    return ", ".join(ids)
