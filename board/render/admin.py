"""The settings pages: the admin form, the receivers page and a dongle's raw
view, rendered server side with no templating library. web.py keeps the
handler and the routes; everything that builds admin HTML lives here."""

from __future__ import annotations

import html
import json
import re
import time
from pathlib import Path
from urllib.parse import quote

from board import config as cfgmod
from board import i18n
from board import netid
from board import places as placesmod
from board.i18n import t
from board.config import Config

# The brand mark: the favicon on every page and the tablet's home-screen icon
# (board/static/brand). The kiosk, the debug page and the admin pages share it.
ICON_TAGS = ('<link rel="icon" href="/static/brand/mark.svg" type="image/svg+xml">\n'
             '<link rel="apple-touch-icon" href="/static/brand/icon-180.png">\n')
STATIC = Path(__file__).parent.parent / "static"
SHELL = (Path(__file__).parent / "admin.html").read_text().replace("{{ICONS}}", ICON_TAGS)
MARK = re.sub(r'<svg [^>]*>', '<svg viewBox="0 0 64 64" class="mark" aria-hidden="true">', (STATIC / "brand" / "mark.svg").read_text().strip(), count=1)

# Section icons, 24 px line drawings, by the name ADMIN_PAGES gives.
_ICON_PATHS = {
    "home": '<path d="M3 11l9-8 9 8v10a1 1 0 0 1-1 1h-5v-7h-6v7H4a1 1 0 0 1-1-1z"/>',
    "screen": '<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/>',
    "aircraft": '<path d="M12 3l2 7 7 3v2l-7-2v4l2 2v1l-4-1-4 1v-1l2-2v-4l-7 2v-2l7-3z"/>',
    "trains": '<rect x="5" y="3" width="14" height="14" rx="3"/><path d="M8 21l2-4h4l2 4M8 11h8"/><circle cx="9" cy="14" r="1"/><circle cx="15" cy="14" r="1"/>',
    "ships": '<path d="M4 17l1.5 3h13L20 17M4 17l8-3 8 3M6 14V9h12v5M12 3v6M9 6h6"/>',
    "radios": '<path d="M12 21v-9M5 7a9 9 0 0 1 14 0M8 10a5 5 0 0 1 8 0"/><circle cx="12" cy="12" r="1.5"/>',
    "weather": '<path d="M7 18a4 4 0 0 1-.5-8 5.5 5.5 0 0 1 10.6 1.2A3.5 3.5 0 0 1 17 18z"/>',
    "space": '<path d="M12 3c3 2 5 6 5 11l-2 3h-6l-2-3c0-5 2-9 5-11z"/><circle cx="12" cy="10" r="1.5"/><path d="M7 17l-2 3h3M17 17l2 3h-3M10 17l2 4 2-4"/>',
    "nature": '<path d="M20 4C10 4 4 10 4 20c10 0 16-6 16-16z"/><path d="M4 20c4-4 8-8 12-12"/>',
    "traffic": '<path d="M5 21l4-18h6l4 18M12 6v2.5M12 11v2.5M12 16v2.5"/>',
    # The views at the foot of the nav: the screen, the LED frame, the front page that previews both.
    "led": '<rect x="3" y="5" width="18" height="14" rx="2"/><circle cx="8" cy="10" r="1"/><circle cx="12" cy="10" r="1"/><circle cx="16" cy="10" r="1"/><circle cx="8" cy="14" r="1"/><circle cx="12" cy="14" r="1"/><circle cx="16" cy="14" r="1"/>',
    "front": '<rect x="3" y="5" width="8" height="14" rx="1.5"/><rect x="13" y="5" width="8" height="14" rx="1.5"/>',
    "location": '<path d="M12 21s-7-6.5-7-11.5a7 7 0 0 1 14 0C19 14.5 12 21 12 21z"/><circle cx="12" cy="9.5" r="2.5"/>',
    "lookups": '<circle cx="11" cy="11" r="6"/><path d="M20 20l-4.5-4.5"/>',
    "advanced": '<path d="M4 6h9M17 6h3M4 12h3M11 12h9M4 18h11M19 18h1"/><circle cx="15" cy="6" r="2"/><circle cx="9" cy="12" r="2"/><circle cx="17" cy="18" r="2"/>',
}


def icon(name: str) -> str:
    return (f'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" '
            f'stroke-linejoin="round" aria-hidden="true">{_ICON_PATHS.get(name, "")}</svg>')


# Settings page ---------------------------------------------------------------


ROWS = {(sec, key): (sec, key, kind, label, help_) for sec, key, kind, label, help_ in cfgmod.TUNABLES + cfgmod.SOURCE_TUNABLES}
PAGES = {pid: (pid, title, icon_, blurb, basic, advanced) for pid, title, icon_, blurb, basic, advanced in cfgmod.ADMIN_PAGES}
NAV = [("", "Home", "home")] + [(pid, title, icon_) for pid, title, icon_, *_ in cfgmod.ADMIN_PAGES]
# Every row is on exactly one page; one no page lists joins Advanced under Other.
_placed = [sk for *_, basic, advanced in cfgmod.ADMIN_PAGES for sk in basic + advanced if sk[0] != "#"]
assert len(_placed) == len(set(_placed)), f"a setting is on two pages: {[sk for sk in _placed if _placed.count(sk) > 1]}"
assert all(sk in ROWS for sk in _placed), f"ADMIN_PAGES names a row that does not exist: {[sk for sk in _placed if sk not in ROWS]}"
OTHER_ROWS = [sk for sk in ROWS if sk not in _placed]


def crumbs(links: list[tuple[str, str]], icon_name: str, title: str) -> str:
    """The title row of a page under Home: the links back, a separator between
    each step, and the page's own icon beside its title."""
    e = html.escape
    parts = [f'<a class="back" href="{e(href)}">{e(label)}</a>' for href, label in links]
    parts.append(f'<span class="title">{icon(icon_name)}{e(title)}</span>')
    return '<h1>' + '<span class="sep" aria-hidden="true">/</span>'.join(parts) + '</h1>'


def page_rows(page_id: str) -> tuple[list, list]:
    """The (basic, advanced) entries of a page, with the unplaced rows added
    to the Advanced page under Other."""
    _, _, _, _, basic, advanced = PAGES[page_id]
    basic, advanced = _headed(basic), _headed(advanced)
    if page_id == "advanced" and OTHER_ROWS:
        advanced = advanced + [("#", t("Other"))] + OTHER_ROWS
    return basic, advanced


def _headed(rows) -> list:
    """The rows with each ("#", heading) entry's heading in the active language."""
    return [("#", t(sk[1])) if sk[0] == "#" else sk for sk in rows]


def page_keys(page_id: str) -> set:
    basic, advanced = page_rows(page_id)
    return {sk for sk in basic + advanced if sk[0] != "#"}


def shell(cfg: Config, page_id: str, body: str, title: str = "", wide: bool = False, foot: str | None = None, scripts: str = "", refresh: bool = False) -> str:
    """Every admin page: the head, the header with the mark and the board's
    name, the section nav with the current page marked, the body, the footer.
    `title` arrives in the active language; `foot` None is the standard footer."""
    e = html.escape
    name = cfgmod.board_name(cfg)
    if foot is None:
        foot = t("Changes apply on the board within a few seconds. No restart.")
    current = ' aria-current="page"'               # kept outside the f-string: Python 3.11 allows no backslash in one
    nav = "\n".join(f'<a href="/admin{"/" + pid if pid else ""}"{current if pid == page_id else ""}>{icon(ic)}<span>{e(t(label))}</span></a>'
                    for pid, label, ic in NAV)
    # The ways back out of the settings: each view opens in its own tab, since
    # the screen takes the whole window and would strand these pages.
    views = "".join(f'<a href="{href}" target="_blank" rel="noopener">{icon(ic)}<span>{e(label)}</span></a>'
                    for href, label, ic in (("/kiosk", t("Screen view"), "screen"), ("/led", t("LED view"), "led"), ("/", t("Front page"), "front")))
    nav += f'\n<div class="views" aria-label="{e(t("Views"))}">{views}</div>'
    nav += '\n<div class="status" id="navstatus"></div>'
    return (SHELL.replace("{{NAME}}", e(name)).replace("{{TITLE}}", e(t("{title}: {name}", title=title, name=name) if title else name))
            .replace("{{PAGE}}", e(page_id or "home")).replace("{{MARK}}", MARK).replace("{{NAV}}", nav)
            .replace("{{WIDE}}", (" wide" if wide else "") + ('" data-refresh="15' if refresh else "")).replace("{{BODY}}", body)
            .replace("{{FOOT}}", foot).replace("{{SCRIPTS}}", f'<script>window.LANG = {_lang_json()};</script><script src="/static/admin.js" defer></script>' + scripts))


def _lang_json() -> str:
    """The active language pack for admin.js, safe inside a <script>."""
    return json.dumps(i18n.active()).replace("</", "<\\/")


def _row_html(cfg: Config, sk: tuple) -> str:
    section, key, kind, label, help_ = ROWS[sk]
    label = t(label)
    help_ = cfgmod.help_text(cfg, section, key, t(help_))   # rows that name the town or a distance are worked out live (already translated)
    name = f"{section}.{key}"
    fid = "f-" + name.replace(".", "-")
    cur = cfgmod.cfg_get(cfg, section, key)
    ui = cfgmod.SETTING_UI.get(sk, {})
    e = html.escape
    labels = cfgmod.SELECT_LABELS.get(sk)
    dynamic = cfgmod.DYNAMIC_CHOICES.get(sk)
    if dynamic:                          # choices that depend on the board, such as the traffic feeds covering its location
        kind, labels = dynamic(cfg)
    shape = _shape(kind, ui)
    attrs = f' id="{fid}" aria-describedby="{fid}-help"'
    if ui.get("placeholder_from"):      # what a blank value means, read live: the board name shows the location's label
        attrs += f' placeholder="{e(str(cfgmod.cfg_get(cfg, *ui["placeholder_from"]) or ""))}"'
    field = _field(name, kind, cur, labels=labels, multi_choices=cfgmod.MULTI_CHOICES.get(sk), attrs=attrs, ui=ui)
    mark = f'<span class="savedmark" aria-hidden="true">{e(t("saved"))}</span>'
    if shape in ("segmented", "multi"):
        # A group of radios or switches: the row's label names the group.
        head = f'<div class="head"><span class="label" id="{fid}-label">{e(label)}</span>{mark}</div>'
        field = field.replace(">", f' aria-labelledby="{fid}-label" aria-describedby="{fid}-help">', 1)
        control = f'<div class="control">{field}</div>'
    elif shape == "switch":
        head = f'<div class="head"><label for="{fid}">{e(label)}</label>{mark}{field}</div>'
        control = ""
    else:
        head = f'<div class="head"><label for="{fid}">{e(label)}</label>{mark}</div>'
        control = f'<div class="control">{field}</div>'
    preview = ""
    zero_off = ' data-zero="off"'
    if ui.get("preview") or ui.get("zero"):
        preview = (f'<p class="preview" data-preview="{e(ui.get("preview", ""))}" data-for="{fid}"'
                   f'{zero_off if ui.get("zero") == "off" else ""}></p>')
    return (f'<div class="row kind-{shape}" data-name="{name}">{head}{control}{preview}'
            f'<p class="help" id="{fid}-help">{_help_html(help_)}</p><p class="msg" id="{fid}-msg"></p></div>')


# A web address in help text, with or without a scheme ("ebird.org/api/keygen",
# "developer.tomtom.com", "https://..."); trailing punctuation stays outside.
_LINK = re.compile(r"(?<![\w/@.])(https?://[^\s<>\"']+|(?:[a-z0-9-]+\.)+(?:org|com|gov|net|io|dev)\b(?:/[^\s<>\"']*)?)", re.I)


def _help_html(text: str) -> str:
    """Help text as HTML: escaped, with each web address a link that opens in
    a new tab, so a key's sign-up page is one tap away."""
    def link(m: re.Match) -> str:
        raw = m.group(1)
        tail = ""
        while raw and raw[-1] in ".,;:)":
            tail, raw = raw[-1] + tail, raw[:-1]
        href = raw if raw.lower().startswith("http") else "https://" + raw
        return f'<a href="{href}" target="_blank" rel="noopener">{raw}</a>{tail}'
    return _LINK.sub(link, html.escape(text))


def _shape(kind, ui: dict | None) -> str:
    """Which control a row gets, from its kind and SETTING_UI entry."""
    if kind is bool:
        return "switch"
    if isinstance(kind, str) and kind.startswith("multi:"):
        return "multi"
    if isinstance(kind, tuple):
        return "segmented" if 2 <= len(kind) <= 4 else "select"
    if kind in ("timezone", "secret", "text"):
        return kind
    ui = ui or {}
    if ui.get("control") == "stepper":
        return "stepper"
    if "min" in ui and "max" in ui:
        return "slider"
    return "number"


def _rows_html(cfg: Config, rows: list) -> str:
    """Rows into cards; a ("#", heading) entry starts a new card with a heading."""
    out, card = [], []
    def flush():
        if card:
            out.append('<section class="card">' + "".join(card) + "</section>"); card.clear()
    for sk in rows:
        if sk[0] == "#":
            flush(); card.append(f"<h2>{html.escape(sk[1])}</h2>")      # the heading is already in the active language (page_rows)
        else:
            card.append(_row_html(cfg, sk))
    flush()
    return "".join(out)


def settings_page(cfg: Config, page_id: str, saved: bool = False, error: str = "", extra: dict | None = None) -> str:
    """One section's page: the title, the intro in current values, the basic
    rows, the advanced rows in a closed group, and the Save button that only
    a browser without JavaScript needs. `extra` carries page-specific HTML:
    "before" (above the rows), "after" (below the form)."""
    e = html.escape
    pid, title, icon_, blurb, _, _ = PAGES[page_id]
    title = t(title)
    basic, advanced = page_rows(page_id)
    extra = extra or {}
    n_adv = sum(1 for sk in advanced if sk[0] != "#")
    out = [crumbs([("/admin", t("Home"))], icon_, title),
           f'<p class="intro" id="intro">{page_intro(page_id, cfg)}</p>']
    if error:
        out.append(f'<div class="banner error"><b>{e(t("Not saved"))}</b>{e(error)}</div>')
    elif saved:
        out.append(f'<div class="banner ok"><b>{e(t("Saved"))}</b>{e(t("The board applies it within a few seconds."))}</div>')
    out.append(extra.get("before", ""))
    out.append(f'<form method="post" action="/admin/{pid}" class="settings" data-autosave>')
    out.append(_rows_html(cfg, basic))
    if n_adv:
        more = t("Advanced, {n} more setting", n=n_adv) if n_adv == 1 else t("Advanced, {n} more settings", n=n_adv)
        out.append(f'<details class="advanced"><summary>{e(more)}</summary>' + _rows_html(cfg, advanced) + '</details>')
    out.append(f'<div class="actions"><button type="submit" class="save">{e(t("Save"))}</button></div></form>')
    out.append(extra.get("after", ""))
    return shell(cfg, pid, "\n".join(out), title=title, wide=pid == "radios", refresh=extra.get("refresh", False))


