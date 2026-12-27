"""Which sightings the Nature panel shows.

The panel has six cards. Birds (eBird) and everything iNaturalist reports
(plants, insects, mammals, fungi and the rest) compete for them by
observation time, so six fresh plant reports would push every bird off. The
person picks a favourite kind, which is never squeezed out, and a cap on how
many cards the other kinds may take between them. The cap is hard: with few
favourite reports the panel runs short rather than filling with kinds over
the cap, so "at most two plants" means exactly that.
"""

from __future__ import annotations

# Favourite choice -> the card kinds it covers (board/sources/inaturalist.py
# KINDS for iNaturalist; "bird" is the eBird tile model).
GROUPS = {
    "birds": {"bird"},
    "plants": {"plant"},
    "insects": {"insect", "spider"},
    "mammals": {"mammal"},
    "reptiles_amphibians": {"reptile", "amphibian"},
    "fungi": {"fungus"},
}
NONE = "none"           # no favourite: the newest reports of any kind


def pick(cards: list[dict], favourite: str, others_max: int, n: int = 6) -> list[dict]:
    """The cards for the panel, newest first: every card of the favourite
    kind, and at most `others_max` of the other kinds between them, up to `n`
    in all. With no favourite the cap does not apply."""
    ordered = sorted(cards, key=lambda c: -(c.get("obs_ts") or 0))
    kinds = GROUPS.get(favourite)
    if kinds is None:
        return ordered[:n]
    out, others = [], 0
    for c in ordered:
        if len(out) >= n:
            break
        if c.get("kind") in kinds:
            out.append(c)
        elif others < others_max:
            out.append(c)
            others += 1
    return out
