"""Places the board has been, each with the settings that belong to it.

A board that travels (home, a lake house, a hotel) tunes different things at
each place: how far out to watch for aircraft, which Amtrak station, how far
to look for birds, which traffic feed, which runways cross the house. Those
settings (config.PLACE_KEYS), with the airports and rail lines found there,
are kept per place in a `places:` list in config.yaml, so a move away saves
them and a move back restores them. Everything else in the file (keys,
radios, the display, updates) is the board's and never moves.

Two kinds of place. A saved place has a name the owner gave it or the
geocoder's town, and is kept until forgotten. The one roaming place is
"wherever the device's location put us": a move by the location button that
lands nowhere known moves the roaming place there and keeps its settings, so
a week of tuning on the road travels along but never touches Home.

A move matches by coordinates alone, within MATCH_KM, because the same house
is reached one day by a typed address and the next by a GPS fix a hundred
metres off. A place also remembers the networks it was confirmed on (the
router's address, the Wi-Fi name: board/netid.py), learned only from a
confirmed move or an explicit "we are here", which is how the board later
recognises a place by its network (board/placewatch.py). The move flow in
locate.py calls these with the ruamel document it is about to write, so a
move is one atomic rewrite of the file; `move()` below is the whole move,
shared by the settings page, the kiosk and the watch.
"""

from __future__ import annotations

import json
import time
from typing import Any

from board.config import MOVE_RESET, PLACE_KEYS
from board.geo import haversine_nm

MATCH_KM = 1.0
ROAMING = "roaming"
SAVED = "saved"


def plain(value: Any) -> Any:
    """A ruamel node as plain Python, so an entry holds values, not comments."""
    return json.loads(json.dumps(value, default=str))


def entries(doc) -> list:
    """The usable entries of the document's `places` list: dicts with a name
    and numeric coordinates. Anything else is skipped, so a hand edit cannot
    break a page or a move."""
    out = []
    for p in (doc.get("places") or []):
        try:
            if isinstance(p, dict) and str(p.get("name") or "").strip():
                float(p["lat"]); float(p["lon"])
                out.append(p)
        except (KeyError, TypeError, ValueError):
            continue
    return out


def distance_km(p: dict, lat: float, lon: float) -> float:
    return haversine_nm(float(p["lat"]), float(p["lon"]), lat, lon) * 1.852


def find(places: list, lat: float, lon: float, within_km: float = MATCH_KM):
    """The place at these coordinates: the nearest within the radius, a saved
    place before the roaming one when both are there."""
    near = [p for p in places if distance_km(p, lat, lon) <= within_km]
    if not near:
        return None
    return min(near, key=lambda p: (p.get("kind") == ROAMING, distance_km(p, lat, lon)))


def by_name(places: list, name: str):
    name = (name or "").strip().lower()
    return next((p for p in places if str(p.get("name", "")).strip().lower() == name), None) if name else None


def roaming(places: list):
    return next((p for p in places if p.get("kind") == ROAMING), None)


def match(places: list, ids: list[str]):
    """The place that knows one of these network identifiers: a saved place
    before the roaming one; None when nobody does."""
    wanted = set(ids or [])
    if not wanted:
        return None
    hits = [p for p in places if wanted & set(p.get("networks") or [])]
    return min(hits, key=lambda p: p.get("kind") == ROAMING) if hits else None


def learn(entry: dict, ids: list[str]) -> bool:
    """Remember these identifiers as this place's; True if anything was new."""
    have = list(entry.get("networks") or [])
    new = [x for x in (ids or []) if x not in have]
    if new:
        entry["networks"] = have + new
    return bool(new)


# ---------------------------------------------------------------- the live sections

def _section(doc, section: str, create: bool = False):
    if section.startswith("sources."):
        src = doc.setdefault("sources", {}) if create else (doc.get("sources") or {})
        return src.setdefault(section[8:], {}) if create else src.get(section[8:])
    return doc.setdefault(section, {}) if create else doc.get(section)


def snapshot_settings(doc) -> dict:
    """The PLACE_KEYS present in the live sections, nested by section name as
    written in the file. A key the file lacks is left out, so a default stays
    a default at every place."""
    out: dict = {}
    for section, key in PLACE_KEYS:
        sec = _section(doc, section)
        if isinstance(sec, dict) and key in sec:
            out.setdefault(section, {})[key] = plain(sec[key])
    return out


