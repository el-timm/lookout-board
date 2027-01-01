"""Notice where the board is from the network it is on, and act.

Once a minute: read the network's identifiers (board/netid.py) and compare
them with the saved places. The network of the place the board is set to:
nothing to do. The network of another saved place: move there by itself when
location.auto_switch allows it for that place (the home place by default),
else offer the switch on the kiosk. A network nobody knows: offer the
device's location, or "we are at <the current place>" to teach it. The offer
is a notice in env.notice that the kiosk draws as a bar with buttons; "Not
now" dismisses it until the network changes.
"""

from __future__ import annotations

import time

from board import config as cfgmod
from board import netid, places
from board.i18n import t

CHECK_S = 60
MOVED_SHOW_S = 90


class PlaceWatch:
    def __init__(self, cfg, state, log):
        self.cfg, self.state, self.log = cfg, state, log
        self.next = 0.0

    def tick(self, now: float | None = None) -> None:
        now = time.time() if now is None else now
        if now < self.next:
            return
        self.next = now + CHECK_S
        try:
            self._check(now)
        except Exception as e:                  # never let this take the loop down
            self.log.warning("place watch: %s", e)

    def verdict(self, ids: list[str] | None = None) -> dict:
        """What the network says, for the settings page and the home page:
        {"ids", "here", "match", "kind": "here"|"switch"|"new"|"none"}."""
        cfg = self.cfg
        ids = netid.fingerprint() if ids is None else ids
        entries = cfgmod.places(cfg)
        here = places.find(entries, cfg.location.lat, cfg.location.lon)
        if not ids:
            return {"ids": [], "here": here, "match": None, "kind": "none"}
        if here is not None and set(ids) & set(here.get("networks") or []):
            return {"ids": ids, "here": here, "match": here, "kind": "here"}
        m = places.match(entries, ids)
        if m is not None and m is not here:
            return {"ids": ids, "here": here, "match": m, "kind": "switch"}
        return {"ids": ids, "here": here, "match": None, "kind": "new"}

    def _auto(self, name: str) -> bool:
        mode = (self.cfg.location.auto_switch or "home").lower()
        home = (self.cfg.location.home_place or "Home").strip().lower()
        return mode == "all" or (mode == "home" and name.strip().lower() == home)

    def _check(self, now: float) -> None:
        cfg, state = self.cfg, self.state
        v = self.verdict()
        ids = v["ids"]
        if v["kind"] in ("none", "here"):
            n = state.notice_now(now)
            if n and n.get("kind") != "moved":
                state.set_notice(None)
            return
        if (cfg.location.auto_switch or "home").lower() == "off":
            return
        k = netid.key(ids)
        if state.notice_dismissed(k):
            return
        current = state.notice_now(now)
        if current and current.get("id") == k:
            return                              # already asked, still waiting
        if v["kind"] == "switch":
            m = v["match"]
            if self._auto(m["name"]):
                note = places.move(cfg, f"{m['lat']}, {m['lon']}", name=m["name"], ids=ids)
                self.log.info("place watch: network of %s recognised; %s", m["name"], note)
                state.set_notice({"id": k, "kind": "moved", "place": m["name"], "actions": [], "until": now + MOVED_SHOW_S,
                                  "text": t("Recognised the network: moved the board to {name}.", name=m["name"])})
            else:
                state.set_notice({"id": k, "kind": "switch", "place": m["name"],
                                  "text": t("This looks like {name}'s network. Switch the board to {name}?", name=m["name"]),
                                  "actions": [{"label": t("Switch to {name}", name=m["name"]), "post": "/admin/places/switch", "fields": {"name": m["name"]}},
                                              {"label": t("Not now"), "post": "/admin/notice/dismiss", "fields": {"id": k}, "quiet": True}]})
            return
        actions = [{"label": t("Use this device's location"), "act": "locate"}]
        if v["here"] is not None:
            actions.append({"label": t("We are at {name}", name=v["here"]["name"]), "post": "/admin/places/here",
                            "fields": {"name": v["here"]["name"]}, "quiet": True})
        actions.append({"label": t("Not now"), "post": "/admin/notice/dismiss", "fields": {"id": k}, "quiet": True})
        state.set_notice({"id": k, "kind": "new", "place": None, "actions": actions,
                          "text": t("New network ({net}). Where is the board?", net=netid.describe(ids))})
