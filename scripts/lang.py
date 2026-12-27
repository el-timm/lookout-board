#!/usr/bin/env python3
"""The language packs' tooling (docs/languages.md).

  python scripts/lang.py extract        write board/lang/en-US.json, the catalog of every source string
  python scripts/lang.py derive en-GB   write the British English pack from the catalog and SPELLINGS
  python scripts/lang.py check          the catalog is current and every pack is sound (CI runs this)

The catalog is every string the code shows: the first argument of each
t("...") call in board/**/*.py, board/render/kiosk.html and
board/static/admin.js, plus the text in the constant tables the settings
pages read (labels, help, blurbs, choice names, the receiver catalog, the
sheet notes), which reach t() at render time rather than in a literal.
"""

from __future__ import annotations

import ast
import dataclasses
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
LANG_DIR = ROOT / "board" / "lang"
SOURCE = "en-US"

# A t() call's first argument: one plain string literal (no f-string, no
# implicit concatenation, no template literal), in Python or JavaScript.
CALL = re.compile(r"""(?<![\w.])t\(\s*("(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*')""")
SCANNED = ["board/render/kiosk.html", "board/static/admin.js"]

# American -> British spellings, applied whole-word with the first letter's
# case kept. Only words the board actually uses; add one here, then
# `derive en-GB`. Words that are ambiguous in American (tire, draft,
# program, meter as a device) are left alone on purpose.
SPELLINGS = [
    ("favorite", "favourite"), ("favorites", "favourites"),
    ("color", "colour"), ("colors", "colours"), ("colored", "coloured"),
    ("gray", "grey"), ("center", "centre"), ("centers", "centres"), ("centered", "centred"),
    ("neighborhood", "neighbourhood"), ("neighborhoods", "neighbourhoods"),
    ("license", "licence"), ("licenses", "licences"),
    ("catalog", "catalogue"), ("catalogs", "catalogues"),
    ("harbor", "harbour"), ("harbors", "harbours"),
    ("kilometer", "kilometre"), ("kilometers", "kilometres"),
    ("labeled", "labelled"), ("signaled", "signalled"), ("traveled", "travelled"), ("canceled", "cancelled"),
    ("normalize", "normalise"), ("normalized", "normalised"), ("normalizes", "normalises"),
    ("recognize", "recognise"), ("recognized", "recognised"), ("realize", "realise"),
    ("organization", "organisation"), ("organizations", "organisations"),
    ("behavior", "behaviour"), ("honor", "honour"), ("aluminum", "aluminium"),
    ("analyze", "analyse"), ("analyzed", "analysed"),
]


def _table_strings() -> set[str]:
    """Text in the constant tables that reaches t() at render time."""
    from board import config as C
    from board import details as D
    from board import skyevents as E
    from board import weather as W
    from board.receivers import presets as P
    from board.render import admin as A
    found: set[str] = set()

    def walk(x) -> None:
        if isinstance(x, str):
            if (re.search(r"[A-Za-z]", x) and len(x) > 1 and (" " in x or x[0].isupper())
                    and not x.startswith(("http", "/", "scripts/", ".venv", "brew ", "sudo ")) and "{{" not in x):
                found.add(x)
        elif isinstance(x, dict):
            for v in x.values():
                walk(v)
        elif isinstance(x, (list, tuple, set)):
            for v in x:
                walk(v)
        elif dataclasses.is_dataclass(x) and not isinstance(x, type):
            walk(dataclasses.asdict(x))

    for table in (C.TUNABLES, C.SOURCE_TUNABLES, C.ADMIN_PAGES, C.SELECT_LABELS, C.IDLE_CHOICES, C.NATURE_LABELS,
                  C.FORECAST_LABELS, C.TRAFFIC_LABELS, C.UPDATE_LABELS, C.LANGUAGE_LABELS, C.SETTING_UI,
                  A.SIMULATIONS, A.SOURCE_SIMULATIONS, P.PRESETS, P.EXCLUDED_NOTE,
                  D.PLANET_NOTES, D.SATELLITE_NOTES, D.EVENT_NOTES, D.CHART_NOTE,
                  W.WMO, W.AQI_BANDS, W.MOON_PHASE_EXACT, W.MOON_PHASE_BETWEEN, E.METEOR_SHOWERS):
        walk(table)
    # Lookup tables whose values are words shown as they are (a ship type, a
    # road condition): every value counts, lower case included; keys do not.
    from board.sources import inaturalist as I
    from board.sources import ships as S
    from board.sources import traffic as T
    for words in ([w for _, w in T.CONDITIONS], S.SHIP_TYPES.values(), [w for _, _, w in S.SHIP_TYPE_RANGES],
                  S.NAV_STATUS.values(), S.CLASS_WORDS.values(), [label for _, label in I.KINDS.values()], I.GRADES.values(),
                  EXTRA_STRINGS):
        found.update(w for w in words if isinstance(w, str) and w)
    return found