def _uptime(seconds: float) -> str:
    s = int(seconds)
    d, h, m = s // 86400, s % 86400 // 3600, s % 3600 // 60
    if d:
        return t("{d} day {h} h", d=d, h=h) if d == 1 else t("{d} days {h} h", d=d, h=h)
    if h:
        return t("{h} h {m} min", h=h, m=m)
    return t("{m} min", m=m) if m else t("{s} s", s=s)


def _network_sentence(cfg: Config) -> str:
    ids = netid.fingerprint()
    if not ids:
        return ""
    entries = cfgmod.places(cfg)
    here = placesmod.find(entries, cfg.location.lat, cfg.location.lon)
    net = netid.describe(ids)
    if here is not None and set(ids) & set(here.get("networks") or []):
        return t("On {name}'s network ({net}).", name=here["name"], net=net)
    m = placesmod.match(entries, ids)
    if m is not None:
        return t("On {name}'s network ({net}), but set to {here}.", name=m["name"], net=net, here=cfg.location.label)
    return t("On a network the board does not know ({net}).", net=net)


def board_status(cfg: Config, state, host: str) -> dict:
    """What the board is doing now, for the home page's cards and the
    5-second poll behind them (/admin/status.json). `host` is the request's
    Host header, so the screen's URL is the name this browser reached the
    board by."""
    now = time.time()
    snap = state.snapshot()
    env = snap.get("env") or {}
    rx = env.get("receivers") or {}
    loc = cfg.location
    last = env.get("last") or None
    hostname = host.split(":")[0] if host else "localhost"
    rows = []
    for r in rx.get("receivers") or []:
        st = r.get("state") or ""
        rows.append({"device": r["device"], "label": (r.get("label") or r.get("listen") or "").split(":")[0],
                     "state": st, "word": _state_word(st), "dot": STATE_DOTS.get(st, "")})
    tiles = snap.get("tiles") or []
    return {
        "online": bool(state.published) and now - state.published < 15,
        "uptime": _uptime(now - state.started),
        "name": cfgmod.board_name(cfg),
        "where": {"label": loc.label, "place": _place(cfg), "timezone": loc.timezone or t("device time zone"), "lat": round(loc.lat, 4), "lon": round(loc.lon, 4),
                  "network": _network_sentence(cfg),
                  "airports": len(cfg.airports), "rail_lines": len(cfg.rail.lines)},
        "receivers": rows,
        "library": bool((rx.get("library") or {}).get("found", True)),
        "last": {"title": last.get("title") or "", "subtitle": last.get("subtitle") or "", "kind": last.get("kind") or "",
                 "ago": _ago(last.get("ended_epoch"), now) if last.get("ended_epoch") else (last.get("ago") or "")} if last else None,
        "tiles": len(tiles),
        "update": state.updater.status() if getattr(state, "updater", None) else None,
        "viewers": state.viewer_count() if hasattr(state, "viewer_count") else 0,
        "quiet": (env.get("quiet") or {}).get("since") if isinstance(env.get("quiet"), dict) else None,
        "quiet_after_min": cfg.display.quiet_after_min,
        "kiosk_url": f"http://{host or 'localhost'}/kiosk",
        "kiosk_https": f"https://{hostname}:{cfg.display.web_tls_port}/kiosk" if cfg.display.web_tls_port else "",
    }


def _qr_svg(url: str) -> str:
    """The screen's address as a QR code, inlined (segno, pure Python). With
    segno missing the URL stands alone as a link."""
    try:
        import segno
    except ImportError:
        return ""
    # omitsize: a viewBox instead of a fixed width and height, so the code
    # scales to its cell whatever the host name's length makes of it (a long
    # name means more modules). The 4-module quiet zone is inside the viewBox.
    svg = segno.make(url, error="m").svg_inline(scale=4, dark="#ddd", light=None, svgclass="qr", lineclass=None, omitsize=True)
    return re.sub(r'<svg ', '<svg role="img" aria-label="' + html.escape(t("QR code of the screen address")) + '" ', svg, count=1)


def page_summary(page_id: str, cfg: Config) -> str:
    """One line of current values for a section card on the home page (HTML, values in <b>)."""
    e = html.escape
    v = lambda x: f"<b>{e(str(x))}</b>"
    a, ev, b, r, w, d, src = cfg.aircraft, cfg.events, cfg.birds, cfg.rail, cfg.weather, cfg.display, cfg.sources
    on = lambda name: bool((src.get(name) or {}).get("enabled"))
    sget = lambda name, key: cfgmod.cfg_get(cfg, "sources." + name, key)
    # Each clause is a whole phrase; the clauses are joined as a list.
    if page_id == "screen":
        panel = {"birds_day_sky_night": t("birds by day, sky by night"), "sky": t("sky all day"), "birds": t("birds all day")}[d.panel3]
        tiles = t("{n} tile at once", n=v(ev.max_tiles)) if ev.max_tiles == 1 else t("{n} tiles at once", n=v(ev.max_tiles))
        timer = t("timer {state}", state=v(t("on") if d.live_timer else t("off")))
        quiet = t("quiet after {n}", n=v(_fmt(d.quiet_after_min, "min"))) if d.quiet_after_min else t("never quiet")
        return "; ".join([v(panel), tiles, timer, quiet])
    if page_id == "aircraft":
        parts = [t("within {d}", d=v(_fmt(a.radius_nm, "nm"))),
                 t("below {alt}", alt=v(_fmt(a.max_alt_ft, "ft"))) if a.max_alt_ft else t("any altitude")]
        if a.heads_up_min:
            parts.append(t("heads-up {m}", m=v(_fmt(a.heads_up_min, "min"))))
        return ", ".join(parts)
    if page_id == "trains":
        d = v(_fmt(r.amtrak_radius_nm, "nm"))
        parts = [t("Amtrak at {station}, within {d}", station=v(r.amtrak_station), d=d) if r.amtrak_station else t("Amtrak within {d}", d=d)]
        if r.amtrak_heads_up_nm:
            parts.append(t("heads-up {d}", d=v(_fmt(r.amtrak_heads_up_nm, "nm"))))
        return ", ".join(parts)
    if page_id == "ships":
        listening = {x["listen"] for x in cfg.receivers}
        if "ais" in listening or on("ships"):
            return t("within {d}, kept {held}", d=v(_fmt(sget("ships", "radius_nm"), "nm")), held=v(_mins(sget("ships", "hold_s"))))
        return t("no AIS receiver")
    if page_id == "radios":
        listening = sorted({x["listen"] for x in cfg.receivers})
        n = len(cfg.receivers)
        if not cfg.receivers:
            return t("no receivers")
        kinds = v(", ".join(listening))
        return t("{n} receiver: {kinds}", n=v(n), kinds=kinds) if n == 1 else t("{n} receivers: {kinds}", n=v(n), kinds=kinds)
    if page_id == "weather":
        units = t("Fahrenheit and mph") if w.units == "imperial" else t("Celsius and km/h")
        model = t(cfgmod.FORECAST_LABELS.get(w.forecast, w.forecast)).split(":")[0]
        parts = [v(units), t("week ahead: {model}", model=v(model))]
        if on("sondes"):
            parts.append(t("balloons within {d}", d=v(_fmt(sget("sondes", "radius_km"), "km"))))
        return "; ".join(parts)
    if page_id == "space":
        parts = [t("satellite passes")]
        if on("starlink"):
            parts.append(t("Starlink trains"))
        if on("launches"):
            parts.append(t("launches within {d}", d=v(_fmt(sget("launches", "max_km"), "km"))))
        return ", ".join(parts)
    if page_id == "nature":
        feeds = [n for n in ("inaturalist", "quakes") if on(n)]
        d = v(_fmt(b.radius_km, "km"))
        birds = t("birds within {d}", d=d) if b.api_key else t("birds within {d} (no key)", d=d)
        n_feeds = t("{n} feed on", n=v(len(feeds))) if len(feeds) == 1 else t("{n} feeds on", n=v(len(feeds)))
        return "; ".join([birds, n_feeds])
    if page_id == "traffic":
        if not on("traffic"):
            return t("feed off (switch it on under Advanced)")
        p = _traffic_provider(cfg)
        d = v(_fmt(sget("traffic", "radius_mi"), "mi"))
        return (t("{provider} within {d}", provider=v(p.name), d=d) if sget("traffic", "api_key")
                else t("{provider} within {d} (no key)", provider=v(p.name), d=d))
    if page_id == "location":
        loc = cfg.location
        where = t("{label} ({place})", label=v(loc.label), place=v(loc.place)) if getattr(loc, "place", "") else v(loc.label)
        return t("{where}, {tz}; {airports} airports, {lines} rail lines", where=where, tz=v(loc.timezone or t("device time zone")),
                 airports=v(len(cfg.airports)), lines=v(len(cfg.rail.lines)))
    if page_id == "lookups":
        en = cfg.enrich
        return t("FlightAware key {state}; photos kept {days}", state=v(t("set") if en.aeroapi_key else t("not set")),
                 days=v(_fmt(en.photo_cache_days, t("days"))))
    if page_id == "advanced":
        names = [sec[8:] for sec, key, *_ in cfgmod.SOURCE_TUNABLES if key == "enabled"]
        n_on = sum(1 for n in names if on(n))
        u = cfg.updates
        mode = v(t(cfgmod.UPDATE_LABELS.get(u.mode, u.mode)).lower())
        updates = (t("updates {mode} every {every}", mode=mode, every=v(_fmt(u.check_min, "min"))) if u.mode != "off"
                   else t("updates {mode}", mode=mode))
        feeds = (t("{on} extra feed on, {off} off", on=v(n_on), off=v(len(names) - n_on)) if n_on == 1
                 else t("{on} extra feeds on, {off} off", on=v(n_on), off=v(len(names) - n_on)))
        return "; ".join([feeds, updates])
    return ""


def receivers_lines(status: dict) -> str:
    """The Radios card's lines: one per dongle with its state dot and word."""
    e = html.escape
    s = status
    if not s["receivers"]:
        text = t("No librtlsdr, so no dongle can be seen.") if not s["library"] else t("No dongles: public feeds and the Amtrak tracker.")
        return f'<div class="line">{e(text)}</div>'
    return "".join(f'<div class="rxrow"><span class="state"><span class="dot {e(r["dot"])}"></span>{e(r["word"])}</span>'
                   f'<b>{e(r["device"])}</b> <span>{e(r["label"])}</span></div>' for r in s["receivers"])


def viewers_line(s: dict) -> str:
    """The Board card's line on who is watching; admin.js renders the same from status.json."""
    e = html.escape
    if s.get("quiet"):
        since = time.strftime("%-I:%M %p", time.localtime(s["quiet"])).replace("AM", "am").replace("PM", "pm")
        return f'<div class="line quiet">{e(t("Nobody watching since {time}; feeds slowed, lookups paused.", time=since))}</div>'
    n = int(s.get("viewers") or 0)
    if n:
        return f'<div class="line">{e(t("{n} screen watching", n=n) if n == 1 else t("{n} screens watching", n=n))}</div>'
    if s.get("quiet_after_min"):
        return f'<div class="line">{e(t("Nobody watching; quiet after {n} min.", n=_fmt(s["quiet_after_min"])))}</div>'
    return f'<div class="line">{e(t("Nobody watching."))}</div>'


