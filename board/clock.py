"""Words for when something was seen: "today 4:08pm", "yesterday 7:30am",
"Sunday 9:15am", "Dec 12 2:00pm".

Computed from the moment itself every time a card is drawn, never stored
with the card: a bird report first shown as "today 4:08pm" must read
"yesterday 4:08pm" once midnight has passed, and reports stay on the board
for a day or more.
"""

from __future__ import annotations

import time
from datetime import datetime

from board.config import Config
from board.i18n import t
from board.sun import local_tz


def when_label(ts: float | None, cfg: Config, with_clock: bool = True, now: float | None = None) -> str | None:
    """The caption for a moment `ts` (unix time) as of `now`, in the board's
    time zone. `with_clock` false for a report that carries only a date."""
    if ts is None:
        return None
    tz = local_tz(cfg)
    dt = datetime.fromtimestamp(ts, tz)
    today = datetime.fromtimestamp(time.time() if now is None else now, tz).date()
    days = (today - dt.date()).days
    clock = dt.strftime("%-I:%M%p").lower() if with_clock else ""
    if days <= 0:                               # a report stamped later today still reads "today"
        return t("today {time}", time=clock) if clock else t("today")
    if days == 1:
        return t("yesterday {time}", time=clock) if clock else t("yesterday")
    if days < 7:
        day = dt.strftime("%A")
        return t("{day} {time}", day=day, time=clock) if clock else day
    date_ = dt.strftime("%b %-d")
    return t("{date} {time}", date=date_, time=clock) if clock else date_
