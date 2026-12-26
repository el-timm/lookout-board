"""Lightning nearby: a stub. There is no free, terms-compliant feed for a
non-participant, so `poll()` returns nothing and the source stays disabled.

What was checked (2026-12-20):

- Blitzortung.org, the community lightning network. Its terms
  (https://www.blitzortung.org/en/contact.php, "Important information for
  our visitors"): "The use of our raw lightning data is allowed only to the
  participants of the project or to those we explicitly have allowed it",
  the website data "is provided only for private and entertainment
  purposes", and it "is not allowed to use our lightning data for storm
  warning systems". The compendium adds that it "is not the intention of
  the project to publish raw data, to provide access to raw data, or to
  market raw data to others" and that "a commercial use of data from
  Blitzortung.org is prohibited". Participants (people running a station)
  get raw-data access through data.blitzortung.org/Data/Protected with
  their login, and may use it for all non-commercial purposes.
- map.blitzortung.org feeds its page over WebSockets (ws1/ws5/ws7/ws8
  .blitzortung.org) with a deliberately obfuscated, LZW-packed JSON stream
  and no documented API. Reading that stream from here would be exactly
  the raw-data access the terms reserve for participants. Not implemented.
- LightningMaps.org shows the same Blitzortung data; its about page allows
  reuse of the CC BY-SA map images only and forbids embedding "the
  real-time maps, the Google map or other raw lightning data" elsewhere.
  No API.
- The Home Assistant Blitzortung integration relays strikes over an MQTT
  broker its author runs for that integration alone (its README: the
  Blitzortung policy requires third-party apps to serve their own clients
  from their own servers, and the broker is donation-funded). It is not a
  public API and the board would be freeloading on it.
- No open, keyless lightning API with strike coordinates exists for the
  public: NOAA's GOES Geostationary Lightning Mapper is public domain, but
  it is netCDF on AWS (noaa-goes19 GLM-L2-LCFA) and would need netCDF/HDF5
  libraries the project does not carry; commercial providers (Vaisala,
  Earth Networks, Xweather) are paid.

What would make this real: a Blitzortung System Blue receiver kit (about
300 USD with antennas; ordered through the project's forum, assembled by
hand) makes the house a participant with raw-data access, and the board
could then read strikes within `radius_mi` from the participant feed. Until
then the NWS alerts the board already shows cover severe storms.

The intended tile, kept here so the stub can be finished without a design
round: kind "lightning", priority 0, hold_s 600, title "Lightning N mi
<dir>", subtitle "<count> strikes in the last 10 min, nearest <distance>",
phase "Storm approaching" / "Storm moving away" from the trend of the
nearest strike's distance, tone "warning", icon "bolt", photo
/static/sources/lightning.jpg, settings `sources.lightning`: enabled,
radius_mi (15), poll_s.
"""

from __future__ import annotations

import logging

from board.config import Config

log = logging.getLogger(__name__)


class LightningSource:
    """Disabled by design: see the module docstring. Returns nothing."""

    def __init__(self, cfg: Config):
        self.cfg = cfg
        log.warning("lightning: no terms-compliant public feed exists; this source shows nothing "
                    "(see board/sources/lightning.py and docs/BUILD-PLAN.md, Sources)")

    def poll(self) -> dict:
        return {}
