"""Wikipedia lookups shared by the sources: a lead image for an article, and a
title search for when the exact article name is not known (aircraft types).

The lead image is the original when it is a sane size (the board downscales
it), else the small thumbnail. Asking the thumbnail server for other widths
fails for many files, so do not.
"""

from __future__ import annotations

import logging

import requests

log = logging.getLogger(__name__)

SUMMARY = "https://en.wikipedia.org/api/rest_v1/page/summary/"
SEARCH = "https://en.wikipedia.org/w/api.php"


def search_title(session: requests.Session, query: str) -> str | None:
    """The best-matching article title for a free-text query, or None."""
    try:
        r = session.get(SEARCH, params={"action": "query", "list": "search", "format": "json", "srlimit": 1, "srsearch": query}, timeout=15)
        r.raise_for_status()
        hits = r.json().get("query", {}).get("search") or []
        return hits[0]["title"] if hits else None
    except (requests.RequestException, ValueError, KeyError) as e:
        log.warning("wikipedia search failed for %r: %s", query, e)
        return None


def search_type_by_code(session: requests.Session, code: str) -> str | None:
    """The article for an ICAO aircraft type designator (E55P, GLF5) when the
    board has no type name to search with. Wikipedia's search puts the article
    first for most codes; the designator list, the code's own disambiguation
    page and operators' pages are skipped rather than pictured."""
    try:
        r = session.get(SEARCH, params={"action": "query", "list": "search", "format": "json", "srlimit": 5,
                                        "srsearch": f"{code} aircraft"}, timeout=15)
        r.raise_for_status()
        hits = r.json().get("query", {}).get("search") or []
    except (requests.RequestException, ValueError, KeyError) as e:
        log.warning("wikipedia search failed for type %r: %s", code, e)
        return None
    skip = ("list of", "air force", "airport", "airpark", "airlines", "airways", "aviation", "squadron", "navy")
    for h in hits:
        title = h.get("title") or ""
        low = title.lower()
        if low == code.lower() or any(w in low for w in skip):
            continue
        return title
    return None


def lead_image(session: requests.Session, title: str) -> dict | None:
    """{"photo", "photo_fallback", "credit", "photo_link"} for an article, or None when it has no image."""
    try:
        r = session.get(SUMMARY + title.replace(" ", "_"), timeout=15)
        if not r.ok:
            return None
        j = r.json()
        thumb = (j.get("thumbnail") or {}).get("source", "").split("?")[0]
        orig = j.get("originalimage") or {}
        best = orig.get("source", "").split("?")[0] if 0 < (orig.get("width") or 0) <= 2500 else thumb
        if not (thumb or best):
            return None
        return {"photo": best or thumb, "photo_fallback": thumb, "credit": "Wikipedia",
                "photo_link": j.get("content_urls", {}).get("desktop", {}).get("page")}
    except (requests.RequestException, ValueError) as e:
        log.warning("wikipedia image lookup failed for %r: %s", title, e)
        return None
