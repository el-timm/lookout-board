"""Reading files that another process appends to, a little at a time.

Decoders write as they go: traintap appends a CSV row per packet and a log
line per event, AIS-catcher prints NMEA sentences, every decoder's stdout
lands in its log file. The board reads those from the main loop, so each
read must be quick and must remember where it stopped. A file that shrinks
(traintap archives and restarts a CSV whose columns changed; the manager
truncates a log that grew too large) is read again from the top.
"""

from __future__ import annotations

import csv
import io
from pathlib import Path


class LineTail:
    """New complete lines since the last call."""

    def __init__(self, path, start_at_end: bool = False):
        self.path = Path(path)
        self.offset = 0
        self._partial = ""
        if start_at_end:
            try:
                self.offset = self.path.stat().st_size
            except OSError:
                pass

    def reset(self) -> None:
        self.offset, self._partial = 0, ""

    def lines(self, max_bytes: int = 256 * 1024) -> list[str]:
        try:
            size = self.path.stat().st_size
        except OSError:
            return []
        if size < self.offset:
            self.reset()
        if size == self.offset:
            return []
        with open(self.path, "r", newline="", errors="replace") as fp:
            fp.seek(self.offset)
            chunk = fp.read(max_bytes)
            self.offset = fp.tell()
        text = self._partial + chunk
        parts = text.split("\n")
        self._partial = parts.pop()         # the last piece may be half a line
        return [p.rstrip("\r") for p in parts if p.strip()]


class CsvTail(LineTail):
    """New rows of a CSV file as dicts, keyed by the file's header line."""

    def __init__(self, path):
        super().__init__(path)
        self.header: list[str] | None = None

    def reset(self) -> None:
        super().reset()
        self.header = None

    def rows(self) -> list[dict]:
        out = []
        for line in self.lines():
            fields = next(csv.reader(io.StringIO(line)))
            if self.header is None:
                self.header = fields
                continue
            out.append(dict(zip(self.header, fields)))
        return out
