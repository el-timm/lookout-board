"""The tar1090 aircraft database, for readsb's --db-file.

The public feeds send registration, type and the military flag (dbFlags)
with every aircraft; a local readsb only knows the 24-bit address unless it
is given this file (aircraft.csv.gz, about 9 MB, rebuilt daily on GitHub).
Without it the board could not tell a military aircraft from any other,
which is the first priority on the tiles. The file is fetched once, kept
under the cache directory and refreshed weekly; the fetch runs in a
one-shot daemon thread so the board loop never waits on it, and the write
is a temp file plus rename so readsb never reads a half file.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from pathlib import Path

log = logging.getLogger(__name__)

URL = "https://raw.githubusercontent.com/wiedehopf/tar1090-db/csv/aircraft.csv.gz"
FILENAME = "aircraft.csv.gz"
REFRESH_S = 7 * 86400
RETRY_S = 3600

_lock = threading.Lock()
_thread: threading.Thread | None = None
_next_try = 0.0


def path(cache_dir: str | Path) -> Path:
    return Path(cache_dir) / FILENAME


def ensure(cache_dir: str | Path) -> Path | None:
    """The database path when a file is present (however old), else None.
    Starts a background download when the file is missing or a week old."""
    global _thread, _next_try
    f = path(cache_dir)
    present = f.is_file() and f.stat().st_size > 0
    stale = not present or time.time() - f.stat().st_mtime > REFRESH_S
    if stale and time.time() >= _next_try:
        with _lock:
            if _thread is None or not _thread.is_alive():
                _next_try = time.time() + RETRY_S
                _thread = threading.Thread(target=_download, args=(f,), name="aircraft-db", daemon=True)
                _thread.start()
    return f if present else None


def _download(f: Path) -> None:
    import requests
    tmp = f.with_suffix(f.suffix + ".tmp")
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        with requests.get(URL, timeout=60, stream=True) as r:
            r.raise_for_status()
            with open(tmp, "wb") as fp:
                for chunk in r.iter_content(1 << 16):
                    fp.write(chunk)
        if tmp.stat().st_size < 100_000:
            raise ValueError(f"suspiciously small file ({tmp.stat().st_size} bytes)")
        os.replace(tmp, f)
        log.info("aircraft database refreshed: %s (%.1f MB)", f, f.stat().st_size / 1e6)
    except Exception as e:          # the board runs without it; the next tick after RETRY_S tries again
        log.warning("aircraft database download failed: %s", e)
        try:
            tmp.unlink()
        except OSError:
            pass
