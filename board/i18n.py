"""Language packs: the words the board shows, in the language chosen on the
Screen page (docs/languages.md).

Every string in the code is American English, the source language. A pack
(board/lang/<tag>.json) maps a source string to its wording in another
language; a string the pack does not list shows in the source language, so
a pack can be partial and the board never breaks. `t()` is the one call
site: `t("Favorite kind")`, or `t("within {d} of the location", d=...)`
with `{name}` placeholders the pack must keep.

The active pack is a process-wide choice: main.py activates it from
display.language at start and after every config reload; the settings
pages and the kiosk's own script read the same pack (env["lang"]).
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

log = logging.getLogger(__name__)

LANG_DIR = Path(__file__).parent / "lang"
SOURCE = "en-US"                 # the language the code is written in
_active: dict = {"tag": SOURCE, "name": "English (US)", "strings": {}}


def available() -> list[tuple[str, str]]:
    """(tag, name) for every pack on disk, the source language first, the
    rest by tag. A file that does not parse is skipped with a warning."""
    out = []
    for f in sorted(LANG_DIR.glob("*.json")):
        try:
            name = str(json.loads(f.read_text()).get("name") or f.stem)
        except (OSError, ValueError) as e:
            log.warning("language pack %s skipped: %s", f.name, e)
            continue
        out.append((f.stem, name))
    out.sort(key=lambda x: (x[0] != SOURCE, x[0]))
    return out


def load(tag: str) -> dict:
    """A pack by tag: {"tag", "name", "strings"}; an unknown or broken tag
    is the source language with no strings."""
    f = LANG_DIR / f"{tag}.json"
    if tag != SOURCE and f.is_file():
        try:
            d = json.loads(f.read_text())
            strings = {str(k): str(v) for k, v in (d.get("strings") or {}).items()}
            return {"tag": tag, "name": str(d.get("name") or tag), "strings": strings}
        except (OSError, ValueError) as e:
            log.warning("language pack %s unreadable, showing %s: %s", tag, SOURCE, e)
    name = dict(available()).get(SOURCE, "English (US)")
    return {"tag": SOURCE, "name": name, "strings": {}}


def activate(tag: str) -> str:
    """Make `tag` the language every t() call answers in; returns the tag in
    force (the source language when the pack is missing)."""
    global _active
    if tag != _active["tag"] or not _active.get("_loaded"):
        _active = dict(load(tag or SOURCE), _loaded=True)
        log.info("language: %s (%s)", _active["tag"], _active["name"])
    return _active["tag"]


def active() -> dict:
    """The pack in force, for the kiosk (env["lang"]) and the settings shell."""
    return {"tag": _active["tag"], "name": _active["name"], "strings": _active["strings"]}


def t(text: str, **kw) -> str:
    """`text` in the active language, with `{name}` placeholders filled from
    `kw`. A pack string whose placeholders do not match falls back to the
    source text rather than raising on a screen."""
    s = _active["strings"].get(text, text)
    if not kw:
        return s
    try:
        return s.format(**kw)
    except (KeyError, IndexError, ValueError):
        return text.format(**kw)