# Words a lookup falls back to outside any table or t() literal.
EXTRA_STRINGS = ["Sighting", "Incident"]


def catalog() -> dict[str, str]:
    """Every source string, mapped to itself, sorted."""
    found: set[str] = set()
    files = [p for p in (ROOT / "board").rglob("*.py")] + [ROOT / f for f in SCANNED]
    for f in files:
        for m in CALL.finditer(f.read_text()):
            lit = m.group(1)
            try:
                s = ast.literal_eval(lit) if lit[0] == '"' else ast.literal_eval(lit)
            except (ValueError, SyntaxError):
                s = lit[1:-1]
            if s:
                found.add(s)
    found |= _table_strings()
    return {s: s for s in sorted(found)}


def _write(tag: str, name: str, strings: dict[str, str]) -> Path:
    LANG_DIR.mkdir(exist_ok=True)
    f = LANG_DIR / f"{tag}.json"
    f.write_text(json.dumps({"name": name, "strings": strings}, ensure_ascii=False, indent=2) + "\n")
    return f


def _name(tag: str, default: str) -> str:
    f = LANG_DIR / f"{tag}.json"
    if f.is_file():
        try:
            return str(json.loads(f.read_text()).get("name") or default)
        except (OSError, ValueError):
            pass
    return default


def extract() -> int:
    cat = catalog()
    f = _write(SOURCE, _name(SOURCE, "English (US)"), cat)
    print(f"{f.relative_to(ROOT)}: {len(cat)} strings")
    return 0


PLACEHOLDER = re.compile(r"\{(\w+)\}")


def respell(text: str) -> str:
    """The British spelling of a source string; placeholders are keys and
    keep their American names."""
    def words(part: str) -> str:
        for us, gb in SPELLINGS:
            part = re.sub(rf"\b{us}\b", lambda m: gb[0].upper() + gb[1:] if m.group(0)[0].isupper() else gb, part, flags=re.I)
        return part
    return "".join(piece if PLACEHOLDER.fullmatch(piece) else words(piece) for piece in re.split(r"(\{\w+\})", text))


def derive(tag: str) -> int:
    if tag != "en-GB":
        print(f"derive knows only en-GB (spellings); {tag} is written by hand", file=sys.stderr)
        return 2
    cat = catalog()
    strings = {s: respell(s) for s in cat}
    changed = sum(1 for s, v in strings.items() if v != s)
    f = _write(tag, _name(tag, "English (UK)"), strings)
    print(f"{f.relative_to(ROOT)}: {len(strings)} strings, {changed} respelled")
    return 0


def check() -> int:
    """Non-zero when the catalog on disk is stale, a pack maps a string the
    code no longer has, or a pack string loses or invents a placeholder.
    Untranslated strings are reported, not failed: a pack may be partial."""
    bad = 0
    cat = catalog()
    on_disk = json.loads((LANG_DIR / f"{SOURCE}.json").read_text()).get("strings") or {}
    if on_disk != cat:
        gone, new = sorted(set(on_disk) - set(cat)), sorted(set(cat) - set(on_disk))
        print(f"{SOURCE}.json is stale: {len(new)} new, {len(gone)} gone; run `python scripts/lang.py extract`")
        for s in new[:10]:
            print(f"  + {s}")
        for s in gone[:10]:
            print(f"  - {s}")
        bad += 1
    for f in sorted(LANG_DIR.glob("*.json")):
        if f.stem == SOURCE:
            continue
        try:
            d = json.loads(f.read_text())
        except ValueError as e:
            print(f"{f.name}: not valid JSON: {e}")
            bad += 1
            continue
        strings = d.get("strings") or {}
        stale = sorted(s for s in strings if s not in cat)
        holes = sorted(s for s, v in strings.items() if set(PLACEHOLDER.findall(s)) != set(PLACEHOLDER.findall(v)))
        missing = sum(1 for s in cat if s not in strings)
        if stale:
            print(f"{f.name}: {len(stale)} strings the code no longer has:")
            for s in stale[:10]:
                print(f"  - {s}")
            bad += 1
        if holes:
            print(f"{f.name}: {len(holes)} strings whose placeholders differ from the source:")
            for s in holes[:10]:
                print(f"  ! {s}")
            bad += 1
        print(f"{f.name} ({d.get('name', f.stem)}): {len(strings) - len(stale)} of {len(cat)} strings, {missing} untranslated")
    return 1 if bad else 0


def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else "check"
    if cmd == "extract":
        return extract()
    if cmd == "derive":
        return derive(argv[2] if len(argv) > 2 else "en-GB")
    if cmd == "check":
        return check()
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