def update_lines(u: dict | None) -> str:
    """The Board card's version and update lines (HTML); admin.js renders the
    same shape from /admin/status.json every five seconds."""
    e = html.escape
    if not u:
        return ""
    out = []
    v = u.get("version")
    if v:
        when = time.strftime("%b %-d, %-I:%M %p", time.localtime(v["date"])).replace("AM", "am").replace("PM", "pm")
        out.append('<div class="line">' + t("Version {version}, {when}", version=f'<b>{e(v["short"])}</b>', when=e(when)) + '</div>')
    tone = {"failed": "err", "error": "warn", "restart_pending": "ok", "updating": "ok", "checking": ""}.get(u.get("phase"), "")
    if u.get("behind") and u.get("phase") == "idle":
        tone = "ok" if u.get("can_update") else "warn"
    out.append(f'<div class="line update {tone}">{e(u.get("text") or "")}</div>')
    if u.get("titles"):
        out.append('<ul class="changes">' + "".join(f"<li>{e(title)}</li>" for title in u["titles"]) + "</ul>")
    if u.get("install_changed"):
        out.append(f'<div class="line small warn">{e(t("This update changes the install script; run scripts/install-pi.sh once after it."))}</div>')
    if u.get("checked_ago") is not None and u.get("phase") in ("idle", "failed", "error"):
        ago = u["checked_ago"]
        when = t("just now") if ago < 90 else t("{m} min ago", m=ago // 60) if ago < 3600 else t("{h} h ago", h=ago // 3600)
        mode = e(u.get("mode", ""))
        checked = (t("Checked {when}; {mode}, every {every}.", when=when, mode=mode, every=_fmt(u["every_min"], "min")) if u.get("mode") != "off"
                   else t("Checked {when}; {mode}.", when=when, mode=mode))
        out.append(f'<div class="line small">{checked} <a href="/admin/advanced">{e(t("Change"))}</a></div>')
    buttons = []
    if u.get("can_update") and u.get("mode") != "automatic":
        buttons.append(f'<button type="button" class="primary" data-update="now">{e(t("Update now"))}</button>')
    if u.get("can_check"):
        buttons.append(f'<button type="button" data-update="check">{e(t("Check now"))}</button>')
    if u.get("can_restart"):
        primary = 'class="primary" ' if u.get("ahead") else ""
        buttons.append(f'<button type="button" {primary}data-update="restart">{e(t("Restart"))}</button>')
    if buttons:
        out.append('<div class="buttons">' + "".join(buttons) + "</div>")
    return "".join(out)


def home_page(cfg: Config, status: dict) -> str:
    """The landing page: what the board is doing now (five cards, refreshed
    by admin.js from /admin/status.json), then one card per section with a
    line of its current values."""
    e = html.escape
    s = status
    online = s["online"]
    last = s["last"]
    last_html = (f'<div class="big">{e(last["title"])}</div><div class="line">{e(last["subtitle"])}</div><div class="line">{e(last["ago"])}</div>'
                 if last else f'<div class="line">{e(t("Nothing yet since the board started."))}</div>')
    tiles = s["tiles"]
    now_html = e(t("On screen now: quiet") if not tiles else t("On screen now: {n} tile", n=tiles) if tiles == 1 else t("On screen now: {n} tiles", n=tiles))
    qr = _qr_svg(s["kiosk_url"])
    https = ""
    if s["kiosk_https"]:
        admin_https = s["kiosk_https"].replace("/kiosk", "/admin")
        link = f'<a href="{e(admin_https)}/location">{e(admin_https)}</a>'
        https = '<div class="line small">' + t("For the location feature on a phone: {link} (accept the board's own certificate once).", link=link) + '</div>'
    where = s["where"]
    n_ap, n_rl = where["airports"], where["rail_lines"]
    airports = t("{n} airport", n=n_ap) if n_ap == 1 else t("{n} airports", n=n_ap)
    lines = t("{n} rail line", n=n_rl) if n_rl == 1 else t("{n} rail lines", n=n_rl)
    around = (t("{place}; {airports}, {lines}", place=e(where["place"]), airports=e(airports), lines=e(lines)) if where["place"]
              else t("{airports}, {lines}", airports=e(airports), lines=e(lines)))
    body = [f'<h1>{e(cfgmod.board_name(cfg))}</h1>', '<div class="cards status">',
            f'<section class="card" id="card-board"><h2>{e(t("Board"))}</h2>',
            f'<div class="line"><span class="state" data-status="online"><span class="dot {"ok" if online else "err"}"></span>{e(t("Online") if online else t("Offline"))}</span></div>',
            '<div class="line">' + t("up {uptime}", uptime=f'<span data-status="uptime">{e(s["uptime"])}</span>') + '</div>',
            f'<div data-status="viewers">{viewers_line(s)}</div>',
            f'<div data-status="update">{update_lines(s.get("update"))}</div></section>',
            f'<section class="card" id="card-screen"><h2>{e(t("The screen"))}</h2>',
            f'<div class="qrwrap"><div class="qrcell">{qr}</div><div><div class="line"><a href="{e(s["kiosk_url"])}" class="url">{e(s["kiosk_url"])}</a></div>',
            f'<div class="line">{e(t("Open this on the tablet, then Share, Add to Home Screen."))}</div>', https, '</div></div></section>',
            f'<section class="card" id="card-where"><h2>{e(t("Where"))}</h2>',
            f'<div class="big">{e(where["label"])}</div>',
            f'<div class="line">{around}</div>',
            (f'<div class="line small" data-status="network">{e(where["network"])}</div>' if where.get("network") else ""),
            f'<div class="line"><a href="/admin/location">{e(t("Where the board is"))}</a></div></section>',
            f'<section class="card" id="card-radios"><h2>{e(t("Radios"))}</h2>',
            f'<div data-status="receivers">{receivers_lines(s)}</div>',
            f'<div class="line"><a href="/admin/radios">{e(t("Radios"))}</a></div></section>',
            f'<section class="card" id="card-last"><h2>{e(t("Last pass"))}</h2>',
            f'<div data-status="last">{last_html}</div>',
            f'<div class="line" data-status="tiles">{now_html}</div></section>',
            '</div>', f'<h2 class="sectionhead">{e(t("Settings"))}</h2>', '<div class="cards">']
    body += [f'<a class="card" href="/admin/{pid}"><div class="title">{icon(ic)}{e(t(title))}</div><div class="line">{page_summary(pid, cfg)}</div></a>'
             for pid, title, ic, *_ in cfgmod.ADMIN_PAGES]
    body.append("</div>")
    return shell(cfg, "", "\n".join(body), title=t("Settings"))


def _fmt(v: float, unit: str = "") -> str:
    """A number as a person writes it: 3, 2.5, 10,000; with its unit."""
    n = int(v) if float(v).is_integer() else round(v, 2)
    return f"{n:,}{(' ' + unit) if unit else ''}"


def page_intro(page_id: str, cfg: Config) -> str:
    """What this page's settings do on the board, in current values, as HTML
    (values in <b>). Re-rendered after every save so the person reads the
    effect of a change in prose."""
    e = html.escape
    v = lambda x: f"<b>{e(str(x))}</b>"
    a, ev, b, r, w, d, src = cfg.aircraft, cfg.events, cfg.birds, cfg.rail, cfg.weather, cfg.display, cfg.sources
    on = lambda name: bool((src.get(name) or {}).get("enabled"))
    sget = lambda name, key: cfgmod.cfg_get(cfg, "sources." + name, key)
    # Every sentence is one whole string per case; sentences are joined with a space.
    days = t("days")
    if page_id == "screen":
        panel = {"birds_day_sky_night": t("birds by day and the sky by night"), "sky": t("the sky all day"), "birds": t("birds all day")}[d.panel3]
        idle = [t(lab).lower() for val, lab, _ in cfgmod.IDLE_CHOICES if val in d.idle]
        if not idle:
            between = t("nothing but the strip and the next-up column")
        elif len(idle) == 1:
            between = idle[0]
        else:
            between = t("{list} and {last}", list=", ".join(idle[:-1]), last=idle[-1])
        n = ev.max_tiles
        sentences = [t("The clock, weather and sky strip is always on; its third panel shows {panel}.", panel=v(panel)),
                     t("Between passes the screen shows {between}.", between=v(between)),
                     t("Up to {n} tile side by side; a single tile leaves room for the next-up column.", n=v(n)) if n == 1
                     else t("Up to {n} tiles side by side.", n=v(n)),
                     t("Live tiles {count} the seconds to closest approach.", count=v(t("count") if d.live_timer else t("do not count")))]
        if d.quiet_after_min:
            sentences.append(t("With no screen connected for {n}, the board goes quiet: feeds slowed, lookups paused, until one connects.", n=v(_fmt(d.quiet_after_min, "min"))))
        else:
            sentences.append(t("The board never goes quiet; it polls its feeds whether or not a screen is connected."))
        if d.santa:
            sentences.append(t("Santa flies on Christmas Eve."))
        return " ".join(sentences)
    if page_id == "aircraft":
        radius = v(_fmt(a.radius_nm, "nm"))
        sentences = [t("An aircraft gets a tile while it is within {d} and below {alt}.", d=radius, alt=v(_fmt(a.max_alt_ft, "ft"))) if a.max_alt_ft
                     else t("An aircraft gets a tile while it is within {d} at any altitude.", d=radius),
                     t("One lined up on the location gets its tile up to {m} early, with a countdown.", m=v(_mins(a.heads_up_min * 60))) if a.heads_up_min
                     else t("No early warning for arrivals.")]
        if a.military_radius_nm:
            sentences.append(t("Military aircraft within {d} get a tile at any altitude and go first.", d=v(_fmt(a.military_radius_nm, "nm"))))
        sentences.append(t("The tile stays {linger} after it leaves, and the same aircraft cannot start another for {cooldown}.",
                           linger=v(_mins(ev.linger_s)), cooldown=v(_mins(ev.cooldown_s))))
        return " ".join(sentences)
    if page_id == "trains":
        sentences = [t("An Amtrak train gets a tile within {d} of the location.", d=v(_fmt(r.amtrak_radius_nm, "nm")))]
        if r.amtrak_heads_up_nm:
            sentences.append(t("One approaching within {d} gets its tile early, with a countdown.", d=v(_fmt(r.amtrak_heads_up_nm, "nm"))))
        sentences.append(t("The next train due at {station} is listed in Next up.", station=v(r.amtrak_station)) if r.amtrak_station
                         else t("No station is set, so Next up lists no trains."))
        sentences.append(t("A train's tile stays {hold} after it was last seen.", hold=v(_mins(ev.train_hold_s))))
        sentences.append(t("Freight trains are heard on the end-of-train radio when a dongle listens for it, at {db} over the noise.",
                           db=v(_fmt(r.eot_near_db, "dB"))))
        return " ".join(sentences)
    if page_id == "ships":
        listening = {x["listen"] for x in cfg.receivers}
        if "ais" in listening or on("ships"):
            return " ".join([t("A boat heard on AIS within {d} of the location gets a tile with its name, type, speed and course, kept {held} after its last report.",
                               d=v(_fmt(sget("ships", "radius_nm"), "nm")), held=v(_mins(sget("ships", "hold_s")))),
                             t("AIS is line of sight at 162 MHz, so a lake or harbor a few miles off can be in range.")])
        return " ".join([t("No dongle listens for AIS yet, so there are no ships."),
                         t("Give a dongle the Ships job on the Radios page (it wants a VHF antenna) and the boats it hears appear here.")])
    if page_id == "radios":
        listening = sorted({x["listen"] for x in cfg.receivers})
        if not cfg.receivers:
            return " ".join([t("No receivers configured: the board runs on the public feeds and the Amtrak tracker."),
                             t("Plug a dongle in and it appears below.")])
        n, kinds = len(cfg.receivers), v(", ".join(listening))
        return " ".join([t("{n} receiver configured, listening for {kinds}.", n=v(n), kinds=kinds) if n == 1
                         else t("{n} receivers configured, listening for {kinds}.", n=v(n), kinds=kinds),
                         t("Each dongle hears one band; the table says what, and the catalog below what else a dongle could do.")])
    if page_id == "weather":
        units = t("Fahrenheit and mph") if w.units == "imperial" else t("Celsius and km/h")
        sentences = [t("Temperatures and winds in {units}.", units=v(units)),
                     t("The week ahead comes from {model}; the forecast is fetched every {every}.",
                       model=v(t(cfgmod.FORECAST_LABELS.get(w.forecast, w.forecast))), every=v(_mins(w.refresh_s))),
                     t("Weather balloons reported to SondeHub within {d} are watched, with a tile inside {near}.",
                       d=v(_fmt(sget("sondes", "radius_km"), "km")), near=v(_fmt(sget("sondes", "near_km"), "km"))) if on("sondes")
                     else t("The weather balloon feed is off (Advanced).")]
        return " ".join(sentences)
    if page_id == "space":
        parts = [t("The Space Station and other bright satellites get a tile for their visible passes, worked out here from Celestrak's orbits")]
        if on("starlink"):
            parts.append(t("a Starlink batch launched within {age} is listed as a train of lights while it is one",
                           age=v(_fmt(sget("starlink", "max_age_days"), days))))
        if on("launches"):
            parts.append(t("rocket launches from pads within {d} go into Next up, up to {ahead} ahead",
                           d=v(_fmt(sget("launches", "max_km"), "km")), ahead=v(_fmt(sget("launches", "horizon_days"), days))))
        return "; ".join(parts) + ". " + t("Sunrise, sunset, the Moon, the planets and tonight's sky events are always on.")
    if page_id == "nature":
        d_birds = v(_fmt(b.radius_km, "km"))
        parts = [t("bird reports within {d}", d=d_birds) if b.api_key else t("bird reports within {d} (no eBird key yet)", d=d_birds)]
        if on("inaturalist"):
            parts.append(t("iNaturalist sightings within {d}", d=v(_fmt(sget("inaturalist", "radius_km"), "km"))))
        text = t("The board watches {feeds}.", feeds=", ".join(parts))
        if on("quakes"):
            text += " " + t("Earthquakes of magnitude {mag} or more within {d} get a tile for an hour after they happen.",
                            mag=v(_fmt(sget("quakes", "min_mag"))), d=v(_fmt(sget("quakes", "radius_km"), "km")))
        return text
    if page_id == "traffic":
        if not on("traffic"):
            return " ".join([t("The traffic feed is off."),
                             t("Switch it on under Advanced, Extra feeds, and crashes, closures and roadwork on nearby roads get a tile.")])
        p = _traffic_provider(cfg)
        chosen = str(sget("traffic", "provider") or "auto").lower()
        sentences = [t("Crashes, closures and roadwork within {d} of the location get a tile while {provider} lists them.",
                       d=v(_fmt(sget("traffic", "radius_mi"), "mi")), provider=v(p.name))]
        if chosen == "auto":
            sentences.append(t("Auto picked {provider} for this location.", provider=v(p.name)))
        sentences.append(t("The key is set.") if sget("traffic", "api_key") else t("No key yet, so there are no incidents until one is pasted below."))
        return " ".join(sentences)
    if page_id == "location":
        loc = cfg.location
        where = t("{label} in {place}", label=v(loc.label), place=v(loc.place)) if getattr(loc, "place", "") else v(loc.label)
        n_ap, n_rl = len(cfg.airports), len(cfg.rail.lines)
        airports = t("{n} airport", n=v(n_ap)) if n_ap == 1 else t("{n} airports", n=v(n_ap))
        lines = t("{n} rail line", n=v(n_rl)) if n_rl == 1 else t("{n} rail lines", n=v(n_rl))
        return t("The board is at {where} ({lat}, {lon}), on {tz}, with {airports} and {lines} around it.",
                 where=where, lat=f"{loc.lat:.4f}", lon=f"{loc.lon:.4f}", tz=v(loc.timezone or t("the device time zone")), airports=airports, lines=lines)
    if page_id == "lookups":
        en = cfg.enrich
        return " ".join([t("A FlightAware key is set for routes the free database does not know.") if en.aeroapi_key
                         else t("No FlightAware key: routes come from the free database only."),
                         t("Photos are kept {days} after their last use.", days=v(_fmt(en.photo_cache_days, days))),
                         t("A looked-up route must end within {d}.", d=v(_fmt(en.route_sanity_nm, "nm")))])
    if page_id == "advanced":
        names = {sec[8:]: label for sec, key, kind, label, _ in cfgmod.SOURCE_TUNABLES if key == "enabled"}
        on_ = [t(label) for n, label in names.items() if on(n)]
        off = [t(label) for n, label in names.items() if not on(n)]
        return " ".join([t("Extra feeds on: {on}.", on=v(", ".join(on_) or t("none"))),
                         t("Off: {off}.", off=v(", ".join(off) or t("none"))),
                         t("The settings file is {path}.", path=f"<code>{e(str(cfg.path))}</code>")])
    return _help_html(t(blurb_of(page_id)))


MOVE_FORM = """<section class="card" id="move-card"><h2>{{H_MOVE}}</h2>
{{MOVED}}
<form method="post" action="/admin/move" id="move" data-tls-port="{{TLS_PORT}}">
  <div class="control"><input type="text" name="address" id="address" placeholder="{{PLACEHOLDER}}" aria-label="{{ADDRESS}}"></div>
  <div class="control"><input type="text" name="name" id="place-name" placeholder="{{SAVE_AS}}" aria-label="{{SAVE_AS}}"><input type="hidden" name="source" id="move-source" value="typed"></div>
  <div class="actions"><button type="submit" class="primary" id="move-go">{{GO}}</button><button type="button" id="here">{{HERE}}</button></div>
</form>
<p class="note" id="here-note" role="status"></p>
<p class="help">{{HELP}}</p>
</section>"""


def _move_form(cfg: Config, moved_html: str) -> str:
    """The Move the board card, its words in the active language."""
    e = html.escape
    help_ = "\n".join([
        e(t("Geocodes the address, then finds the airports and runways, rail lines and time zone around it and applies them live.")),
        e(t("The place you leave keeps its settings (distances, the Amtrak station, the nature and traffic choices, runway crossings), and a place you come back to gets them again; see Saved places below.")),
        e(t("A name saves the destination as a place to come back to. Without one, a typed address is saved under the town's name and the device's location is the roaming place, which carries its settings from stop to stop.")),
        e(t("\"Use this device's location\" asks the phone or computer you are holding for its position, unless an address is typed above, which always wins.")),
        e(t("Coordinates are kept exactly on the board; only a point rounded to about 100 m is sent out, for the place name.")),
    ])
    return (MOVE_FORM.replace("{{MOVED}}", moved_html).replace("{{TLS_PORT}}", str(cfg.display.web_tls_port or 0))
            .replace("{{H_MOVE}}", e(t("Move the board"))).replace("{{PLACEHOLDER}}", e(t("Street address, or a town, or lat, lon")))
            .replace("{{ADDRESS}}", e(t("Address"))).replace("{{GO}}", e(t("Move the board here")))
            .replace("{{SAVE_AS}}", e(t("Save as (optional): Home, Lake house")))
            .replace("{{HERE}}", e(t("Use this device's location"))).replace("{{HELP}}", help_))


def places_section(cfg: Config) -> str:
    """The Saved places card: every place the board has been, with its own
    settings, and the forms to go back, save the current spot, rename or forget."""
    e = html.escape
    entries = cfgmod.places(cfg)
    loc = cfg.location
    here = placesmod.find(entries, loc.lat, loc.lon)
    rows = []
    for p in sorted(entries, key=lambda p: (p.get("kind") == placesmod.ROAMING, str(p.get("name", "")).lower())):
        n = e(str(p["name"]))
        kind = f' <span class="state">{e(t("roaming"))}</span>' if p.get("kind") == placesmod.ROAMING else ""
        now = f' <span class="state"><span class="dot ok"></span>{e(t("here now"))}</span>' if p is here else ""
        where = ", ".join(x for x in [str(p.get("place") or ""), t("saved {date}", date=str(p.get("saved") or ""))] if x and not x.endswith(" "))
        go = "" if p is here else (f'<form method="post" action="/admin/places/go" class="inline"><input type="hidden" name="name" value="{n}">'
                                    f'<button type="submit">{e(t("Go here"))}</button></form> ')
        rename = (f'<form method="post" action="/admin/places/rename" class="inline"><input type="hidden" name="name" value="{n}">'
                  f'<input type="text" name="new_name" placeholder="{e(t("New name"))}" aria-label="{e(t("New name"))}" size="12"> '
                  f'<button type="submit">{e(t("Rename"))}</button></form> ')
        forget = (f'<form method="post" action="/admin/places/forget" class="inline"><input type="hidden" name="name" value="{n}">'
                  f'<button type="submit">{e(t("Forget"))}</button></form>')
        nets = []
        for nid in (p.get("networks") or []):
            nets.append(f'{e(netid.describe([nid]))} <form method="post" action="/admin/places/forget-network" class="inline"><input type="hidden" name="name" value="{n}">'
                        f'<input type="hidden" name="id" value="{e(nid)}"><button type="submit" class="small" title="{e(t("Forget this network"))}">×</button></form>')
        nets_html = f'<br><small>{e(t("Networks:"))} {" · ".join(nets)}</small>' if nets else ""
        rows.append(f'<div class="row keyrow"><span class="k"><b>{n}</b>{kind}{now}<br><small>{e(where)}</small>{nets_html}</span><span class="placeacts">{go}{rename}{forget}</span></div>')
    save = ""
    if here is None or here.get("kind") == placesmod.ROAMING:
        save = (f'<form method="post" action="/admin/places/save" class="inline">'
                f'<input type="text" name="name" placeholder="{e(t("Save this place as"))}" aria-label="{e(t("Save this place as"))}"> '
                f'<button type="submit">{e(t("Save"))}</button></form>')
    help_ = " ".join([
        t("Each place keeps the settings that belong to it: how far out to watch, the Amtrak station and known trains, the nature radii and favorite, the traffic feed and its key, and the runway crossings and main airport."),
        t("They are saved when the board leaves and restored when it is back within a kilometer, whether by address or by the device's location."),
        t("Keys, radios, the screen and updates belong to the board and never move."),
    ])
    body = "".join(rows) or f'<p class="help">{e(t("No places yet. The first move saves this one."))}</p>'
    return f'<section class="card"><h2>{e(t("Saved places"))}</h2><p class="help">{e(help_)}</p>{network_verdict(cfg)}{body}{save}</section>'


def network_verdict(cfg: Config, watch=None) -> str:
    """What the network the board is on says, with the same choices the kiosk
    bar offers: a line at the top of the Saved places card. (Strings are built
    before the f-strings: Python 3.11 cannot nest the same quote.)"""
    e = html.escape
    ids = netid.fingerprint()
    entries = cfgmod.places(cfg)
    here = placesmod.find(entries, cfg.location.lat, cfg.location.lon)
    if not ids:
        msg = e(t("No network with a router right now (the board's own hotspot, or no network), so nothing to recognise."))
        return f'<p class="note">{msg}</p>'
    net = netid.describe(ids)
    if here is not None and set(ids) & set(here.get("networks") or []):
        msg = e(t("This network ({net}) is {name}'s.", net=net, name=here["name"]))
        return f'<p class="note"><span class="dot ok"></span> {msg}</p>'
    m = placesmod.match(entries, ids)
    if m is not None and m is not here:
        msg = e(t("This network ({net}) belongs to {name}.", net=net, name=m["name"]))
        label = e(t("Switch to {name}", name=m["name"]))
        return (f'<p class="note">{msg} <form method="post" action="/admin/places/switch" class="inline">'
                f'<input type="hidden" name="name" value="{e(m["name"])}"><button type="submit" class="primary">{label}</button></form></p>')
    msg = e(t("This network ({net}) is new to the board. If the board has moved, use the address or the device's location above.", net=net))
    here_form = ""
    if here is not None:
        label = e(t("We are at {name}", name=here["name"]))
        here_form = (f' <form method="post" action="/admin/places/here" class="inline"><input type="hidden" name="name" value="{e(here["name"])}">'
                     f'<button type="submit">{label}</button></form>')
    return f'<p class="note">{msg}{here_form}</p>'


def trust_card(cfg: Config) -> str:
    """How a tablet trusts the board's https, so the kiosk can ask it for its location."""
    import socket
    e = html.escape
    if not cfg.display.web_tls_port:
        return ""
    host = (socket.gethostname().split(".")[0] or "lookout").lower() + ".local"
    url = f"https://{host}:{cfg.display.web_tls_port}/kiosk"
    link = '<a href="/ca.crt">' + e(t("the board's certificate")) + "</a>"
    steps = [
        t("On the tablet, open {link} in Safari and allow the profile download.", link=link),
        e(t("Settings, Profile Downloaded, Install.")),
        e(t("Settings, General, About, Certificate Trust Settings: switch on the Lookout board CA.")),
        t("Open {url} in Safari and add it to the home screen in place of the old icon.", url="<code>" + e(url) + "</code>"),
    ]
    title = e(t("Trust this board on a tablet"))
    why = e(t("Browsers share a location only with a secure page, and an iPad home-screen app will not open one it does not trust. Once, per tablet:"))
    after = e(t("From then on the screen can ask the tablet where it is when the network says the board has moved."))
    items = "".join("<li>" + x + "</li>" for x in steps)
    return f'<section class="card"><h2>{title}</h2><p class="help">{why}</p><ol class="help">{items}</ol><p class="help">{after}</p></section>'


def edit_places(cfg, action: str, name: str, new: str = "") -> bool:
    """Rename or forget a saved place in the file."""
    from ruamel.yaml import YAML
    from board import places as placesmod
    yaml_rt = YAML(); yaml_rt.preserve_quotes = True; yaml_rt.indent(mapping=2, sequence=4, offset=2); yaml_rt.width = 200
    doc = yaml_rt.load(cfg.path.read_text())
    ok = placesmod.rename(doc, name, new) if action == "rename" else placesmod.forget(doc, name)
    if not ok:
        return False
    if action == "rename" and placesmod.find(placesmod.entries(doc), float(doc["location"]["lat"]), float(doc["location"]["lon"])) is placesmod.by_name(placesmod.entries(doc), new):
        doc["location"]["label"] = new.strip()          # renaming the place we are at renames the board's label too
    tmp = cfg.path.with_suffix(".yaml.tmp")
    with open(tmp, "w") as fp:
        yaml_rt.dump(doc, fp)
    tmp.replace(cfg.path)
    return True
SIMULATIONS = [
    ("aircraft", "Aircraft on the approach", "Puts a Southwest 737 on the approach for 45 seconds: a tile with the countdown, the route and the photo."),
    ("flight", "Followed flight", "A Southwest 737 most of the way from Austin, followed as a family member's flight: the onboard tile with the route map and the landing countdown, sped up so it lands, holds, drops to the bar and goes, all in about four minutes."),
    ("high", "High flier", "A Copa 737 at cruise, 5 nm out: above the ceiling, so a one-line mention instead of a tile."),
    ("bird", "Bird report", "A Northern Cardinal reported nearby, in the Birds panel."),
    ("train", "Amtrak train", "A train northbound on the nearby line, as the Amtrak tracker would report it."),
    ("eot", "Freight train on the radio", "A freight train's end-of-train device passing, as the radio would hear it: brake pipe, battery, marker light."),
]
SOURCE_SIMULATIONS = {
    "inaturalist": ("iNaturalist sighting", "A sighting reported nearby, in the Nature panel."),
    "quakes": ("Earthquake", "A small earthquake nearby, with a tile for an hour."),
    "launches": ("Rocket launch", "A launch counting down in Next up, with a tile around liftoff."),
    "sondes": ("Weather balloon", "A balloon drifting over, with a tile."),
    "traffic": ("Traffic incident", "An incident on a road nearby, with a tile."),
    "starlink": ("Starlink train", "A Starlink batch passing as a train of lights."),
    "ships": ("Boat on AIS", "A boat heard on AIS, with a tile and its position."),
}


def _test_section(sources) -> str:
    """The Advanced page's Test the screen card: one button per simulation the
    server offers, the extra feeds' only while they run."""
    e = html.escape
    items = list(SIMULATIONS)
    for name, src in (sources or {}).items():
        if hasattr(src, "simulate"):
            if name in SOURCE_SIMULATIONS:
                label, text = SOURCE_SIMULATIONS[name]
            else:
                label, text = name, t("A fake detection from the {name} feed.", name=name)
            items.append((name, label, text))
    rows = "".join(f'<div class="test"><button type="button" data-simulate="{e(name)}">{e(t(label))}</button><span>{e(t(text))}</span></div>'
                   for name, label, text in items)
    watch = t("Watch the screen, or {link}.", link=f'<a href="/kiosk">{e(t("open it here"))}</a>')
    return (f'<section class="card"><h2>{e(t("Test the screen"))}</h2><p class="help">'
            f'{e(t("Each button puts a fake pass on the board for a minute or so, to see the layout while the sky is quiet."))} {watch}</p>'
            + rows + '</section>')


def _location_section(cfg: Config) -> str:
    """The airports and rail lines the move found, read only, with how far."""
    from board.geo import bearing_deg, compass, haversine_nm
    e = html.escape
    loc = cfg.location
    kinds = {"large_airport": t("large airport"), "medium_airport": t("airport"), "small_airport": t("small airport"), "heliport": t("heliport")}
    rows = []
    for ap in cfg.airports:
        nm = haversine_nm(loc.lat, loc.lon, ap.lat, ap.lon)
        way = compass(bearing_deg(loc.lat, loc.lon, ap.lat, ap.lon))
        runways = ""
        if ap.arrival_runways or ap.departure_runways:
            runways = "<small>" + e(t("Arrivals over the location on {arrivals}, departures on {departures}.",
                                      arrivals=ap.arrival_runways or t("none"), departures=ap.departure_runways or t("none"))) + "</small>"
        facts = e(t("{name}, {kind}, {nm} nm {way}", name=ap.name or ap.icao, kind=kinds.get(ap.kind, ap.kind), nm=f"{nm:.1f}", way=way))
        rows.append(f'<div class="found"><b>{e(ap.label)}</b><span>{facts}</span>{runways}</div>')
    airports = "".join(rows) or f'<p class="help">{e(t("No airports found within 15 nm."))}</p>'
    rows = []
    for line in cfg.rail.lines:
        m = line.get("nearest_m")
        operator = line.get("operator") or ""
        facts = e(t("{operator}, {mi} mi away", operator=operator, mi=f"{m / 1609.344:.1f}") if m else operator)
        note = f'<small>{e(line["note"])}</small>' if line.get("note") else ""
        rows.append(f'<div class="found"><b>{e(line.get("name") or t("Rail line"))}</b><span>{facts}</span>{note}</div>')
    lines = "".join(rows) or f'<p class="help">{e(t("No rail lines found within 5 km."))}</p>'
    return (f'<section class="card"><h2>{e(t("Airports found"))}</h2><p class="help">{e(t("Within 15 nm (heliports within 6 nm), nearest first."))} '
            f'{e(t("Detection does not use these; the tile wording does."))}</p>{airports}</section>'
            f'<section class="card"><h2>{e(t("Rail lines found"))}</h2><p class="help">{e(t("Within 5 km, nearest first, from OpenStreetMap."))}</p>{lines}</section>')


def _flights_section(cfg: Config, flights) -> str:
    """The followed flights on the Aircraft page: the list (admin.js fills it
    from /flights.json), and the same look up by number and search by route
    as the kiosk's dialog, for a phone."""
    e = html.escape
    has_key = bool(flights is not None and flights.has_key())
    dates = "".join(f'<option value="{v}">{e(t(label))}</option>' for v, label in (("0", "Today"), ("1", "Tomorrow"), ("2", "Day after")))
    if has_key:
        search = (f'<h3>{e(t("Or search a route"))}</h3><div class="fl-fields">'
                  f'<input type="text" id="fl-from" list="fl-airports" placeholder="{e(t("From: city or code"))}" autocomplete="off">'
                  f'<input type="text" id="fl-to" list="fl-airports" placeholder="{e(t("To: city or code"))}" autocomplete="off"><datalist id="fl-airports"></datalist>'
                  f'<button type="button" class="primary" id="fl-search">{e(t("Search"))}</button></div><div id="fl-search-results"></div>')
    else:
        search = f'<p class="help">{e(t("Without a FlightAware key the board follows a flight number once it is in the air: position, speed and distance to go, but no times, gates or search by route. The key goes on the Lookups and photos settings page."))}</p>'
    return (f'<section class="card" id="flights-card"><h2>{e(t("Follow a flight"))}</h2>'
            f'<p class="help">{e(t("A followed flight is a Next up row while it is hours out, the first tile from the moment it leaves the gate until a while after it lands, then a line in the bottom bar. The screen keeps the same list under its Follow-a-flight button."))}</p>'
            f'<h3>{e(t("Following now"))}</h3>'
            f'<div id="fl-list"><p class="help">{e(t("Loading..."))}</p></div>'
            f'<h3>{e(t("Add by flight number"))}</h3><div class="fl-fields">'
            f'<input type="text" id="fl-ident" placeholder="{e(t("Flight number, such as WN 3012"))}" autocomplete="off" autocapitalize="characters">'
            f'<select id="fl-date">{dates}</select><button type="button" class="primary" id="fl-lookup">{e(t("Look up"))}</button></div><div id="fl-lookup-results"></div>'
            + search + "</section>")


def _aeroapi_usage_line(flights) -> str:
    """"FlightAware AeroAPI this month: 212 calls, about $1.06" for the Lookups page."""
    if flights is None or not flights.has_key():
        return ""
    u = flights.aero.usage()
    text = t("FlightAware AeroAPI this month: {calls} calls, about ${usd}. The Personal tier includes $5 a month; a followed flight costs about a quarter.",
             calls=u.get("calls", 0), usd=f"{u.get('usd', 0.0):.2f}")
    return f'<p class="help">{html.escape(text)}</p>'


def page_extra(cfg: Config, page_id: str, moved: str = "", rx: dict | None = None, saved: bool = False, sources=None, flights=None) -> dict:
    """Page-specific HTML around the settings rows: the move form and the
    airports and rail lines on the location page, the keys card on lookups,
    the dongle table and the catalog on radios, the test buttons and the
    file notes on advanced, the followed flights on aircraft."""
    e = html.escape
    if page_id == "location":
        moved_html = f'<div class="banner{" error" if moved.startswith("Move failed") else " ok"}">{e(moved)}</div>' if moved else ""
        return {"before": _move_form(cfg, moved_html) + places_section(cfg),
                "after": trust_card(cfg) + main_airport_form(cfg) + _location_section(cfg)}
    if page_id == "aircraft":
        return {"after": _flights_section(cfg, flights)}
    if page_id == "lookups":
        keys = [_aeroapi_usage_line(flights)]
        for sk, (sec, key, kind, label, _) in ROWS.items():
            if kind != "secret":
                continue
            page = next((pid for pid, *_, basic, advanced in cfgmod.ADMIN_PAGES if sk in basic + advanced), "advanced")
            is_set = bool(cfgmod.cfg_get(cfg, sec, key))
            keys.append(f'<div class="row keyrow"><span class="k">{e(t(label))}</span>'
                        f'<span class="state"><span class="dot {"ok" if is_set else ""}"></span>{e(t("Set") if is_set else t("Not set"))}</span>'
                        f'<a href="/admin/{page}">{e(t(PAGES[page][1]))}</a></div>')
        return {"after": f'<section class="card"><h2>{e(t("Keys"))}</h2><p class="help">{e(t("Every key the board can use, and the page it lives on."))}</p>'
                + "".join(keys) + "</section>"}
    if page_id == "radios":
        body = _receivers_section(cfg, rx or {}, saved)
        # The dongle table and its notes come first; the catalog of bands after the ship settings.
        cut = body.find(_catalog_heading())
        before, after = (body, "") if cut < 0 else (body[:cut], body[cut:])
        return {"before": f'<div class="card rxcard">{before}</div>', "after": f'<div class="card rxcard">{after}</div>' if after else "",
                "refresh": True}
    if page_id == "advanced":
        saved_to = t("Everything here is saved to {path}, with its comments kept, and the running board picks a change up on its next poll.",
                     path=f"<code>{e(str(cfg.path))}</code>")
        by_hand = e(t("Ports, panel geometry, the aircraft data source, airports and rail lines are edited in that file by hand and need a restart."))
        views = (f'<div class="line"><a href="/admin/debug">{e(t("Active event data"))}</a>: {e(t("the LED frame, the nearest aircraft the tracker can see, and the active events as the board holds them."))}</div>'
                 f'<div class="line"><a href="/led">{e(t("LED view"))}</a>: {e(t("the LED frame alone, as large as the window allows."))}</div>'
                 f'<div class="line"><a href="/state.json">state.json</a>: {e(t("the same data, raw."))}</div>')
        return {"before": _test_section(sources),
                "after": (f'<section class="card"><h2>{e(t("Under the hood"))}</h2>{views}</section>'
                          f'<section class="card"><h2>{e(t("The settings file"))}</h2><p class="help">{saved_to} {by_hand}</p></section>')}
    return {}


DEBUG_BODY = """<p class="intro">{{INTRO}}</p>
<section class="card"><h2>{{H_FRAME}}</h2>
<div style="display:inline-block;background:#000;padding:12px;border-radius:6px;border:1px solid #333"><div style="position:relative">
<canvas id="c" width="{{WIDTH}}" height="{{HEIGHT}}" style="display:block;image-rendering:pixelated"></canvas>
<div id="dots" style="position:absolute;left:0;top:0;pointer-events:none;background-image:radial-gradient(circle,transparent 36%,#000 44%)"></div></div></div>
<p class="help">{{P_FRAME}}</p></section>
<section class="card"><h2>{{H_NEAR}}</h2><p class="help"><span id="up"></span></p>
<div class="scroll"><table class="rx"><thead><tr><th>{{T_FLIGHT}}</th><th>{{T_TYPE}}</th><th>{{T_ALT}}</th><th>{{T_FPM}}</th><th>{{T_KT}}</th><th>{{T_NM}}</th><th>{{T_DIR}}</th><th></th></tr></thead><tbody id="near"></tbody></table></div></section>
<section class="card"><h2>{{H_EVENTS}}</h2><pre id="ev" style="background:#000;border:1px solid #333;border-radius:4px;padding:10px 12px;font-size:12px;line-height:1.4;color:#9a9;white-space:pre-wrap;max-height:60vh;overflow:auto"></pre></section>
<script>
(function () {
  var SCALE = 4, c = document.getElementById('c'), ctx = c.getContext('2d'), W = {{WIDTH}}, H = {{HEIGHT}}, dots = document.getElementById('dots');
  c.style.width = (W * SCALE) + 'px'; c.style.height = (H * SCALE) + 'px';
  dots.style.width = c.style.width; dots.style.height = c.style.height; dots.style.backgroundSize = SCALE + 'px ' + SCALE + 'px';
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"]/g, function (ch) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[ch]; }); }
  async function tick() {
    var img = new Image(); img.onload = function () { ctx.clearRect(0, 0, W, H); ctx.drawImage(img, 0, 0); }; img.src = '/frame.png?' + Date.now();
    try {
      var s = await (await fetch('/state.json')).json();
      document.getElementById('up').textContent = '{{UP}} ' + s.uptime_s + ' s';
      document.getElementById('near').innerHTML = s.sightings.map(function (a) {
        return '<tr style="' + (a.in_zone ? 'color:#ffb000' : '') + (a.simulated ? ';color:#e646c8' : '') + '"><td>' + esc(a.flight || a.hex) + '</td><td>' + esc(a.type) + '</td><td>' + esc(a.alt) + '</td><td>' + esc(a.rate) + '</td><td>' + (a.gs ? Math.round(a.gs) : '') + '</td><td>' + esc(a.dst) + '</td><td>' + esc(a.dir) + '</td><td>' + (a.in_zone ? '{{IN_ZONE}}' : '') + (a.simulated ? ' sim' : '') + '</td></tr>';
      }).join('') || '<tr><td colspan="8">{{NONE}}</td></tr>';
      document.getElementById('ev').textContent = s.events.length ? JSON.stringify(s.events, null, 1) : '{{DARK}}';
    } catch (e) {}
  }
  setInterval(tick, 1000); tick();
})();
</script>"""


def debug_page(cfg: Config) -> str:
    """The active event data page, under Advanced: the LED frame, the nearest
    aircraft the tracker can see, and the active events as the board holds
    them, refreshed every second from /state.json."""
    e = html.escape
    body = (DEBUG_BODY.replace("{{WIDTH}}", str(cfg.display.width)).replace("{{HEIGHT}}", str(cfg.display.height))
            .replace("{{INTRO}}", e(t("What the board sees right now, as it holds it. The test buttons are on the Advanced page; the screen view is at /kiosk.")))
            .replace("{{H_FRAME}}", e(t("The LED frame"))).replace("{{P_FRAME}}", e(t("One block per LED, exactly what the panels show; the LED view at /led fills a window with it.")))
            .replace("{{H_NEAR}}", e(t("Aircraft the tracker can see"))).replace("{{H_EVENTS}}", e(t("Active events")))
            .replace("{{T_FLIGHT}}", e(t("flight"))).replace("{{T_TYPE}}", e(t("type"))).replace("{{T_ALT}}", e(t("alt ft"))).replace("{{T_FPM}}", e(t("fpm")))
            .replace("{{T_KT}}", e(t("kt"))).replace("{{T_NM}}", e(t("nm"))).replace("{{T_DIR}}", e(t("dir")))
            .replace("{{UP}}", e(t("up"))).replace("{{IN_ZONE}}", e(t("in zone"))).replace("{{NONE}}", e(t("nothing within range"))).replace("{{DARK}}", e(t("(board dark)"))))
    body = crumbs([("/admin", t("Home")), ("/admin/advanced", t("Advanced"))], PAGES["advanced"][2], t("Active event data")) + body
    return shell(cfg, "advanced", body, title=t("Active event data"), wide=True, foot="")


def _catalog_heading() -> str:
    """The heading that starts the bands catalog on the radios page; page_extra
    splits the page body on it."""
    return f"<h2>{html.escape(t('What a dongle can listen to'))}</h2>"


def _place(cfg) -> str:
    """The town and state for the location: from the file, else looked up
    once from the coordinates and written back so it is not looked up again."""
    loc = cfg.location
    if getattr(loc, "place", ""):
        return loc.place
    try:
        from board import locate
        label = locate.place_label(loc.lat, loc.lon)
    except Exception:
        label = ""
    if label:
        try:
            cfgmod.save_settings(cfg, {("location", "place"): label})
            cfgmod.reload_if_changed(cfg)
        except Exception:
            pass
    return label


def main_airport_form(cfg) -> str:
    """Which airport is the main one: first in the list, the one the arrivals
    watch, the landing-direction votes and the route sanity check use."""
    if len(cfg.airports) < 2:
        return ""
    e = html.escape
    current = cfgmod.main_airport(cfg)
    opts = "".join(f'<option value="{e(a.icao)}"{" selected" if a is current else ""}>{e(a.label or a.icao)}{" (" + e(a.name) + ")" if a.name and a.name != a.label else ""}</option>'
                   for a in cfg.airports)
    return (f'<section class="card"><h2>{e(t("Main airport"))}</h2>'
            f'<p class="help">{e(t("The airport the board treats as home: Next up lists its arrivals, the landing direction is judged from its traffic, and a looked-up route must touch it."))} '
            f'{e(t("The others still get their departures and arrivals named."))}</p>'
            f'<form method="post" action="/admin/location/main-airport" class="inline"><select name="icao">{opts}</select> '
            f'<button type="submit">{e(t("Make this the main airport"))}</button></form></section>')


def set_main_airport(cfg, icao: str) -> bool:
    """Flag the chosen airport as the main one in the file (and unflag the rest)."""
    from ruamel.yaml import YAML
    yaml_rt = YAML(); yaml_rt.preserve_quotes = True; yaml_rt.indent(mapping=2, sequence=4, offset=2); yaml_rt.width = 200
    doc = yaml_rt.load(cfg.path.read_text())
    airports = doc.get("airports") or []
    if not any(a.get("icao") == icao for a in airports):
        return False
    for a in airports:
        if a.get("icao") == icao:
            a["main"] = True
        elif "main" in a:
            del a["main"]
    tmp = cfg.path.with_suffix(".yaml.tmp")
    with open(tmp, "w") as fp:
        yaml_rt.dump(doc, fp)
    tmp.replace(cfg.path)
    return True


def _traffic_provider(cfg: Config):
    """The traffic provider the board uses now: the setting's, or Auto's pick."""
    from board import traffic_providers as providers
    choice = str(cfgmod.cfg_get(cfg, "sources.traffic", "provider") or providers.AUTO).lower()
    p = providers.get(choice) if choice != providers.AUTO else None
    return p or providers.auto(cfg.location.lat, cfg.location.lon)


def blurb_of(page_id: str) -> str:
    return PAGES[page_id][3] if page_id in PAGES else ""


RAW_HEADERS = {"adsb": "time      type        hex     reg       callsign     alt   kt  trk        lat         lon     vr   sqk",
               "eot": "time      link  unit      brake pipe  battery     rear      light  arm      msg  fec",
               "ais": "time      ch  type                   mmsi       what the message says"}
TUNE_SECTION = """<div class="tune" style="border:1px solid #333;border-radius:4px;padding:12px 14px;margin:0 0 14px;background:#161616">
<div style="display:flex;gap:28px;flex-wrap:wrap;align-items:flex-end">
  <div><div style="color:#777;font-size:12px;text-transform:uppercase;letter-spacing:.06em">{{T_GAIN}}</div>{{GAIN_FIELD}}</div>
  <div id="tunefigs" style="display:flex;gap:22px;flex-wrap:wrap;font-size:13px;color:#aaa"></div>
</div>
<div style="margin-top:10px;font-size:13px;color:#999">
  {{SWEEP_BUTTON}}
  <span id="sweepnote">{{SWEEP_NOTE}}</span>
</div>
<div id="sweeptable" style="margin-top:8px"></div>
</div>
<script>
(function () {
  var dev = '{{DEVICE}}', sel = document.getElementById('tunegain'), figs = document.getElementById('tunefigs');
  var btn = document.getElementById('sweep'), note = document.getElementById('sweepnote'), tbl = document.getElementById('sweeptable');
  var T = {{T_WORDS}};      // the words below in the active language, inlined by _raw_page()
  function fill(s, kw) { return s.replace(/\\{(\\w+)\\}/g, function (m, k) { return k in kw ? String(kw[k]) : m; }); }
  function fig(label, v) { return '<div><div style="color:#777;font-size:12px;text-transform:uppercase;letter-spacing:.06em">' + label + '</div><b style="color:#eee;font-size:15px">' + (v == null ? '\u2013' : v) + '</b></div>'; }
  function post(path, body) { return fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/x-www-form-urlencoded' }, body: body || '' }); }
  sel.addEventListener('change', function () { post('/admin/receivers/' + dev + '/gain', 'gain=' + encodeURIComponent(sel.value)); });
  btn.addEventListener('click', function () {
    if (btn.textContent.indexOf('Stop') === 0) { post('/admin/receivers/' + dev + '/sweep', 'action=cancel'); return; }
    post('/admin/receivers/' + dev + '/sweep', 'action=start');
  });
  function tick() {
    fetch('/admin/receivers/' + dev + '/stats.json').then(function (r) { return r.json(); }).then(function (s) {
      var html = '';
      if (s.listen === 'adsb') {
        html += fig(T.messages_min, s.messages_min) + fig(T.aircraft_heard, s.aircraft) + fig(T.with_position, s.aircraft_pos)
             + fig(T.noise_floor, s.noise_db == null ? null : s.noise_db + ' dB') + fig(T.mean_signal, s.signal_db == null ? null : s.signal_db + ' dB')
             + fig(T.strongest, s.peak_db == null ? null : s.peak_db + ' dB');
      } else {
        html += fig(T.packets_min, s.packets_min);
      }
      html += fig(T.state, s.state) + fig(T.gain_in_force, s.gain + (s.gain_saved && s.gain_saved !== s.gain ? ' ' + fill(T.saved_as, { gain: s.gain_saved }) : ''));
      figs.innerHTML = html;
      if (document.activeElement !== sel && s.gain) sel.value = String(s.gain);
      var sw = s.sweep;
      if (sw && !sw.done) {
        btn.textContent = T.stop;
        note.textContent = fill(T.sweeping, { i: sw.i + 1, n: sw.gains.length, gain: sw.gains[sw.i] });
      } else {
        btn.textContent = T.find;
        if (sw && sw.done) note.textContent = fill(T.done, { gain: sw.best });
      }
      if (sw && sw.results.length) {
        var rows = sw.results.map(function (x) { return '<tr' + (sw.done && x.gain === sw.best ? ' style="color:#28dc50"' : '') + '><td>' + x.gain + ' dB</td><td>' + x.messages_min + '</td><td>' + x.aircraft + '</td><td>' + (x.noise_db == null ? '' : x.noise_db) + '</td><td>' + (x.signal_db == null ? '' : x.signal_db) + '</td></tr>'; });
        tbl.innerHTML = '<table class="rx" style="width:auto"><thead><tr><th>' + T.gain + '</th><th>' + T.messages_min_h + '</th><th>' + T.aircraft + '</th><th>' + T.noise_db + '</th><th>' + T.signal_db + '</th></tr></thead><tbody>' + rows.join('') + '</tbody></table>';
      } else { tbl.innerHTML = ''; }
    }).catch(function () {});
  }
  tick(); setInterval(tick, 4000);
})();
</script>
"""
RAW_PAGE_BODY = """<p class="intro">{{INTRO}}</p>
{{TUNE}}
<p class="note" style="margin-top:6px">{{WHAT}}</p>
<div style="margin:10px 0 6px;color:#777;font-size:13px"><span id="rawstate">{{T_CONNECTING}}</span> &middot; {{T_LINES}} &middot;
<label style="color:#999"><input type="checkbox" id="follow" checked> {{T_FOLLOW}}</label> &middot; <a href="#" id="clear">{{T_CLEAR}}</a></div>
<pre id="rawhead" style="background:#000;border:1px solid #333;border-bottom:0;border-radius:4px 4px 0 0;padding:8px 12px 4px;font-size:12px;line-height:1.4;color:#777;white-space:pre;margin:0">{{HEADER}}</pre>
<pre id="raw" style="background:#000;border:1px solid #333;border-radius:0 0 4px 4px;padding:6px 12px 10px;height:66vh;overflow:auto;font-size:12px;line-height:1.4;color:#ccd;white-space:pre;margin:0"></pre>
<script>
(function () {
  var pre = document.getElementById('raw'), st = document.getElementById('rawstate'), n = document.getElementById('rawcount');
  var follow = document.getElementById('follow'), count = 0, since = 0, es, kind = '{{KIND}}';
  var T = {{T_WORDS}};      // the state words in the active language, inlined by _raw_page()
  function pad(v, w, right) { v = (v == null ? '' : String(v)); if (v.length > w) v = v.slice(0, w); return right ? v.padStart(w) : v.padEnd(w); }
  var TYPES = {'1': 'ident', '2': 'surface', '3': 'position', '4': 'velocity', '5': 'alt+sqk', '6': 'squawk', '7': 'altitude', '8': 'reply'};
  function formatEot(line) {
    // traintap's CSV: timestamp,epoch,source,freq_hz,valid,corrected,unit_addr,pressure_psig,batt_charge_pct,batt_cond,
    //                 message_type,arm_status,motion,marker_light,turbine,valve_ckt,data_block,checkbits_rx
    var f = line.split(',');
    if (f.length < 18 || !/^\\d{4}-/.test(f[0])) return line;        // a stats, PASS or error line from the console
    var batt = (f[9] || '') + (f[8] ? ' ' + f[8] + '%' : '');
    return pad(f[2], 6) + pad(f[6], 10) + pad(f[7] ? f[7] + ' psi' : '', 12) + pad(batt, 12) + pad(f[12] === '1' ? 'moving' : f[12] === '0' ? 'still' : '', 10)
      + pad(f[13] === '1' ? 'on' : f[13] === '0' ? 'off' : '', 7) + pad(f[11], 9) + pad(f[10], 5) + (f[5] && f[5] !== '0' ? '~' + f[5] + 'b' : '')
      + (f[14] === '1' ? '  turbine' : '') + (f[15] === '1' ? '  valve' : '');
  }
  // AIS: the payload is 6 bits per character; the first 6 bits are the type, the next 30 the MMSI.
  var AIS_TYPES = {1: 'position', 2: 'position', 3: 'position', 4: 'base station', 5: 'ship name and voyage', 9: 'aircraft (SAR)',
    18: 'position (class B)', 19: 'position (class B)', 21: 'aid to navigation', 24: 'ship name (class B)', 27: 'position (long range)'};
  function aisBits(payload) {
    var bits = '';
    for (var i = 0; i < payload.length; i++) {
      var v = payload.charCodeAt(i) - 48; if (v > 40) v -= 8;
      if (v < 0 || v > 63) return null;
      bits += ('000000' + v.toString(2)).slice(-6);
    }
    return bits;
  }
  function u(bits, a, n) { return bits.length >= a + n ? parseInt(bits.substr(a, n), 2) : null; }
  function sg(bits, a, n) { var v = u(bits, a, n); if (v == null) return null; return v >= (1 << (n - 1)) ? v - (1 << n) : v; }
  function txt(bits, a, n) {
    var out = '';
    for (var i = a; i + 6 <= Math.min(bits.length, a + n); i += 6) { var c = parseInt(bits.substr(i, 6), 2); out += c < 32 ? String.fromCharCode(c + 64) : String.fromCharCode(c); }
    return out.replace(/@.*$/, '').trim();
  }
  function pos(bits, lonAt, latAt) {
    var lon = sg(bits, lonAt, 28), lat = sg(bits, latAt, 27);
    if (lon == null || lat == null || lon === 0x6791AC0 || lat === 0x3412140) return 'no fix';
    return (lat / 600000).toFixed(4) + ', ' + (lon / 600000).toFixed(4);
  }
  function formatAis(line) {
    // !AIVDM,fragments,fragment,id,channel,payload,fill*checksum
    var f = line.split(',');
    if (f.length < 7 || f[0].slice(-5) !== 'AIVDM') return line;
    var ch = f[4] || '-', payload = f[5] || '';
    if (!payload) return pad(ch, 4) + pad('empty', 23) + pad('', 11) + 'noise: nothing in the message, yet the checksum passed';
    if (f[2] !== '1') return pad(ch, 4) + pad('part ' + f[2] + ' of ' + f[1], 23) + pad('', 11) + 'continuation of the message above';
    var bits = aisBits(payload); if (!bits) return line;
    var type = u(bits, 0, 6), mmsi = u(bits, 8, 30), name = AIS_TYPES[type], what = '';
    if (type === 1 || type === 2 || type === 3) what = pos(bits, 61, 89) + '  ' + (u(bits, 50, 10) / 10).toFixed(1) + ' kt  course ' + (u(bits, 116, 12) / 10).toFixed(0) + '\u00b0';
    else if (type === 18 || type === 19) what = pos(bits, 57, 85) + '  ' + (u(bits, 46, 10) / 10).toFixed(1) + ' kt  course ' + (u(bits, 112, 12) / 10).toFixed(0) + '\u00b0';
    else if (type === 4) what = pos(bits, 79, 107);
    else if (type === 5) what = (txt(bits, 112, 120) || '(name in part 2)') + '  call ' + txt(bits, 70, 42);
    else if (type === 24) what = u(bits, 38, 2) === 0 ? txt(bits, 40, 120) : 'part B: type and size';
    else if (type === 21) what = txt(bits, 43, 120) + '  ' + pos(bits, 164, 192);
    else if (type === 27) what = (sg(bits, 44, 18) / 600).toFixed(2) + ', ' + (sg(bits, 62, 17) / 600).toFixed(2);
    var odd = !name || mmsi == null || mmsi < 100000000 || mmsi > 999999999;
    if (odd) what = 'likely noise: ' + (name ? 'an MMSI that is not nine digits' : 'type ' + type + ' is not something a boat sends on its own') + ', from a signal at the noise floor';
    return pad(ch, 4) + pad((type == null ? '?' : type) + ' ' + (name || 'binary / other'), 23) + pad(mmsi == null ? '' : mmsi, 11) + what;
  }
  function format(line, reg) {
    if (kind === 'eot') return formatEot(line);
    if (kind === 'ais') return formatAis(line);
    if (kind !== 'adsb' || line.slice(0, 4) !== 'MSG,') return line;
    // BaseStation: MSG,type,session,aircraft,hex,flight,dateGen,timeGen,dateLog,timeLog,callsign,alt,gs,track,lat,lon,vr,squawk,alert,emerg,spi,ground
    var f = line.split(',');
    return pad(f[1] + ' ' + (TYPES[f[1]] || ''), 12) + pad(f[4], 8) + pad(reg || '', 10) + pad(f[10].trim(), 9) + pad(f[11], 7, true) + pad(f[12] ? Math.round(f[12]) : '', 5, true)
      + pad(f[13] ? Math.round(f[13]) : '', 5, true) + pad(f[14], 11, true) + pad(f[15], 12, true) + pad(f[16], 7, true) + pad(f[17], 6, true)
      + (f[21] === '-1' ? ' ground' : '');
  }
  document.getElementById('clear').addEventListener('click', function (e) { e.preventDefault(); pre.textContent = ''; count = 0; n.textContent = '0'; });
  function connect() {
    es = new EventSource('/admin/receivers/{{DEVICE}}/raw?since=' + since);
    es.onopen = function () { st.textContent = T.live; };
    es.onerror = function () { st.textContent = T.reconnecting; };
    es.addEventListener('lines', function (ev) {
      // Newest line at the top: the batch is reversed and put before what is there.
      var rows = JSON.parse(ev.data), text = '';
      for (var i = rows.length - 1; i >= 0; i--) {
        var d = new Date(rows[i][1] * 1000);
        text += d.toTimeString().slice(0, 8) + '  ' + format(rows[i][2], rows[i][3]) + '\\n';
      }
      if (rows.length) since = rows[rows.length - 1][0];
      count += rows.length; n.textContent = count;
      pre.textContent = text + pre.textContent;
      if (pre.textContent.length > 400000) pre.textContent = pre.textContent.slice(0, 300000);
      if (follow.checked) pre.scrollTop = 0;
    });
  }
  connect();
})();
</script>
"""
def _raw_what(kind: str) -> str:
    """What the raw view of a band shows, one paragraph per sentence group,
    in the active language."""
    if kind == "adsb":
        return " ".join([
            t("One line per decoded Mode S message, laid out from readsb's BaseStation output."),
            t("Type: 1 identity (the callsign), 3 airborne position, 4 velocity, 5 altitude with squawk, 6 squawk, 7 altitude only, 8 all-call reply (just the address)."),
            t("Hex is the aircraft's ICAO address, the name the board files it under."),
            t("Reg is what it is registered as: for a US civil aircraft worked out from the address itself (the FAA assigns them by formula), for military and foreign ones from readsb's database once it has seen the aircraft."),
            t("The callsign only arrives in type 1 messages."),
            t("Altitude in feet, speed in knots, track in degrees, vertical rate in feet a minute."),
            t("Hundreds a second near a busy airport."),
        ])
    if kind == "eot":
        return " ".join([
            t("One line per end-of-train packet that passed its check code, from traintap's packet log."),
            t("Link: EOT is the device on the last car talking to the locomotive, DPU a mid-train locomotive on the next channel."),
            t("Unit is the device's own address, the same for a given device every trip."),
            t("Brake pipe is the air pressure at the rear in psi (about 90 is charged and ready; a drop means a brake application)."),
            t("Battery is the device's condition and charge."),
            t("Rear says whether the last car is moving; light whether the red marker is lit."),
            t("Arm is Normal, Arming or Armed (emergency braking from the rear enabled)."),
            t("Msg is the 3-bit message type, fec how many bits the check code had to repair."),
            t("Between packets the console's PASS line sums up a train once it has gone."),
            t("Silence between trains is normal."),
        ])
    if kind == "ais":
        return " ".join([
            t("AIS-catcher's output, one NMEA sentence (!AIVDM) per message as the boat sent it; the page decodes the type, the MMSI and the position or name from its 6-bit payload."),
            t("Boats send position reports (types 1, 2, 3, 18) every few seconds and their name (types 5, 24) every six minutes."),
            t("A lone message of an odd type, an empty payload, or an MMSI that is not nine digits is almost always noise that happened to pass the checksum, and is marked as such."),
            t("Silence is normal unless a boat with AIS is in range."),
        ])
    return ""


def _js(s: str) -> str:
    """A string as a JavaScript literal, safe inside a <script>."""
    return json.dumps(s).replace("</", "<\\/")


def _raw_page(cfg: Config, device: str, row: dict | None) -> str:
    e = html.escape
    if row is None:
        intro = t("No receiver is configured on dongle {device}.", device=e(device))
        what = ""
    else:
        intro = t("{device} listens for {band} with {decoder}: {state}.", device=f"<b>{e(device)}</b>",
                  band=f'<b>{e(row.get("label") or row.get("listen") or "")}</b>', decoder=e(row.get("decoder") or t("its decoder")),
                  state=e(_state_word(row.get("state") or "")))
        if row.get("state_text"):
            intro += " " + e(row["state_text"])
        what = _raw_what(row.get("listen") or "")
    kind = (row or {}).get("listen") or ""
    tune = ""
    if row is not None:
        from board.receivers.presets import GAIN_CHOICES
        gain_field = _field("gain", GAIN_CHOICES, row.get("gain_now") or "auto", attrs=' id="tunegain"')
        if kind == "adsb":
            sweep_button = f'<button type="button" id="sweep" style="margin:0 10px 0 0;padding:5px 12px">{e(t("Find the best gain"))}</button>'
            sweep_note = (e(t("Steps through 28 to 49.6 dB, about 75 seconds each (ten minutes in all), then saves the gain that heard the most messages."))
                          + "\n  " + e(t("A gain change restarts the decoder, so give any setting a minute before judging it.")))
        else:
            sweep_button = ""
            sweep_note = (e(t("A sweep needs a steady signal to count, which only ADS-B has; for this band set the gain by hand."))
                          + "\n  " + e(t("A gain change restarts the decoder, so give any setting a minute before judging it.")))
        words = {"messages_min": t("messages / min"), "aircraft_heard": t("aircraft heard"), "with_position": t("with position"),
                 "noise_floor": t("noise floor"), "mean_signal": t("mean signal"), "strongest": t("strongest"), "packets_min": t("packets / min"),
                 "state": t("state"), "gain_in_force": t("gain in force"), "saved_as": t("(saved: {gain})"),
                 "stop": t("Stop the sweep"), "find": t("Find the best gain"), "sweeping": t("Sweeping: step {i} of {n} at {gain} dB."),
                 "done": t("Done: {gain} dB heard the most and is saved."), "gain": t("Gain"), "messages_min_h": t("Messages / min"),
                 "aircraft": t("Aircraft"), "noise_db": t("Noise dB"), "signal_db": t("Signal dB")}
        tune = (TUNE_SECTION.replace("{{GAIN_FIELD}}", gain_field).replace("{{DEVICE}}", quote(device, safe=""))
                .replace("{{T_GAIN}}", e(t("Gain (dB)"))).replace("{{SWEEP_BUTTON}}", sweep_button).replace("{{SWEEP_NOTE}}", sweep_note)
                .replace("{{T_WORDS}}", _js(words)))
    lines = t("{count} lines", count='<span id="rawcount">0</span>')
    body = (RAW_PAGE_BODY.replace("{{INTRO}}", intro).replace("{{TUNE}}", tune).replace("{{WHAT}}", e(what)).replace("{{DEVICE}}", quote(device, safe=""))
            .replace("{{KIND}}", e(kind)).replace("{{HEADER}}", e(RAW_HEADERS.get(kind, "time      line")))
            .replace("{{T_CONNECTING}}", e(t("connecting"))).replace("{{T_LINES}}", lines)
            .replace("{{T_FOLLOW}}", e(t("stay at the top (newest first)"))).replace("{{T_CLEAR}}", e(t("clear")))
            .replace("{{T_WORDS}}", _js({"live": t("live"), "reconnecting": t("reconnecting")})))
    title = t("Receiver {device}", device=device)
    body = crumbs([("/admin", t("Home")), ("/admin/radios", t("Radios"))], PAGES["radios"][2], title) + body
    # No auto-reload on this page: the stream keeps it current.
    return shell(cfg, "radios", body, title=title, wide=True, foot="")


DEFAULT_SERIALS = ("00000000", "00000001", "")
STATE_DOTS = {"listening": "ok", "quiet": "info", "starting": "warn", "absent": "warn", "duplicate": "warn", "down": "warn",
              "missing_decoder": "err", "no_library": "err", "unsupported": "", "stopped": ""}


def _state_word(state: str) -> str:
    """A receiver state as the word a person reads, in the active language."""
    return {"listening": t("Listening"), "quiet": t("Quiet"), "starting": t("Starting"), "absent": t("Not plugged in"),
            "duplicate": t("Duplicate serial"), "down": t("Down"), "missing_decoder": t("Decoder not installed"),
            "no_library": t("No librtlsdr"), "unsupported": t("Not built yet"), "stopped": t("Stopped")}.get(state, state)


def _labelling_help() -> str:
    """How to give a dongle its own serial, a closed group under the dongle table."""
    e = html.escape
    first = " ".join([
        e(t("The board, readsb and AIS-catcher all pick a dongle by its USB serial.")),
        e(t("Some dongles (the Nooelec NESDR SMArt v5 among them) come with a unique serial from the factory and need nothing.")),
        t("Many others all say {serial}, and two of those plugged in together cannot be told apart.", serial="<code>00000001</code>"),
        e(t("The fix is a one-time write to the dongle's own EEPROM, which the board never does by itself.")),
        e(t("With exactly one dongle plugged in, from the project directory:")),
    ])
    commands = ("scripts/label-dongles.sh            # " + e(t("writes the next free label, LKOUT001, LKOUT002, ...")) + "\n"
                "scripts/label-dongles.sh TRAIN01    # " + e(t("or a label of your choice, up to 8 letters and digits")))
    last = " ".join([
        t("It backs up the EEPROM to {dir}, asks before writing, and tells you to unplug and replug.", dir="<code>.cache/eeprom/</code>"),
        e(t("Repeat for each dongle that needs it, put a sticker with the label on the case, then plug them all in and pick their jobs above.")),
    ])
    return (f'<details class="plain" id="labelling"><summary>{e(t("Giving a dongle its own serial"))}</summary>'
            f'<p>{first}</p><pre>{commands}</pre><p>{last}</p></details>')


def _ago(epoch, now) -> str:
    if not epoch:
        return ""
    s = int(now - epoch)
    if s < 15:
        return t("just now")
    if s < 90:
        return t("{s} s ago", s=s)
    if s < 5400:
        return t("{m} min ago", m=s // 60)
    return t("{h} h ago", h=s // 3600)


def _serial_verdict(serial: str, duplicates: set) -> str:
    """One line under a dongle's serial: can the board rely on it?"""
    e = html.escape
    link = f'<a href="#labelling">{e(t("Give it its own serial"))}</a>'
    if serial in duplicates:
        return (f'<small class="warn">{e(t("Shared with another dongle plugged in now; the board cannot tell them apart."))} {link}.</small>')
    if serial in DEFAULT_SERIALS:
        return (f'<small class="warn">{e(t("The factory default many dongles share."))} '
                f'{e(t("Fine on its own; a second dongle with the same one cannot be told apart."))} '
                + t("{link} before adding another.", link=link) + '</small>')
    return ""                      # a unique serial needs no comment


def _receivers_section(cfg: Config, rx: dict, saved: bool) -> str:
    """The receivers page body: the state callouts, the dongle table with a
    control per column from _field(), how to give a dongle its own serial,
    and the catalog of what a dongle could listen to."""
    from board.receivers.presets import GAIN_CHOICES
    e = html.escape
    now = time.time()
    lib = rx.get("library") or {}
    devices = rx.get("devices") or []
    duplicates = set(rx.get("duplicates") or [])
    catalogue = rx.get("catalogue") or []
    built = [c for c in catalogue if c.get("status") == "built"]
    compare = rx.get("compare") or {}
    # The configuration is the saved file (so a save shows at once); the state
    # is whatever the manager last reported, which catches up on the next poll.
    status = {r["device"]: r for r in rx.get("receivers") or []}
    receivers: dict[str, dict] = {}
    for entry in getattr(cfg, "receivers", None) or []:
        if entry["listen"] in ("", "none", "off") or not entry["device"]:
            continue
        row = status.get(entry["device"])
        if row and row.get("listen") == entry["listen"]:
            receivers[entry["device"]] = dict(row, gain=entry["gain"], ppm=entry["ppm"], name=entry["name"])
        else:
            preset = next((c for c in catalogue if c["id"] == entry["listen"]), None)
            receivers[entry["device"]] = {"device": entry["device"], "listen": entry["listen"], "gain": entry["gain"], "ppm": entry["ppm"],
                                          "name": entry["name"], "label": preset["label"] if preset else entry["listen"],
                                          "antenna": preset["antenna"] if preset else "", "state": "starting",
                                          "state_text": t("Saved; the board picks it up on its next poll.")}
    out = [f'<h2>{e(t("Dongles"))}</h2>',
           '<p class="help">' + " ".join([
               e(t("RTL-SDR dongles plugged into this computer, and what each one listens to.")),
               e(t("The board can see a dongle and its serial; it cannot see the antenna screwed onto it, so say here which one has which antenna by choosing what it listens to; the line under each dongle shows whether anything decodes.")),
               e(t("A kind with no receiver, or with one that is down, uses its network source instead."))]) + '</p>']
    if not rx:
        out.append(f'<div class="callout"><b>{e(t("No status yet"))}</b>{e(t("The board has not completed a poll since it started; this page reloads by itself."))}</div>')
    elif not lib.get("found"):
        install = t("Install it with {command}; the board notices on its own, no restart.", command=f'<code>{e(lib.get("hint") or "")}</code>')
        out.append(f'<div class="callout error"><b>{e(t("librtlsdr is not installed"))}</b>{e(t("No dongle can be seen until it is."))} {install}</div>')
    elif not devices and not receivers:
        out.append(f'<div class="callout"><b>{e(t("No dongles found"))}</b>'
                   f'{e(t("Nothing is plugged into this computer that looks like an RTL-SDR, so every kind runs on its network source: aircraft from the public feeds, trains from the Amtrak tracker, no ships."))} '
                   f'{e(t("Plug a dongle in and it appears here within ten seconds."))}</div>')
    elif not devices:
        out.append(f'<div class="callout"><b>{e(t("No dongles plugged in"))}</b>'
                   f'{e(t("The receivers below are configured but none of their dongles is on the bus; their kinds are on the network sources until the dongles are back."))}</div>')
    if duplicates:
        relabel = t("{link}, one dongle plugged in at a time, then plug them all back in.", link=f'<a href="#labelling">{e(t("Give each its own serial"))}</a>')
        out.append('<div class="callout"><b>' + e(t("Two or more dongles report the same serial ({serials})", serials=", ".join(sorted(duplicates)))) + '</b>'
                   + e(t("The board cannot tell them apart and will not start them.")) + " " + relabel + '</div>')
    # One row per dongle seen, plus configured ones that are not plugged in now.
    rows: list[tuple[str, dict | None, dict | None]] = []
    seen = set()
    for d in devices:
        key = d.get("serial") or str(d.get("index"))
        entry = receivers.get(key) or receivers.get(str(d.get("index")))
        rows.append((key, d, entry)); seen.add(key)
        if entry:
            seen.add(entry["device"])
    for key, entry in receivers.items():
        if key not in seen:
            rows.append((key, None, entry))
    # The menu offers what the board can run; the catalog table below shows
    # the rest with its status, so the menu stays short.
    listen_kind = ("none",) + tuple(c["id"] for c in built)
    listen_labels = {"none": t("Not used"), **{c["id"]: c["label"] for c in built}}
    if rows:
        out.append('<form method="post" action="/admin/radios/receivers" id="receivers"><div class="scroll"><table class="rx dongles"><thead><tr>'
                   f'<th class="c-dongle">{e(t("Dongle"))}</th><th class="c-listen">{e(t("Listens to"))}</th><th class="c-gain">{e(t("Gain (dB)"))}</th>'
                   '<th class="c-ppm">ppm</th></tr></thead><tbody>')
    for i, (key, dev, entry) in enumerate(rows):
        listen = (entry or {}).get("listen") or "none"
        gain = (entry or {}).get("gain") or "auto"
        ppm = (entry or {}).get("ppm") or 0
        name = (entry or {}).get("name") or ""
        kind, labels = listen_kind, listen_labels
        if listen != "none" and listen not in kind:
            kind, labels = kind + (listen,), {**labels, listen: t("{kind} (not built yet)", kind=listen)}
        if dev:
            title = (f'<a href="/admin/radios/{quote(key, safe="")}" title="{e(t("Live raw data from this receiver"))}"><b>{e(key)}</b></a>'
                     if entry else f'<b>{e(key)}</b>')
            dongle = (f'{title}<small>{e(dev.get("name") or "RTL-SDR")} &middot; {e(t("USB index {index}", index=dev["index"]))}</small>'
                      + _serial_verdict(key, duplicates))
        else:
            dongle = f'<b>{e(key)}</b><small class="warn">{e(t("Not plugged in now"))}</small>'
        wants = f'<small>{e(t("Wants: {antenna}", antenna=t(entry["antenna"])))}</small>' if entry and entry.get("antenna") else ""
        listens = _field(f"dev.{i}.listen", kind, listen, labels=labels) + wants
        gain_field = _field(f"dev.{i}.gain", GAIN_CHOICES, gain)
        ppm_field = _field(f"dev.{i}.ppm", int, ppm, attrs=' min="-200" max="200"')
        # The state and what was heard get a row of their own under the dongle,
        # the full width of the table: the state word with its text, then the
        # facts side by side, then any hint on its own line.
        facts: list[str] = []
        notes: list[str] = []
        if entry:
            st = entry.get("state") or ""
            cls = {"warning": "warn", "error": "err"}.get(entry.get("hint_level") or "", "")
            state = (f'<span class="state"><span class="dot {STATE_DOTS.get(st, "")}"></span>{e(_state_word(st))}</span>'
                     f'<span class="text">{e(entry.get("state_text") or "")}</span>')
            if entry.get("packets_min") is not None and (entry["packets_min"] or listen == "adsb"):
                rate = f'<b>{entry["packets_min"]:,}</b>'
                facts.append(t("{n} messages a minute", n=rate) if listen == "adsb" else t("{n} packets a minute", n=rate))
            if entry.get("heard_day") is not None:
                facts.append(t("{n} packets in the last 24 h", n=f'<b>{entry["heard_day"]}</b>'))
            if entry.get("last_decode_epoch"):
                ago = e(_ago(entry["last_decode_epoch"], now))
                facts.append(t("Last decode {ago} ({note})", ago=ago, note=e(entry["last_note"])) if entry.get("last_note")
                             else t("Last decode {ago}", ago=ago))
            if entry.get("started_epoch"):
                since = e(_ago(entry["started_epoch"], now))
                facts.append(t("Decoder up since {since}, {n} restarts", since=since, n=entry["restarts"]) if entry.get("restarts")
                             else t("Decoder up since {since}", since=since))
            if listen == "adsb" and str(compare.get("mode", "")).startswith("radio"):
                counts = dict(radio=compare.get("radio_only", 0), feed=compare.get("feed_only", 0), both=compare.get("both", 0))
                facts.append(t("Last hour: radio only {radio}, feed only {feed}, both {both}, feed lag {lag} s", lag=compare["feed_lag_s"], **counts)
                             if compare.get("feed_lag_s") is not None
                             else t("Last hour: radio only {radio}, feed only {feed}, both {both}", **counts))
            if entry.get("state") in ("listening", "quiet", "starting"):
                facts.append(f'<a href="/admin/radios/{quote(key, safe="")}">{e(t("Watch the raw data"))}</a>')
            if entry.get("sweeping"):
                notes.append(f'<small class="warn">{e(t("Gain sweep running, now at {gain} dB.", gain=entry.get("gain_now")))}</small>')
            elif entry.get("gain_now") and str(entry.get("gain_now")) != str(gain):
                notes.append(f'<small class="warn">{e(t("Running at {gain} dB for now (unsaved, from the tune page).", gain=entry.get("gain_now")))}</small>')
            if entry.get("hint"):
                notes.append(f'<small class="{cls}">{e(entry["hint"])}</small>')
            if st == "down" and entry.get("log_tail"):
                notes.extend(f'<small>{e(l)}</small>' for l in entry["log_tail"])
        else:
            state = f'<span class="state"><span class="dot"></span>{e(t("Not used"))}</span><span class="text">{e(t("Pick what it listens to and save."))}</span>'
        sub = f'<div class="rxstate">{state}</div>'
        if facts:
            sub += '<div class="facts">' + "".join(f'<span>{f}</span>' for f in facts) + '</div>'
        sub += "".join(notes)
        out.append(f'<tr class="main"><td>{dongle}</td><td>{listens}</td><td>{gain_field}</td><td>{ppm_field}</td>'
                   f'<input type="hidden" name="dev.{i}.device" value="{e(key)}"><input type="hidden" name="dev.{i}.name" value="{e(name)}"></tr>'
                   f'<tr class="sub"><td class="gutter"></td><td colspan="3">{sub}</td></tr>')
    if rows:
        out.append(f'</tbody></table></div><button type="submit">{e(t("Save receivers"))}</button></form>')
        gain_help = e(t("auto lets the decoder set the tuner; a fixed step (the tuner has 29) helps when a strong transmitter nearby overloads it, try 40 dB or so and go down if the message rate falls."))
        ppm_help = " ".join([
            e(t("how far this dongle's crystal runs off frequency, in parts per million; the decoder tunes that much to one side to land exactly on the band.")),
            t("0 for a dongle with a temperature-compensated crystal (the NESDR SMArt v5 and the RTL-SDR Blog V3/V4 are); cheaper ones need 20 to 60, which {command} measures in a few minutes.",
              command="<code>rtl_test -p</code>")])
        out.append(f'<p class="help" style="margin-top:10px"><b>{e(t("Gain:"))}</b> {gain_help} <b>{e(t("ppm:"))}</b> {ppm_help}</p>')
    out.append(_labelling_help())
    if catalogue:
        out.append(_catalog_heading()
                   + f'<p class="help">{e(t("Everything here is digital data; nothing is voice."))} '
                   + e(t('"Built" is selectable above; a candidate has a known decoder and is a later addition.')) + '</p>')
        out.append(f'<div class="scroll"><table class="rx"><thead><tr><th class="c-band">{e(t("Band"))}</th><th>{e(t("Hears"))}</th><th class="c-antenna">{e(t("Antenna"))}</th>'
                   f'<th class="c-decoder">{e(t("Decoder"))}</th><th class="c-replaces">{e(t("Replaces"))}</th><th class="c-status">{e(t("Status"))}</th></tr></thead><tbody>')
        status_words = {"built": t("built"), "candidate": t("candidate")}
        for c in catalogue:
            st = c.get("status") or ""
            dot = {"built": "ok", "candidate": "info"}.get(st, "")
            out.append('<tr>' + "".join(f'<td>{e(str(c.get(k) or ""))}</td>' for k in ("band", "hears", "antenna", "decoder", "replaces"))
                       + f'<td><span class="state"><span class="dot {dot}"></span>{e(status_words.get(st, st))}</span></td></tr>')
        out.append('</tbody></table></div>')
        if rx.get("excluded"):
            out.append(f'<p class="note" style="margin-top:8px">{e(rx["excluded"])}</p>')
    return "\n".join(out)


def _parse_receivers(form: dict[str, list[str]]) -> list[dict]:
    """Rows of the receivers form back into config entries; "Not used" rows are dropped."""
    out = []
    i = 0
    while f"dev.{i}.device" in form:
        get = lambda k: (form.get(f"dev.{i}.{k}") or [""])[0].strip()
        device, listen = get("device"), get("listen") or "none"
        if device and listen != "none":
            try:
                ppm = int(float(get("ppm") or 0))
            except ValueError:
                raise ValueError(t("{device}: ppm must be a whole number", device=device))
            gain = get("gain") or "auto"
            from board.receivers.presets import GAIN_CHOICES
            if gain not in GAIN_CHOICES:
                raise ValueError(t("{device}: gain must be auto or one of the tuner's steps", device=device))
            out.append({"device": device, "listen": listen, "gain": gain, "ppm": ppm, "name": get("name")})
        i += 1
    return out


def _field(name: str, kind, cur, labels: dict | None = None, multi_choices: list | None = None, attrs: str = "", ui: dict | None = None) -> str:
    """One form control for a setting, by its kind.

    kind: bool (checkbox), a tuple of values (select, with `labels` for
    wording), "multi:a,b" (checkbox list), "timezone", "secret", "text",
    "int_or_none", int or float (number input).

    With `ui` (the row's SETTING_UI entry, {} for none) the settings pages'
    controls: a switch for a bool, a segmented group for 2 to 4 choices, a
    checklist of switches for multi, a slider beside the number box for a
    range, minus and plus steppers for a counted number, a No ceiling switch
    for int_or_none, a Set or Not set badge and a Remove switch for a key.
    Without `ui` (the receivers table, the tune box) the plain control."""
    e = html.escape
    rich = ui is not None
    ui = ui or {}
    fid = re.search(r' id="([^"]+)"', attrs)
    fid = fid.group(1) if fid else "f-" + name.replace(".", "-")
    if kind is bool:
        if rich:
            return f'<input type="checkbox" role="switch" class="switch" name="{name}" value="1" {"checked" if cur else ""}{attrs}>'
        return f'<input type="checkbox" name="{name}" value="1" {"checked" if cur else ""}{attrs}>'
    if isinstance(kind, str) and kind.startswith("multi:"):
        choices = multi_choices or [(o, o.replace("_", " "), "") for o in kind[6:].split(",")]
        if rich:
            return '<div class="choices" role="group">' + "".join(
                f'<label class="choice"><span><b>{e(t(lab))}</b>{e(t(h)) if h else ""}</span>'
                f'<input type="checkbox" role="switch" class="switch" name="{name}" value="{o}" {"checked" if o in (cur or []) else ""}></label>'
                for o, lab, h in choices) + '</div>'
        return '<div class="choices">' + "".join(
            f'<label class="choice"><input type="checkbox" name="{name}" value="{o}" {"checked" if o in (cur or []) else ""}>'
            f'<span><b>{e(t(lab))}</b>{"<br>" + e(t(h)) if h else ""}</span></label>'
            for o, lab, h in choices) + '</div>'
    if kind == "timezone":
        return _timezone_select(name, cur or "", attrs)
    if isinstance(kind, tuple):
        labels = labels or {}
        cur = "" if cur is None else str(cur)
        word = lambda o: t(str(labels[o])) if o in labels else str(o)      # a value with no label shows as it is (a gain step)
        if rich and 2 <= len(kind) <= 4:
            return '<div class="seg" role="radiogroup">' + "".join(
                f'<label><input type="radio" name="{name}" value="{e(str(o))}" {"checked" if cur == str(o) else ""}>'
                f'<span>{e(word(o))}</span></label>' for o in kind) + '</div>'
        opts = "".join(f'<option value="{e(str(o))}" {"selected" if cur == str(o) else ""}>{e(word(o))}</option>' for o in kind)
        return f'<select name="{name}"{attrs}>{opts}</select>'
    if kind == "secret":
        hint = e(t("Paste a new key to replace it") if cur else t("Paste the key"))
        box = f'<input type="password" name="{name}" value="" placeholder="{hint}" autocomplete="off"{attrs}>'
        if not rich:
            return box
        badge = f'<span class="badge {"ok" if cur else ""}">{e(t("Set") if cur else t("Not set"))}</span>'
        remove = (f'<label class="inline"><input type="checkbox" role="switch" class="switch" name="{name}.remove" value="1">{e(t("Remove the key"))}</label>'
                  if cur else "")
        return f'{badge}{box}{remove}'
    if kind == "text":
        return f'<input type="text" name="{name}" value="{e(str(cur or ""))}"{attrs}>'
    # Numbers: int_or_none, int, float.
    none = kind == "int_or_none"
    step = ui.get("step", 1 if (kind is int or none) else 0.1)
    unit = ui.get("unit", "")
    shown = "" if cur is None else (int(cur) if isinstance(cur, float) and cur.is_integer() else cur)
    bounds = f' min="{ui["min"]}"' if "min" in ui else ""
    bounds += f' max="{ui["max"]}"' if "max" in ui else ""
    box = f'<input type="number" name="{name}" value="{shown}" step="{step}"{bounds}{attrs}{" disabled" if none and cur is None else ""}>'
    if not rich:
        return box
    unit_html = f'<span class="unit">{e(unit)}</span>' if unit else ""
    if ui.get("control") == "stepper":
        out = (f'<div class="stepper"><button type="button" class="step" data-step="-1" data-for="{fid}" aria-label="{e(t("Less"))}">&minus;</button>'
               f'{box}<button type="button" class="step" data-step="1" data-for="{fid}" aria-label="{e(t("More"))}">+</button>{unit_html}</div>')
    elif "min" in ui and "max" in ui:
        pos = ui["min"] if cur is None else cur
        out = (f'<input type="range" class="slider" min="{ui["min"]}" max="{ui["max"]}" step="{step}" value="{pos}" data-for="{fid}" '
               f'aria-hidden="true" tabindex="-1"{" disabled" if none and cur is None else ""}>'
               f'<span class="num">{box}{unit_html}</span>')
    else:
        out = f'<span class="num">{box}{unit_html}</span>'
    if none:
        out += (f'<label class="inline"><input type="checkbox" role="switch" class="switch none" name="{name}.none" value="1" data-for="{fid}" '
                f'{"checked" if cur is None else ""}>{e(t(ui["none"]) if "none" in ui else t("None"))}</label>')
    return out


def _timezone_select(name: str, current: str, attrs: str = "") -> str:
    """A dropdown of IANA zones grouped by region, the current one selected."""
    from zoneinfo import available_timezones
    zones = sorted(z for z in available_timezones() if "/" in z and not z.startswith(("Etc/", "SystemV/", "US/", "Canada/")))
    if current and current not in zones:
        zones.append(current)
    groups: dict[str, list[str]] = {}
    for z in zones:
        groups.setdefault(z.split("/", 1)[0], []).append(z)
    out = [f'<option value="" {"selected" if not current else ""}>{html.escape(t("Device time zone"))}</option>']
    for region in sorted(groups):
        opts = "".join(f'<option value="{html.escape(z)}" {"selected" if z == current else ""}>{html.escape(z.replace("_", " "))}</option>'
                       for z in sorted(groups[region]))
        out.append(f'<optgroup label="{html.escape(region)}">{opts}</optgroup>')
    return f'<select name="{name}"{attrs}>{"".join(out)}</select>'


def _mins(seconds: float) -> str:
    s = int(round(seconds))
    if s % 60 == 0 and s >= 60:
        m = s // 60
        return t("{m} minute", m=m) if m == 1 else t("{m} minutes", m=m)
    return t("{s} seconds", s=s)


def changed_only(cfg: Config, values: dict) -> dict:
    """Only the values that differ from what the board runs on, so a page
    save writes what the person changed and nothing else into the file."""
    def same(sk, v):
        cur = cfgmod.cfg_get(cfg, *sk)
        return (bool(cur) == v) if isinstance(v, bool) else (cur == v)
    return {sk: v for sk, v in values.items() if not same(sk, v)}


class BadValue(ValueError):
    """A field the person must fix: which one, and what to do, in plain words."""
    def __init__(self, name: str, label: str, message: str):
        super().__init__(t("{label}: {message}", label=label, message=message))
        self.name, self.label, self.message = name, label, message


def _parse_settings(form: dict[str, list[str]], only: set | None = None) -> dict[tuple[str, str], object]:
    """The form's values by (section, key), validated by kind. `only` limits
    it to one page's rows (an unticked checkbox is absent from a form, so a
    page must never touch a bool it does not show). Raises BadValue."""
    values: dict[tuple[str, str], object] = {}
    for section, key, kind, label, _ in cfgmod.TUNABLES + cfgmod.SOURCE_TUNABLES:
        if only is not None and (section, key) not in only:
            continue
        name = f"{section}.{key}"
        raw = (form.get(name) or [""])[0].strip()
        ui = cfgmod.SETTING_UI.get((section, key), {})
        bad = lambda msg: BadValue(name, t(label), msg)
        if kind is bool:
            values[(section, key)] = raw == "1"
        elif isinstance(kind, str) and kind.startswith("multi:"):
            allowed = kind[6:].split(",")
            chosen = [v for v in form.get(name, []) if v in allowed]
            values[(section, key)] = [o for o in allowed if o in chosen]      # keep canonical order
        elif isinstance(kind, tuple):
            if raw not in kind:
                raise bad(t("Pick one of the choices"))
            values[(section, key)] = raw
        elif kind == "secret":
            if (form.get(f"{name}.remove") or [""])[0] == "1":
                values[(section, key)] = ""
            elif raw:                   # blank keeps the existing key
                values[(section, key)] = raw
        elif kind == "timezone":
            if raw:
                from zoneinfo import ZoneInfo
                try:
                    ZoneInfo(raw)
                except Exception:
                    raise bad(t("Unknown time zone"))
            values[(section, key)] = raw
        elif kind == "text":
            values[(section, key)] = raw
        elif kind == "int_or_none":
            if raw == "" or (form.get(f"{name}.none") or [""])[0] == "1":
                values[(section, key)] = None
            else:
                values[(section, key)] = _number(raw, int, ui, bad)
        elif kind is int:
            values[(section, key)] = _number(raw, int, ui, bad)
        else:
            values[(section, key)] = _number(raw, float, ui, bad)
    return values


def _number(raw: str, as_type, ui: dict, bad) -> int | float:
    try:
        n = float(raw)
    except ValueError:
        raise bad(t("Use a whole number") if as_type is int else t("Use a number, like 2.5"))
    if as_type is int and not n.is_integer():
        raise bad(t("Use a whole number"))
    if "min" in ui and "max" in ui and not (ui["min"] <= n <= ui["max"]):
        raise bad(t("Must be between {low} and {high}", low=_fmt(ui["min"]), high=_fmt(ui["max"], ui.get("unit", ""))))
    return int(n) if as_type is int else n


def set_keys(form: dict[str, list[str]]) -> set:
    """The (section, key) rows a /admin/set post names (its switches' own
    ".none" and ".remove" fields count for their row)."""
    out = set()
    for n in form:
        n = n.removesuffix(".none").removesuffix(".remove")
        if "." in n:
            sec, key = n.rsplit(".", 1)
            if (sec, key) in ROWS:
                out.add((sec, key))
    return out