def restore_settings(doc, settings: dict) -> int:
    """Write a place's settings into the live sections; the count of keys
    whose value changed."""
    changed = 0
    for section, keys in (settings or {}).items():
        if not isinstance(keys, dict):
            continue
        sec = _section(doc, section, create=True)
        for key, value in keys.items():
            if (section, key) not in PLACE_KEYS:
                continue                        # a stray key in a hand-edited entry
            if plain(sec.get(key)) != value:
                sec[key] = value
                changed += 1
    return changed


def reset_for_new_place(doc) -> list[str]:
    """Blank the values that are wrong anywhere but where they were set; the
    keys that changed, for the banner."""
    done = []
    for section, key, value in MOVE_RESET:
        sec = _section(doc, section)
        if isinstance(sec, dict) and plain(sec.get(key)) not in (value, None):
            sec[key] = value
            done.append(key)
    return done


# ---------------------------------------------------------------- the entries

def new_entry(doc, name: str, kind: str, lat: float, lon: float) -> dict:
    loc = doc.get("location") or {}
    return {"name": name, "kind": kind, "lat": float(lat), "lon": float(lon),
            "place": plain(loc.get("place") or ""), "timezone": plain(loc.get("timezone") or ""),
            "saved": time.strftime("%Y-%m-%d"), "settings": snapshot_settings(doc),
            "airports": plain(doc.get("airports") or []), "rail_lines": plain((doc.get("rail") or {}).get("lines") or [])}


def remember(doc) -> dict:
    """Save the live settings into the entry for the current location, or make
    one. The first move from a file with no places turns the place it leaves
    into a saved place named after location.label, which is how Home is
    born."""
    loc = doc.get("location") or {}
    lat, lon = float(loc.get("lat", 0)), float(loc.get("lon", 0))
    places = entries(doc)
    here = find(places, lat, lon)
    if here is None:
        here = new_entry(doc, str(loc.get("label") or "").strip() or "Home", SAVED, lat, lon)
        doc.setdefault("places", []).append(here)
        return here
    here["settings"] = snapshot_settings(doc)
    here["airports"] = plain(doc.get("airports") or [])
    here["rail_lines"] = plain((doc.get("rail") or {}).get("lines") or [])
    here["place"] = plain(loc.get("place") or here.get("place") or "")
    here["timezone"] = plain(loc.get("timezone") or here.get("timezone") or "")
    here["saved"] = time.strftime("%Y-%m-%d")
    return here


def arrive(doc, found: dict, source: str = "typed", name: str = "", ids: list[str] | None = None) -> dict:
    """Decide which entry the destination of a move is, creating or moving one
    as needed, and bring its settings into the live sections. Returns
    {"entry", "known", "restored", "reset"} for apply() and the banner.

    `found` is the discovery result (lat, lon, label). `source` is "device"
    for the location button, else typed. `name` is a name the owner typed to
    save the destination under."""
    places = entries(doc)
    lat, lon = float(found["lat"]), float(found["lon"])
    entry, known = None, False
    if name.strip():
        entry = by_name(places, name)
        if entry is not None:
            known = True
            if distance_km(entry, lat, lon) > MATCH_KM:   # the owner re-pointed a saved place
                entry["lat"], entry["lon"] = lat, lon
            if entry.get("kind") == ROAMING:               # naming the roaming place saves it
                entry["kind"], entry["name"] = SAVED, name.strip()
    if entry is None:
        entry = find(places, lat, lon)
        known = entry is not None
    if entry is None and source == "device" and not name.strip():
        entry = roaming(places)                             # the roaming place moves here, settings and all
        if entry is not None:
            known = True
            entry["lat"], entry["lon"] = lat, lon
    restored, reset = 0, []
    if known:
        restored = restore_settings(doc, entry.get("settings") or {})
        if name.strip():                                    # a name given for a place we know saves it under that name
            entry["name"], entry["kind"] = name.strip(), SAVED
    else:
        reset = reset_for_new_place(doc)
        kind = ROAMING if source == "device" and not name.strip() else SAVED
        label = name.strip() or (str(found.get("label") or "").strip() if kind == SAVED else "Roaming")
        entry = new_entry(doc, label, kind, lat, lon)
        doc.setdefault("places", []).append(entry)
    entry["place"] = plain(found.get("place") or entry.get("place") or "")
    if found.get("timezone"):
        entry["timezone"] = found["timezone"]
    learn(entry, ids or [])                                  # a move is a confirmation of where we are
    return {"entry": entry, "known": known, "restored": restored, "reset": reset}


def rename(doc, old: str, new: str) -> bool:
    p = by_name(entries(doc), old)
    if p is None or not new.strip() or by_name(entries(doc), new) not in (None, p):
        return False
    p["name"] = new.strip()
    if p.get("kind") == ROAMING:
        p["kind"] = SAVED
    return True


def forget(doc, name: str) -> bool:
    p = by_name(entries(doc), name)
    if p is None:
        return False
    doc["places"] = [q for q in doc.get("places") or [] if q is not p]
    return True


# ---------------------------------------------------------------- the move itself, and edits to the file

def _edit(cfg, fn) -> bool:
    """Load config.yaml with comments kept, apply fn(doc) -> bool, write if it said so."""
    from ruamel.yaml import YAML
    yaml_rt = YAML(); yaml_rt.preserve_quotes = True; yaml_rt.indent(mapping=2, sequence=4, offset=2); yaml_rt.width = 200
    doc = yaml_rt.load(cfg.path.read_text())
    if not fn(doc):
        return False
    tmp = cfg.path.with_suffix(".yaml.tmp")
    with open(tmp, "w") as fp:
        yaml_rt.dump(doc, fp)
    tmp.replace(cfg.path)
    return True


def learn_place(cfg, name: str, ids: list[str]) -> bool:
    """"We are at <name>": remember the current network as that place's."""
    def fn(doc):
        p = by_name(entries(doc), name)
        return p is not None and learn(p, ids)
    return _edit(cfg, fn)


def forget_network(cfg, name: str, nid: str) -> bool:
    def fn(doc):
        p = by_name(entries(doc), name)
        if p is None or nid not in (p.get("networks") or []):
            return False
        p["networks"] = [x for x in p["networks"] if x != nid]
        return True
    return _edit(cfg, fn)


def move(cfg, address: str, source: str = "typed", name: str = "", ids: list[str] | None = None) -> str:
    """Move the board to an address (or "lat, lon") and say what happened, as
    the banner on the Location page and the kiosk. The place being left is
    saved and the destination's settings come back; the destination learns
    the current network."""
    import logging
    from board import config as cfgmod
    from board import locate
    from board.i18n import t
    log = logging.getLogger("board")
    try:
        found = locate.discover(address)
        done = locate.apply(cfg.path, found, source=source, name=name, ids=ids)
        cfgmod.reload_if_changed(cfg)
        log.info("board moved to %s (%s, %s): %d airports, %s rail lines %s; place %s %s, %d settings restored",
                 found["display_name"], found["lat"], found["lon"], len(found["airports"]), len(found["rail_lines"] or []),
                 found["notes"], done["name"], "known" if done["known"] else "new", done["restored"])
        place, airports = found["display_name"], len(found["airports"])
        if found["rail_lines"] is not None:
            note = t("Moved to {place}. Found {airports} airports and {lines} rail lines.",
                     place=place, airports=airports, lines=len(found["rail_lines"]))
        else:
            note = t("Moved to {place}. Found {airports} airports; rail lookup failed, kept the old lines.",
                     place=place, airports=airports)
        if found["notes"]:
            note += " " + " ".join(found["notes"])
        if done["kind"] == "roaming":
            note += " " + t("Roaming: settings tuned here stay with the roaming place, never with {left}.", left=done["left"] or t("the saved places"))
        elif done["known"]:
            note += " " + t("Back at {name}: its settings and runway choices are restored.", name=done["name"])
        else:
            note += " " + t("Saved as {name}; what you tune here is kept with it.", name=done["name"])
        if done["reset"]:
            note += " " + t("The Amtrak station and known trains were cleared for the new place.")
    except Exception as e:
        note = t("Move failed: {error}", error=e)
        log.warning("move failed: %s", e)
    return note
