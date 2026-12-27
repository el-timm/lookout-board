"""The settings pages: the admin form, the receivers page and a dongle's raw
view, rendered server side with no templating library. web.py keeps the
handler and the routes; everything that builds admin HTML lives here."""

from __future__ import annotations

import html
import re
import time
from pathlib import Path
from urllib.parse import quote

from board import config as cfgmod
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
FOOT = "Changes apply on the board within a few seconds. No restart."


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
    if page_id == "advanced" and OTHER_ROWS:
        advanced = advanced + [("#", "Other")] + OTHER_ROWS
    return list(basic), list(advanced)


def page_keys(page_id: str) -> set:
    basic, advanced = page_rows(page_id)
    return {sk for sk in basic + advanced if sk[0] != "#"}


def shell(cfg: Config, page_id: str, body: str, title: str = "", wide: bool = False, foot: str = FOOT, scripts: str = "", refresh: bool = False) -> str:
    """Every admin page: the head, the header with the mark and the board's
    name, the section nav with the current page marked, the body, the footer."""
    e = html.escape
    name = cfgmod.board_name(cfg)
    current = ' aria-current="page"'               # kept outside the f-string: Python 3.11 allows no backslash in one
    nav = "\n".join(f'<a href="/admin{"/" + pid if pid else ""}"{current if pid == page_id else ""}>{icon(ic)}<span>{e(label)}</span></a>'
                    for pid, label, ic in NAV)
    nav += '\n<div class="status" id="navstatus"></div>'
    return (SHELL.replace("{{NAME}}", e(name)).replace("{{TITLE}}", e(f"{title}: {name}" if title else name))
            .replace("{{PAGE}}", e(page_id or "home")).replace("{{MARK}}", MARK).replace("{{NAV}}", nav)
            .replace("{{WIDE}}", (" wide" if wide else "") + ('" data-refresh="15' if refresh else "")).replace("{{BODY}}", body)
            .replace("{{FOOT}}", foot).replace("{{SCRIPTS}}", '<script src="/static/admin.js" defer></script>' + scripts))


def _row_html(cfg: Config, sk: tuple) -> str:
    section, key, kind, label, help_ = ROWS[sk]
    help_ = cfgmod.help_text(cfg, section, key, help_)      # rows that name the town or a distance are worked out live
    name = f"{section}.{key}"
    fid = "f-" + name.replace(".", "-")
    cur = cfgmod.cfg_get(cfg, section, key)
    ui = cfgmod.SETTING_UI.get(sk, {})
    e = html.escape
    shape = _shape(kind, ui)
    attrs = f' id="{fid}" aria-describedby="{fid}-help"'
    if ui.get("placeholder_from"):      # what a blank value means, read live: the board name shows the location's label
        attrs += f' placeholder="{e(str(cfgmod.cfg_get(cfg, *ui["placeholder_from"]) or ""))}"'
    field = _field(name, kind, cur, labels=cfgmod.SELECT_LABELS.get(sk), multi_choices=cfgmod.MULTI_CHOICES.get(sk), attrs=attrs, ui=ui)
    mark = '<span class="savedmark" aria-hidden="true">saved</span>'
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
            f'<p class="help" id="{fid}-help">{e(help_)}</p><p class="msg" id="{fid}-msg"></p></div>')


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
            flush(); card.append(f"<h2>{html.escape(sk[1])}</h2>")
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
    basic, advanced = page_rows(page_id)
    extra = extra or {}
    n_adv = sum(1 for sk in advanced if sk[0] != "#")
    out = [crumbs([("/admin", "Home")], icon_, title),
           f'<p class="intro" id="intro">{page_intro(page_id, cfg)}</p>']
    if error:
        out.append(f'<div class="banner error"><b>Not saved</b>{e(error)}</div>')
    elif saved:
        out.append('<div class="banner ok"><b>Saved</b>The board applies it within a few seconds.</div>')
    out.append(extra.get("before", ""))
    out.append(f'<form method="post" action="/admin/{pid}" class="settings" data-autosave>')
    out.append(_rows_html(cfg, basic))
    if n_adv:
        out.append(f'<details class="advanced"><summary>Advanced, {n_adv} more setting{"s" if n_adv != 1 else ""}</summary>'
                   + _rows_html(cfg, advanced) + '</details>')
    out.append('<div class="actions"><button type="submit" class="save">Save</button></div></form>')
    out.append(extra.get("after", ""))
    return shell(cfg, pid, "\n".join(out), title=title, wide=pid == "radios", refresh=extra.get("refresh", False))


def _uptime(seconds: float) -> str:
    s = int(seconds)
    d, h, m = s // 86400, s % 86400 // 3600, s % 3600 // 60
    if d:
        return f"{d} day{'s' if d != 1 else ''} {h} h"
    if h:
        return f"{h} h {m} min"
    return f"{m} min" if m else f"{s} s"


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
                     "state": st, "word": STATE_WORDS.get(st, st), "dot": STATE_DOTS.get(st, "")})
    tiles = snap.get("tiles") or []
    return {
        "online": bool(state.published) and now - state.published < 15,
        "uptime": _uptime(now - state.started),
        "name": cfgmod.board_name(cfg),
        "where": {"label": loc.label, "place": _place(cfg), "timezone": loc.timezone or "device time zone", "lat": round(loc.lat, 4), "lon": round(loc.lon, 4),
                  "airports": len(cfg.airports), "rail_lines": len(cfg.rail.lines)},
        "receivers": rows,
        "library": bool((rx.get("library") or {}).get("found", True)),
        "last": {"title": last.get("title") or "", "subtitle": last.get("subtitle") or "", "kind": last.get("kind") or "",
                 "ago": _ago(last.get("ended_epoch"), now) if last.get("ended_epoch") else (last.get("ago") or "")} if last else None,
        "tiles": len(tiles),
        "update": state.updater.status() if getattr(state, "updater", None) else None,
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
    return re.sub(r'<svg ', '<svg role="img" aria-label="QR code of the screen address" ', svg, count=1)


def page_summary(page_id: str, cfg: Config) -> str:
    """One line of current values for a section card on the home page (HTML, values in <b>)."""
    e = html.escape
    v = lambda x: f"<b>{e(str(x))}</b>"
    a, ev, b, r, w, d, src = cfg.aircraft, cfg.events, cfg.birds, cfg.rail, cfg.weather, cfg.display, cfg.sources
    on = lambda name: bool((src.get(name) or {}).get("enabled"))
    sget = lambda name, key: cfgmod.cfg_get(cfg, "sources." + name, key)
    if page_id == "screen":
        panel = {"birds_day_sky_night": "birds by day, sky by night", "sky": "sky all day", "birds": "birds all day"}[d.panel3]
        return f"{v(panel)}; {v(ev.max_tiles)} tile{'s' if ev.max_tiles != 1 else ''} at once; timer {v('on' if d.live_timer else 'off')}"
    if page_id == "aircraft":
        ceiling = f", below {v(_fmt(a.max_alt_ft, 'ft'))}" if a.max_alt_ft else ", any altitude"
        heads = f", heads-up {v(_fmt(a.heads_up_min, 'min'))}" if a.heads_up_min else ""
        return f"within {v(_fmt(a.radius_nm, 'nm'))}{ceiling}{heads}"
    if page_id == "trains":
        return (f"Amtrak {('at ' + v(r.amtrak_station) + ', ') if r.amtrak_station else ''}within {v(_fmt(r.amtrak_radius_nm, 'nm'))}"
                + (f", heads-up {v(_fmt(r.amtrak_heads_up_nm, 'nm'))}" if r.amtrak_heads_up_nm else ""))
    if page_id == "ships":
        listening = {x["listen"] for x in cfg.receivers}
        if "ais" in listening or on("ships"):
            return f"within {v(_fmt(sget('ships', 'radius_nm'), 'nm'))}, kept {v(_mins(sget('ships', 'hold_s')))}"
        return "no AIS receiver"
    if page_id == "radios":
        listening = sorted({x["listen"] for x in cfg.receivers})
        return f"{v(len(cfg.receivers))} receiver{'s' if len(cfg.receivers) != 1 else ''}: {v(', '.join(listening))}" if cfg.receivers else "no receivers"
    if page_id == "weather":
        balloons = f"; balloons within {v(_fmt(sget('sondes', 'radius_km'), 'km'))}" if on("sondes") else ""
        return f"{v('Fahrenheit and mph' if w.units == 'imperial' else 'Celsius and km/h')}; week ahead: {v(cfgmod.FORECAST_LABELS.get(w.forecast, w.forecast).split(':')[0])}{balloons}"
    if page_id == "space":
        parts = ["satellite passes"]
        if on("starlink"):
            parts.append("Starlink trains")
        if on("launches"):
            parts.append(f"launches within {v(_fmt(sget('launches', 'max_km'), 'km'))}")
        return ", ".join(parts)
    if page_id == "nature":
        feeds = [n for n in ("inaturalist", "quakes", "traffic") if on(n)]
        return f"birds within {v(_fmt(b.radius_km, 'km'))}{'' if b.api_key else ' (no key)'}; {v(len(feeds))} feed{'s' if len(feeds) != 1 else ''} on"
    if page_id == "location":
        loc = cfg.location
        place = f" ({v(loc.place)})" if getattr(loc, "place", "") else ""
        return f"{v(loc.label)}{place}, {v(loc.timezone or 'device time zone')}; {v(len(cfg.airports))} airports, {v(len(cfg.rail.lines))} rail lines"
    if page_id == "lookups":
        en = cfg.enrich
        return f"FlightAware key {v('set' if en.aeroapi_key else 'not set')}; photos kept {v(_fmt(en.photo_cache_days, 'days'))}"
    if page_id == "advanced":
        names = [sec[8:] for sec, key, *_ in cfgmod.SOURCE_TUNABLES if key == "enabled"]
        n_on = sum(1 for n in names if on(n))
        u = cfg.updates
        mode = cfgmod.UPDATE_LABELS.get(u.mode, u.mode).lower()
        updates = f"; updates {v(mode)}" + (f" every {v(_fmt(u.check_min, 'min'))}" if u.mode != "off" else "")
        return f"{v(n_on)} extra feed{'s' if n_on != 1 else ''} on, {v(len(names) - n_on)} off{updates}"
    return ""


def receivers_lines(status: dict) -> str:
    """The Radios card's lines: one per dongle with its state dot and word."""
    e = html.escape
    s = status
    if not s["receivers"]:
        return ('<div class="line">No librtlsdr, so no dongle can be seen.</div>' if not s["library"]
                else '<div class="line">No dongles: public feeds and the Amtrak tracker.</div>')
    return "".join(f'<div class="rxrow"><span class="state"><span class="dot {e(r["dot"])}"></span>{e(r["word"])}</span>'
                   f'<b>{e(r["device"])}</b> <span>{e(r["label"])}</span></div>' for r in s["receivers"])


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
        out.append(f'<div class="line">Version <b>{e(v["short"])}</b>, {e(when)}</div>')
    tone = {"failed": "err", "error": "warn", "restart_pending": "ok", "updating": "ok", "checking": ""}.get(u.get("phase"), "")
    if u.get("behind") and u.get("phase") == "idle":
        tone = "ok" if u.get("can_update") else "warn"
    out.append(f'<div class="line update {tone}">{e(u.get("text") or "")}</div>')
    if u.get("titles"):
        out.append('<ul class="changes">' + "".join(f"<li>{e(t)}</li>" for t in u["titles"]) + "</ul>")
    if u.get("install_changed"):
        out.append('<div class="line small warn">This update changes the install script; run scripts/install-pi.sh once after it.</div>')
    if u.get("checked_ago") is not None and u.get("phase") in ("idle", "failed", "error"):
        ago = u["checked_ago"]
        out.append(f'<div class="line small">Checked {"just now" if ago < 90 else f"{ago // 60} min ago" if ago < 3600 else f"{ago // 3600} h ago"}; '
                   f'{e(u.get("mode", ""))}{", every " + _fmt(u["every_min"], "min") if u.get("mode") != "off" else ""}. <a href="/admin/advanced">Change</a></div>')
    buttons = []
    if u.get("can_update") and u.get("mode") != "automatic":
        buttons.append('<button type="button" class="primary" data-update="now">Update now</button>')
    if u.get("can_check"):
        buttons.append('<button type="button" data-update="check">Check now</button>')
    if u.get("can_restart"):
        primary = 'class="primary" ' if u.get("ahead") else ""
        buttons.append(f'<button type="button" {primary}data-update="restart">Restart</button>')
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
                 if last else '<div class="line">Nothing yet since the board started.</div>')
    tiles = s["tiles"]
    now_html = f"On screen now: {tiles} tile{'s' if tiles != 1 else ''}" if tiles else "On screen now: quiet"
    qr = _qr_svg(s["kiosk_url"])
    https = ""
    if s["kiosk_https"]:
        admin_https = s["kiosk_https"].replace("/kiosk", "/admin")
        https = (f'<div class="line small">For the location feature on a phone: <a href="{e(admin_https)}/location">{e(admin_https)}</a> '
                 f'(accept the board\'s own certificate once).</div>')
    where = s["where"]
    plural = lambda n, word: f"{n} {word}{'s' if n != 1 else ''}"
    body = [f'<h1>{e(cfgmod.board_name(cfg))}</h1>', '<div class="cards status">',
            '<section class="card" id="card-board"><h2>Board</h2>',
            f'<div class="line"><span class="state" data-status="online"><span class="dot {"ok" if online else "err"}"></span>{"Online" if online else "Offline"}</span></div>',
            f'<div class="line">up <span data-status="uptime">{e(s["uptime"])}</span></div>',
            f'<div data-status="update">{update_lines(s.get("update"))}</div></section>',
            '<section class="card" id="card-screen"><h2>The screen</h2>',
            f'<div class="qrwrap"><div class="qrcell">{qr}</div><div><div class="line"><a href="{e(s["kiosk_url"])}" class="url">{e(s["kiosk_url"])}</a></div>',
            '<div class="line">Open this on the tablet, then Share, Add to Home Screen.</div>', https, '</div></div></section>',
            '<section class="card" id="card-where"><h2>Where</h2>',
            f'<div class="big">{e(where["label"])}</div>',
            f'<div class="line">{e(where["place"] + "; " if where["place"] else "")}{plural(where["airports"], "airport")}, {plural(where["rail_lines"], "rail line")}</div>',
            '<div class="line"><a href="/admin/location">Where the board is</a></div></section>',
            '<section class="card" id="card-radios"><h2>Radios</h2>',
            f'<div data-status="receivers">{receivers_lines(s)}</div>',
            '<div class="line"><a href="/admin/radios">Radios</a></div></section>',
            '<section class="card" id="card-last"><h2>Last pass</h2>',
            f'<div data-status="last">{last_html}</div>',
            f'<div class="line" data-status="tiles">{now_html}</div></section>',
            '</div>', '<h2 class="sectionhead">Settings</h2>', '<div class="cards">']
    body += [f'<a class="card" href="/admin/{pid}"><div class="title">{icon(ic)}{e(title)}</div><div class="line">{page_summary(pid, cfg)}</div></a>'
             for pid, title, ic, *_ in cfgmod.ADMIN_PAGES]
    body.append("</div>")
    return shell(cfg, "", "\n".join(body), title="Settings")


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
    if page_id == "screen":
        panel = {"birds_day_sky_night": "birds by day and the sky by night", "sky": "the sky all day", "birds": "birds all day"}[d.panel3]
        idle = [lab.lower() for val, lab, _ in cfgmod.IDLE_CHOICES if val in d.idle]
        between = ("nothing but the strip and the next-up column" if not idle else
                   ", ".join(idle[:-1]) + (" and " if len(idle) > 1 else "") + idle[-1])
        return (f"The clock, weather and sky strip is always on; its third panel shows {v(panel)}. "
                f"Between passes the screen shows {v(between)}. Up to {v(ev.max_tiles)} tile{'s' if ev.max_tiles != 1 else ''} side by side"
                f"{'; a single tile leaves room for the next-up column' if ev.max_tiles == 1 else ''}. "
                f"Live tiles {v('count' if d.live_timer else 'do not count')} the seconds to closest approach"
                f"{'; Santa flies on Christmas Eve' if d.santa else ''}.")
    if page_id == "aircraft":
        ceiling = f" and below {v(_fmt(a.max_alt_ft, 'ft'))}" if a.max_alt_ft else " at any altitude"
        heads = (f" One lined up on the location gets its tile up to {v(_mins(a.heads_up_min * 60))} early, with a countdown."
                 if a.heads_up_min else " No early warning for arrivals.")
        mil = (f" Military aircraft within {v(_fmt(a.military_radius_nm, 'nm'))} get a tile at any altitude and go first."
               if a.military_radius_nm else "")
        return (f"An aircraft gets a tile while it is within {v(_fmt(a.radius_nm, 'nm'))}{ceiling}.{heads}{mil} "
                f"The tile stays {v(_mins(ev.linger_s))} after it leaves, and the same aircraft cannot start another for {v(_mins(ev.cooldown_s))}.")
    if page_id == "trains":
        station = f" The next train due at {v(r.amtrak_station)} is listed in Next up." if r.amtrak_station else " No station is set, so Next up lists no trains."
        heads = f" One approaching within {v(_fmt(r.amtrak_heads_up_nm, 'nm'))} gets its tile early, with a countdown." if r.amtrak_heads_up_nm else ""
        return (f"An Amtrak train gets a tile within {v(_fmt(r.amtrak_radius_nm, 'nm'))} of the location.{heads}{station} "
                f"A train's tile stays {v(_mins(ev.train_hold_s))} after it was last seen. Freight trains are heard on the end-of-train radio "
                f"when a dongle listens for it, at {v(_fmt(r.eot_near_db, 'dB'))} over the noise.")
    if page_id == "ships":
        listening = {x["listen"] for x in cfg.receivers}
        if "ais" in listening or on("ships"):
            return (f"A boat heard on AIS within {v(_fmt(sget('ships', 'radius_nm'), 'nm'))} of the location gets a tile with its name, type, speed and course, "
                    f"kept {v(_mins(sget('ships', 'hold_s')))} after its last report. AIS is line of sight at 162 MHz, so a lake or harbour a few miles off can be in range.")
        return ("No dongle listens for AIS yet, so there are no ships. Give a dongle the Ships job on the Radios page (it wants a VHF antenna) "
                "and the boats it hears appear here.")
    if page_id == "radios":
        listening = sorted({x["listen"] for x in cfg.receivers})
        return (f"{v(len(cfg.receivers))} receiver{'s' if len(cfg.receivers) != 1 else ''} configured, listening for {v(', '.join(listening))}. "
                "Each dongle hears one band; the table says what, and the catalogue below what else a dongle could do."
                if cfg.receivers else "No receivers configured: the board runs on the public feeds and the Amtrak tracker. Plug a dongle in and it appears below.")
    if page_id == "weather":
        units = "Fahrenheit and mph" if w.units == "imperial" else "Celsius and km/h"
        balloons = (f" Weather balloons reported to SondeHub within {v(_fmt(sget('sondes', 'radius_km'), 'km'))} are watched, with a tile inside "
                    f"{v(_fmt(sget('sondes', 'near_km'), 'km'))}." if on("sondes") else " The weather balloon feed is off (Advanced).")
        return (f"Temperatures and winds in {v(units)}. The week ahead comes from {v(cfgmod.FORECAST_LABELS.get(w.forecast, w.forecast))}; "
                f"the forecast is fetched every {v(_mins(w.refresh_s))}.{balloons}")
    if page_id == "space":
        parts = ["The Space Station and other bright satellites get a tile for their visible passes, worked out here from Celestrak's orbits"]
        if on("starlink"):
            parts.append(f"a Starlink batch launched within {v(_fmt(sget('starlink', 'max_age_days'), 'days'))} is listed as a train of lights while it is one")
        if on("launches"):
            parts.append(f"rocket launches from pads within {v(_fmt(sget('launches', 'max_km'), 'km'))} go into Next up, "
                         f"up to {v(_fmt(sget('launches', 'horizon_days'), 'days'))} ahead")
        return "; ".join(parts) + ". Sunrise, sunset, the Moon, the planets and tonight's sky events are always on."
    if page_id == "nature":
        parts = [f"bird reports within {v(_fmt(b.radius_km, 'km'))}" + ("" if b.api_key else " (no eBird key yet)")]
        if on("inaturalist"):
            parts.append(f"iNaturalist sightings within {v(_fmt(sget('inaturalist', 'radius_km'), 'km'))}")
        happening = []
        if on("quakes"):
            happening.append(f"earthquakes of magnitude {v(_fmt(sget('quakes', 'min_mag')))} or more within {v(_fmt(sget('quakes', 'radius_km'), 'km'))}")
        if on("traffic"):
            happening.append(f"traffic incidents within {v(_fmt(sget('traffic', 'radius_mi'), 'mi'))}" + ("" if sget("traffic", "api_key") else " (no key yet)"))
        text = "The board watches " + ", ".join(parts) + "."
        if happening:
            text += " Nearby happenings: " + " and ".join(happening) + "."
        return text
    if page_id == "location":
        loc = cfg.location
        place = f" in {v(loc.place)}" if getattr(loc, "place", "") else ""
        return (f"The board is at {v(loc.label)}{place} ({loc.lat:.4f}, {loc.lon:.4f}), on {v(loc.timezone or 'the device time zone')}, "
                f"with {v(len(cfg.airports))} airport{'s' if len(cfg.airports) != 1 else ''} and {v(len(cfg.rail.lines))} rail line{'s' if len(cfg.rail.lines) != 1 else ''} around it.")
    if page_id == "lookups":
        en = cfg.enrich
        key = "A FlightAware key is set for routes the free database does not know" if en.aeroapi_key else "No FlightAware key: routes come from the free database only"
        return f"{key}. Photos are kept {v(_fmt(en.photo_cache_days, 'days'))} after their last use. A looked-up route must end within {v(_fmt(en.route_sanity_nm, 'nm'))}."
    if page_id == "advanced":
        names = {sec[8:]: label for sec, key, kind, label, _ in cfgmod.SOURCE_TUNABLES if key == "enabled"}
        on_ = [label for n, label in names.items() if on(n)]
        off = [label for n, label in names.items() if not on(n)]
        return (f"Extra feeds on: {v(', '.join(on_) or 'none')}. Off: {v(', '.join(off) or 'none')}. "
                f"The settings file is <code>{e(str(cfg.path))}</code>.")
    return e(blurb_of(page_id))


MOVE_FORM = """<section class="card" id="move-card"><h2>Move the board</h2>
{{MOVED}}
<form method="post" action="/admin/move" id="move" data-tls-port="{{TLS_PORT}}">
  <div class="control"><input type="text" name="address" id="address" placeholder="Street address, or a town, or lat, lon" aria-label="Address"></div>
  <div class="actions"><button type="submit" class="primary" id="move-go">Move the board here</button><button type="button" id="here">Use this device's location</button></div>
</form>
<p class="note" id="here-note" role="status"></p>
<p class="help">Geocodes the address, then finds the airports and runways, rail lines and time zone around it and applies them live. Runway crossings you set by hand are kept for airports that remain. Set the Amtrak station under Trains if there is one.
"Use this device's location" asks the phone or computer you are holding for its position, unless an address is typed above, which always wins. Coordinates are kept exactly on the board; only a point rounded to about 100 m is sent out, for the place name.</p>
</section>"""
SIMULATIONS = [
    ("aircraft", "Aircraft on the approach", "Puts a Southwest 737 on the approach for 45 seconds: a tile with the countdown, the route and the photo."),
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
            label, text = SOURCE_SIMULATIONS.get(name, (name, f"A fake detection from the {name} feed."))
            items.append((name, label, text))
    rows = "".join(f'<div class="test"><button type="button" data-simulate="{e(name)}">{e(label)}</button><span>{e(text)}</span></div>'
                   for name, label, text in items)
    return ('<section class="card"><h2>Test the screen</h2><p class="help">Each button puts a fake pass on the board for a minute or so, '
            'to see the layout while the sky is quiet. Watch the screen, or <a href="/kiosk">open it here</a>.</p>' + rows + '</section>')


def _location_section(cfg: Config) -> str:
    """The airports and rail lines the move found, read only, with how far."""
    from board.geo import bearing_deg, compass, haversine_nm
    e = html.escape
    loc = cfg.location
    kinds = {"large_airport": "large airport", "medium_airport": "airport", "small_airport": "small airport", "heliport": "heliport"}
    rows = []
    for ap in cfg.airports:
        nm = haversine_nm(loc.lat, loc.lon, ap.lat, ap.lon)
        way = compass(bearing_deg(loc.lat, loc.lon, ap.lat, ap.lon))
        runways = ""
        if ap.arrival_runways or ap.departure_runways:
            runways = f'<small>Arrivals over the location on {e(ap.arrival_runways or "none")}, departures on {e(ap.departure_runways or "none")}.</small>'
        rows.append(f'<div class="found"><b>{e(ap.label)}</b><span>{e(ap.name or ap.icao)}, {e(kinds.get(ap.kind, ap.kind))}, {nm:.1f} nm {e(way)}</span>{runways}</div>')
    airports = "".join(rows) or '<p class="help">No airports found within 15 nm.</p>'
    rows = []
    for line in cfg.rail.lines:
        m = line.get("nearest_m")
        dist = f", {m / 1609.344:.1f} mi away" if m else ""
        note = f'<small>{e(line["note"])}</small>' if line.get("note") else ""
        rows.append(f'<div class="found"><b>{e(line.get("name") or "Rail line")}</b><span>{e(line.get("operator") or "")}{dist}</span>{note}</div>')
    lines = "".join(rows) or '<p class="help">No rail lines found within 5 km.</p>'
    return (f'<section class="card"><h2>Airports found</h2><p class="help">Within 15 nm (heliports within 6 nm), nearest first. Detection does not use these; the tile wording does.</p>{airports}</section>'
            f'<section class="card"><h2>Rail lines found</h2><p class="help">Within 5 km, nearest first, from OpenStreetMap.</p>{lines}</section>')


def page_extra(cfg: Config, page_id: str, moved: str = "", rx: dict | None = None, saved: bool = False, sources=None) -> dict:
    """Page-specific HTML around the settings rows: the move form and the
    airports and rail lines on the location page, the keys card on lookups,
    the dongle table and the catalogue on radios, the test buttons and the
    file notes on advanced."""
    e = html.escape
    if page_id == "location":
        moved_html = f'<div class="banner{" error" if moved.startswith("Move failed") else " ok"}">{e(moved)}</div>' if moved else ""
        return {"before": MOVE_FORM.replace("{{MOVED}}", moved_html).replace("{{TLS_PORT}}", str(cfg.display.web_tls_port or 0)),
                "after": main_airport_form(cfg) + _location_section(cfg)}
    if page_id == "lookups":
        keys = []
        for sk, (sec, key, kind, label, _) in ROWS.items():
            if kind != "secret":
                continue
            page = next((pid for pid, *_, basic, advanced in cfgmod.ADMIN_PAGES if sk in basic + advanced), "advanced")
            is_set = bool(cfgmod.cfg_get(cfg, sec, key))
            keys.append(f'<div class="row keyrow"><span class="k">{e(label)}</span>'
                        f'<span class="state"><span class="dot {"ok" if is_set else ""}"></span>{"Set" if is_set else "Not set"}</span>'
                        f'<a href="/admin/{page}">{e(PAGES[page][1])}</a></div>')
        return {"after": '<section class="card"><h2>Keys</h2><p class="help">Every key the board can use, and the page it lives on.</p>' + "".join(keys) + "</section>"}
    if page_id == "radios":
        body = _receivers_section(cfg, rx or {}, saved)
        # The dongle table and its notes come first; the catalogue of bands after the ship settings.
        cut = body.find("<h2>What a dongle can listen to</h2>")
        before, after = (body, "") if cut < 0 else (body[:cut], body[cut:])
        return {"before": f'<div class="card rxcard">{before}</div>', "after": f'<div class="card rxcard">{after}</div>' if after else "",
                "refresh": True}
    if page_id == "advanced":
        return {"before": _test_section(sources),
                "after": (f'<section class="card"><h2>The settings file</h2><p class="help">Everything here is saved to <code>{e(str(cfg.path))}</code>, '
                          'with its comments kept, and the running board picks a change up on its next poll. Ports, panel geometry, '
                          'the aircraft data source, airports and rail lines are edited in that file by hand and need a restart.</p>'
                          '<p class="help">The engineering view at <a href="/">/</a> shows the LED frame, the nearest aircraft and the active events.</p></section>')}
    return {}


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
    return ('<section class="card"><h2>Main airport</h2>'
            '<p class="help">The airport the board treats as home: Next up lists its arrivals, the landing direction is judged from its traffic, '
            'and a looked-up route must touch it. The others still get their departures and arrivals named.</p>'
            f'<form method="post" action="/admin/location/main-airport" class="inline"><select name="icao">{opts}</select> '
            '<button type="submit">Make this the main airport</button></form></section>')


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


def blurb_of(page_id: str) -> str:
    return PAGES[page_id][3] if page_id in PAGES else ""


RAW_HEADERS = {"adsb": "time      type        hex     reg       callsign     alt   kt  trk        lat         lon     vr   sqk",
               "eot": "time      link  unit      brake pipe  battery     rear      light  arm      msg  fec",
               "ais": "time      ch  type                   mmsi       what the message says"}
TUNE_SECTION = """<div class="tune" style="border:1px solid #333;border-radius:4px;padding:12px 14px;margin:0 0 14px;background:#161616">
<div style="display:flex;gap:28px;flex-wrap:wrap;align-items:flex-end">
  <div><div style="color:#777;font-size:12px;text-transform:uppercase;letter-spacing:.06em">Gain (dB)</div>{{GAIN_FIELD}}</div>
  <div id="tunefigs" style="display:flex;gap:22px;flex-wrap:wrap;font-size:13px;color:#aaa"></div>
</div>
<div style="margin-top:10px;font-size:13px;color:#999">
  <button type="button" id="sweep" style="margin:0 10px 0 0;padding:5px 12px">Find the best gain</button>
  <span id="sweepnote">Steps through 28 to 49.6 dB, about 75 seconds each (ten minutes in all), then saves the gain that heard the most messages.
  A gain change restarts the decoder, so give any setting a minute before judging it.</span>
</div>
<div id="sweeptable" style="margin-top:8px"></div>
</div>
<script>
(function () {
  var dev = '{{DEVICE}}', sel = document.getElementById('tunegain'), figs = document.getElementById('tunefigs');
  var btn = document.getElementById('sweep'), note = document.getElementById('sweepnote'), tbl = document.getElementById('sweeptable');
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
        html += fig('messages / min', s.messages_min) + fig('aircraft heard', s.aircraft) + fig('with position', s.aircraft_pos)
             + fig('noise floor', s.noise_db == null ? null : s.noise_db + ' dB') + fig('mean signal', s.signal_db == null ? null : s.signal_db + ' dB')
             + fig('strongest', s.peak_db == null ? null : s.peak_db + ' dB');
      } else {
        html += fig('packets / min', s.packets_min);
      }
      html += fig('state', s.state) + fig('gain in force', s.gain + (s.gain_saved && s.gain_saved !== s.gain ? ' (saved: ' + s.gain_saved + ')' : ''));
      figs.innerHTML = html;
      if (document.activeElement !== sel && s.gain) sel.value = String(s.gain);
      var sw = s.sweep;
      if (sw && !sw.done) {
        btn.textContent = 'Stop the sweep';
        note.textContent = 'Sweeping: step ' + (sw.i + 1) + ' of ' + sw.gains.length + ' at ' + sw.gains[sw.i] + ' dB.';
      } else {
        btn.textContent = 'Find the best gain';
        if (sw && sw.done) note.textContent = 'Done: ' + sw.best + ' dB heard the most and is saved.';
      }
      if (sw && sw.results.length) {
        var rows = sw.results.map(function (x) { return '<tr' + (sw.done && x.gain === sw.best ? ' style="color:#28dc50"' : '') + '><td>' + x.gain + ' dB</td><td>' + x.messages_min + '</td><td>' + x.aircraft + '</td><td>' + (x.noise_db == null ? '' : x.noise_db) + '</td><td>' + (x.signal_db == null ? '' : x.signal_db) + '</td></tr>'; });
        tbl.innerHTML = '<table class="rx" style="width:auto"><thead><tr><th>Gain</th><th>Messages / min</th><th>Aircraft</th><th>Noise dB</th><th>Signal dB</th></tr></thead><tbody>' + rows.join('') + '</tbody></table>';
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
<div style="margin:10px 0 6px;color:#777;font-size:13px"><span id="rawstate">connecting</span> &middot; <span id="rawcount">0</span> lines &middot;
<label style="color:#999"><input type="checkbox" id="follow" checked> stay at the top (newest first)</label> &middot; <a href="#" id="clear">clear</a></div>
<pre id="rawhead" style="background:#000;border:1px solid #333;border-bottom:0;border-radius:4px 4px 0 0;padding:8px 12px 4px;font-size:12px;line-height:1.4;color:#777;white-space:pre;margin:0">{{HEADER}}</pre>
<pre id="raw" style="background:#000;border:1px solid #333;border-radius:0 0 4px 4px;padding:6px 12px 10px;height:66vh;overflow:auto;font-size:12px;line-height:1.4;color:#ccd;white-space:pre;margin:0"></pre>
<script>
(function () {
  var pre = document.getElementById('raw'), st = document.getElementById('rawstate'), n = document.getElementById('rawcount');
  var follow = document.getElementById('follow'), count = 0, since = 0, es, kind = '{{KIND}}';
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
    es.onopen = function () { st.textContent = 'live'; };
    es.onerror = function () { st.textContent = 'reconnecting'; };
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
RAW_WHAT = {
    "adsb": "One line per decoded Mode S message, laid out from readsb's BaseStation output. Type: 1 identity (the callsign), 3 airborne position, "
            "4 velocity, 5 altitude with squawk, 6 squawk, 7 altitude only, 8 all-call reply (just the address). Hex is the aircraft's ICAO address, "
            "the name the board files it under. Reg is what it is registered as: for a US civil aircraft worked out from the address itself "
            "(the FAA assigns them by formula), for military and foreign ones from readsb's database once it has seen the aircraft. "
            "The callsign only arrives in type 1 messages. Altitude in feet, "
            "speed in knots, track in degrees, vertical rate in feet a minute. Hundreds a second near a busy airport.",
    "eot": "One line per end-of-train packet that passed its check code, from traintap's packet log. Link: EOT is the device on the last car "
           "talking to the locomotive, DPU a mid-train locomotive on the next channel. Unit is the device's own address, the same for a given "
           "device every trip. Brake pipe is the air pressure at the rear in psi (about 90 is charged and ready; a drop means a brake application). "
           "Battery is the device's condition and charge. Rear says whether the last car is moving; light whether the red marker is lit. "
           "Arm is Normal, Arming or Armed (emergency braking from the rear enabled). Msg is the 3-bit message type, fec how many bits the "
           "check code had to repair. Between packets the console's PASS line sums up a train once it has gone. Silence between trains is normal.",
    "ais": "AIS-catcher's output, one NMEA sentence (!AIVDM) per message as the boat sent it; the page decodes the type, the MMSI and the position or name from its 6-bit payload. Boats send position reports (types 1, 2, 3, 18) every few seconds and their name (types 5, 24) every six minutes. A lone message of an odd type, an empty payload, or an MMSI that is not nine digits is almost always noise that happened to pass the checksum, and is marked as such. Silence is normal unless a boat with AIS is in range.",
}


def _raw_page(cfg: Config, device: str, row: dict | None) -> str:
    e = html.escape
    if row is None:
        intro = f"No receiver is configured on dongle {e(device)}."
        what = ""
    else:
        intro = (f'<b>{e(device)}</b> listens for <b>{e(row.get("label") or row.get("listen") or "")}</b> with {e(row.get("decoder") or "its decoder")}: '
                 f'{e(STATE_WORDS.get(row.get("state") or "", row.get("state") or ""))}. {e(row.get("state_text") or "")}')
        what = RAW_WHAT.get(row.get("listen") or "", "")
    kind = (row or {}).get("listen") or ""
    tune = ""
    if row is not None:
        from board.receivers.presets import GAIN_CHOICES
        gain_field = _field("gain", GAIN_CHOICES, row.get("gain_now") or "auto", attrs=' id="tunegain"')
        tune = TUNE_SECTION.replace("{{GAIN_FIELD}}", gain_field).replace("{{DEVICE}}", quote(device, safe=""))
        if kind != "adsb":
            tune = tune.replace('<button type="button" id="sweep" style="margin:0 10px 0 0;padding:5px 12px">Find the best gain</button>', "") \
                       .replace("Steps through 28 to 49.6 dB, about 75 seconds each (ten minutes in all), then saves the gain that heard the most messages.",
                                "A sweep needs a steady signal to count, which only ADS-B has; for this band set the gain by hand.")
    body = (RAW_PAGE_BODY.replace("{{INTRO}}", intro).replace("{{TUNE}}", tune).replace("{{WHAT}}", e(what)).replace("{{DEVICE}}", quote(device, safe=""))
            .replace("{{KIND}}", e(kind)).replace("{{HEADER}}", e(RAW_HEADERS.get(kind, "time      line"))))
    body = crumbs([("/admin", "Home"), ("/admin/radios", "Radios")], PAGES["radios"][2], f"Receiver {device}") + body
    # No auto-reload on this page: the stream keeps it current.
    return shell(cfg, "radios", body, title=f"Receiver {device}", wide=True, foot="")


DEFAULT_SERIALS = ("00000000", "00000001", "")
STATE_DOTS = {"listening": "ok", "quiet": "info", "starting": "warn", "absent": "warn", "duplicate": "warn", "down": "warn",
              "missing_decoder": "err", "no_library": "err", "unsupported": "", "stopped": ""}
STATE_WORDS = {"listening": "Listening", "quiet": "Quiet", "starting": "Starting", "absent": "Not plugged in", "duplicate": "Duplicate serial",
               "down": "Down", "missing_decoder": "Decoder not installed", "no_library": "No librtlsdr", "unsupported": "Not built yet", "stopped": "Stopped"}
LABELLING_HELP = '<details class="plain" id="labelling"><summary>Giving a dongle its own serial</summary><p>The board, readsb and AIS-catcher all pick a dongle by its USB serial. Some dongles (the Nooelec NESDR SMArt v5 among them) come with a unique serial from the factory and need nothing. Many others all say <code>00000001</code>, and two of those plugged in together cannot be told apart. The fix is a one-time write to the dongle\'s own EEPROM, which the board never does by itself. With exactly one dongle plugged in, from the project directory:</p><pre>scripts/label-dongles.sh            # writes the next free label, LKOUT001, LKOUT002, ...\nscripts/label-dongles.sh TRAIN01    # or a label of your choice, up to 8 letters and digits</pre><p>It backs up the EEPROM to <code>.cache/eeprom/</code>, asks before writing, and tells you to unplug and replug. Repeat for each dongle that needs it, put a sticker with the label on the case, then plug them all in and pick their jobs above.</p></details>'


def _ago(epoch, now) -> str:
    if not epoch:
        return ""
    s = int(now - epoch)
    return "just now" if s < 15 else f"{s} s ago" if s < 90 else f"{s // 60} min ago" if s < 5400 else f"{s // 3600} h ago"


def _serial_verdict(serial: str, duplicates: set) -> str:
    """One line under a dongle's serial: can the board rely on it?"""
    if serial in duplicates:
        return ('<small class="warn">Shared with another dongle plugged in now; the board cannot tell them apart. '
                '<a href="#labelling">Give it its own serial</a>.</small>')
    if serial in DEFAULT_SERIALS:
        return ('<small class="warn">The factory default many dongles share. Fine on its own; a second dongle with the same one '
                'cannot be told apart. <a href="#labelling">Give it its own serial</a> before adding another.</small>')
    return ""                      # a unique serial needs no comment


def _receivers_section(cfg: Config, rx: dict, saved: bool) -> str:
    """The receivers page body: the state callouts, the dongle table with a
    control per column from _field(), how to give a dongle its own serial,
    and the catalogue of what a dongle could listen to."""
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
                                          "state_text": "Saved; the board picks it up on its next poll."}
    out = ['<h2>Dongles</h2>',
           '<p class="help">RTL-SDR dongles plugged into this computer, and what each one listens to. '
           'The board can see a dongle and its serial; it cannot see the antenna screwed onto it, so say here which one '
           'has which antenna by choosing what it listens to; the line under each dongle shows whether anything decodes. '
           'A kind with no receiver, or with one that is down, uses its network source instead.</p>']
    if not rx:
        out.append('<div class="callout"><b>No status yet</b>The board has not completed a poll since it started; this page reloads by itself.</div>')
    elif not lib.get("found"):
        out.append(f'<div class="callout error"><b>librtlsdr is not installed</b>No dongle can be seen until it is. '
                   f'Install it with <code>{e(lib.get("hint") or "")}</code>; the board notices on its own, no restart.</div>')
    elif not devices and not receivers:
        out.append('<div class="callout"><b>No dongles found</b>Nothing is plugged into this computer that looks like an RTL-SDR, '
                   'so every kind runs on its network source: aircraft from the public feeds, trains from the Amtrak tracker, no ships. '
                   'Plug a dongle in and it appears here within ten seconds.</div>')
    elif not devices:
        out.append('<div class="callout"><b>No dongles plugged in</b>The receivers below are configured but none of their dongles is on the bus; '
                   'their kinds are on the network sources until the dongles are back.</div>')
    if duplicates:
        out.append(f'<div class="callout"><b>Two or more dongles report the same serial ({e(", ".join(sorted(duplicates)))})</b>'
                   f'The board cannot tell them apart and will not start them. <a href="#labelling">Give each its own serial</a>, '
                   f'one dongle plugged in at a time, then plug them all back in.</div>')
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
    # The menu offers what the board can run; the catalogue table below shows
    # the rest with its status, so the menu stays short.
    listen_kind = ("none",) + tuple(c["id"] for c in built)
    listen_labels = {"none": "Not used", **{c["id"]: c["label"] for c in built}}
    if rows:
        out.append('<form method="post" action="/admin/radios/receivers" id="receivers"><div class="scroll"><table class="rx dongles"><thead><tr>'
                   '<th class="c-dongle">Dongle</th><th class="c-listen">Listens to</th><th class="c-gain">Gain (dB)</th>'
                   '<th class="c-ppm">ppm</th></tr></thead><tbody>')
    for i, (key, dev, entry) in enumerate(rows):
        listen = (entry or {}).get("listen") or "none"
        gain = (entry or {}).get("gain") or "auto"
        ppm = (entry or {}).get("ppm") or 0
        name = (entry or {}).get("name") or ""
        kind, labels = listen_kind, listen_labels
        if listen != "none" and listen not in kind:
            kind, labels = kind + (listen,), {**labels, listen: f"{listen} (not built yet)"}
        if dev:
            title = (f'<a href="/admin/radios/{quote(key, safe="")}" title="Live raw data from this receiver"><b>{e(key)}</b></a>'
                     if entry else f'<b>{e(key)}</b>')
            dongle = (f'{title}<small>{e(dev.get("name") or "RTL-SDR")} &middot; USB index {dev["index"]}</small>'
                      + _serial_verdict(key, duplicates))
        else:
            dongle = f'<b>{e(key)}</b><small class="warn">Not plugged in now</small>'
        wants = f'<small>Wants: {e(entry["antenna"])}</small>' if entry and entry.get("antenna") else ""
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
            state = (f'<span class="state"><span class="dot {STATE_DOTS.get(st, "")}"></span>{e(STATE_WORDS.get(st, st))}</span>'
                     f'<span class="text">{e(entry.get("state_text") or "")}</span>')
            if entry.get("packets_min") is not None and (entry["packets_min"] or listen == "adsb"):
                facts.append(f'<b>{entry["packets_min"]:,}</b> {"messages" if listen == "adsb" else "packets"} a minute')
            if entry.get("heard_day") is not None:
                facts.append(f'<b>{entry["heard_day"]}</b> packets in the last 24 h')
            if entry.get("last_decode_epoch"):
                note = f' ({e(entry["last_note"])})' if entry.get("last_note") else ""
                facts.append(f'Last decode {e(_ago(entry["last_decode_epoch"], now))}{note}')
            if entry.get("started_epoch"):
                restarts = f', {entry["restarts"]} restarts' if entry.get("restarts") else ""
                facts.append(f'Decoder up since {e(_ago(entry["started_epoch"], now))}{restarts}')
            if listen == "adsb" and str(compare.get("mode", "")).startswith("radio"):
                lag = f', feed lag {compare["feed_lag_s"]} s' if compare.get("feed_lag_s") is not None else ""
                facts.append(f'Last hour: radio only {compare.get("radio_only", 0)}, feed only {compare.get("feed_only", 0)}, '
                             f'both {compare.get("both", 0)}{lag}')
            if entry.get("state") in ("listening", "quiet", "starting"):
                facts.append(f'<a href="/admin/radios/{quote(key, safe="")}">Watch the raw data</a>')
            if entry.get("sweeping"):
                notes.append(f'<small class="warn">Gain sweep running, now at {e(str(entry.get("gain_now")))} dB.</small>')
            elif entry.get("gain_now") and str(entry.get("gain_now")) != str(gain):
                notes.append(f'<small class="warn">Running at {e(str(entry.get("gain_now")))} dB for now (unsaved, from the tune page).</small>')
            if entry.get("hint"):
                notes.append(f'<small class="{cls}">{e(entry["hint"])}</small>')
            if st == "down" and entry.get("log_tail"):
                notes.extend(f'<small>{e(l)}</small>' for l in entry["log_tail"])
        else:
            state = '<span class="state"><span class="dot"></span>Not used</span><span class="text">Pick what it listens to and save.</span>'
        sub = f'<div class="rxstate">{state}</div>'
        if facts:
            sub += '<div class="facts">' + "".join(f'<span>{f}</span>' for f in facts) + '</div>'
        sub += "".join(notes)
        out.append(f'<tr class="main"><td>{dongle}</td><td>{listens}</td><td>{gain_field}</td><td>{ppm_field}</td>'
                   f'<input type="hidden" name="dev.{i}.device" value="{e(key)}"><input type="hidden" name="dev.{i}.name" value="{e(name)}"></tr>'
                   f'<tr class="sub"><td class="gutter"></td><td colspan="3">{sub}</td></tr>')
    if rows:
        out.append('</tbody></table></div><button type="submit">Save receivers</button></form>')
        out.append('<p class="help" style="margin-top:10px"><b>Gain:</b> auto lets the decoder set the tuner; a fixed step '
                   '(the tuner has 29) helps when a strong transmitter nearby overloads it, try 40 dB or so and go down if '
                   'the message rate falls. <b>ppm:</b> how far this dongle\'s crystal runs off frequency, in parts per million; '
                   'the decoder tunes that much to one side to land exactly on the band. 0 for a dongle with a temperature-'
                   'compensated crystal (the NESDR SMArt v5 and the RTL-SDR Blog V3/V4 are); cheaper ones need 20 to 60, '
                   'which <code>rtl_test -p</code> measures in a few minutes.</p>')
    out.append(LABELLING_HELP)
    if catalogue:
        out.append('<h2>What a dongle can listen to</h2>'
                   '<p class="help">Everything here is digital data; nothing is voice. "Built" is selectable above; '
                   'a candidate has a known decoder and is a later addition.</p>')
        out.append('<div class="scroll"><table class="rx"><thead><tr><th class="c-band">Band</th><th>Hears</th><th class="c-antenna">Antenna</th>'
                   '<th class="c-decoder">Decoder</th><th class="c-replaces">Replaces</th><th class="c-status">Status</th></tr></thead><tbody>')
        for c in catalogue:
            st = c.get("status") or ""
            dot = {"built": "ok", "candidate": "info"}.get(st, "")
            out.append('<tr>' + "".join(f'<td>{e(str(c.get(k) or ""))}</td>' for k in ("band", "hears", "antenna", "decoder", "replaces"))
                       + f'<td><span class="state"><span class="dot {dot}"></span>{e(st)}</span></td></tr>')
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
                raise ValueError(f"{device}: ppm must be a whole number")
            gain = get("gain") or "auto"
            from board.receivers.presets import GAIN_CHOICES
            if gain not in GAIN_CHOICES:
                raise ValueError(f"{device}: gain must be auto or one of the tuner's steps")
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
                f'<label class="choice"><span><b>{e(lab)}</b>{e(h) if h else ""}</span>'
                f'<input type="checkbox" role="switch" class="switch" name="{name}" value="{o}" {"checked" if o in (cur or []) else ""}></label>'
                for o, lab, h in choices) + '</div>'
        return '<div class="choices">' + "".join(
            f'<label class="choice"><input type="checkbox" name="{name}" value="{o}" {"checked" if o in (cur or []) else ""}>'
            f'<span><b>{e(lab)}</b>{"<br>" + e(h) if h else ""}</span></label>'
            for o, lab, h in choices) + '</div>'
    if kind == "timezone":
        return _timezone_select(name, cur or "", attrs)
    if isinstance(kind, tuple):
        labels = labels or {}
        cur = "" if cur is None else str(cur)
        if rich and 2 <= len(kind) <= 4:
            return '<div class="seg" role="radiogroup">' + "".join(
                f'<label><input type="radio" name="{name}" value="{e(str(o))}" {"checked" if cur == str(o) else ""}>'
                f'<span>{e(str(labels.get(o, o)))}</span></label>' for o in kind) + '</div>'
        opts = "".join(f'<option value="{e(str(o))}" {"selected" if cur == str(o) else ""}>{e(str(labels.get(o, o)))}</option>' for o in kind)
        return f'<select name="{name}"{attrs}>{opts}</select>'
    if kind == "secret":
        box = f'<input type="password" name="{name}" value="" placeholder="{"Paste a new key to replace it" if cur else "Paste the key"}" autocomplete="off"{attrs}>'
        if not rich:
            return box
        badge = f'<span class="badge {"ok" if cur else ""}">{"Set" if cur else "Not set"}</span>'
        remove = (f'<label class="inline"><input type="checkbox" role="switch" class="switch" name="{name}.remove" value="1">Remove the key</label>'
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
        out = (f'<div class="stepper"><button type="button" class="step" data-step="-1" data-for="{fid}" aria-label="Less">&minus;</button>'
               f'{box}<button type="button" class="step" data-step="1" data-for="{fid}" aria-label="More">+</button>{unit_html}</div>')
    elif "min" in ui and "max" in ui:
        pos = ui["min"] if cur is None else cur
        out = (f'<input type="range" class="slider" min="{ui["min"]}" max="{ui["max"]}" step="{step}" value="{pos}" data-for="{fid}" '
               f'aria-hidden="true" tabindex="-1"{" disabled" if none and cur is None else ""}>'
               f'<span class="num">{box}{unit_html}</span>')
    else:
        out = f'<span class="num">{box}{unit_html}</span>'
    if none:
        out += (f'<label class="inline"><input type="checkbox" role="switch" class="switch none" name="{name}.none" value="1" data-for="{fid}" '
                f'{"checked" if cur is None else ""}>{e(ui.get("none", "None"))}</label>')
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
    out = [f'<option value="" {"selected" if not current else ""}>Device time zone</option>']
    for region in sorted(groups):
        opts = "".join(f'<option value="{html.escape(z)}" {"selected" if z == current else ""}>{html.escape(z.replace("_", " "))}</option>'
                       for z in sorted(groups[region]))
        out.append(f'<optgroup label="{html.escape(region)}">{opts}</optgroup>')
    return f'<select name="{name}"{attrs}>{"".join(out)}</select>'


def _mins(seconds: float) -> str:
    s = int(round(seconds))
    if s % 60 == 0 and s >= 60:
        m = s // 60
        return f"{m} minute{'s' if m != 1 else ''}"
    return f"{s} seconds"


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
        super().__init__(f"{label}: {message}")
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
        bad = lambda msg: BadValue(name, label, msg)
        if kind is bool:
            values[(section, key)] = raw == "1"
        elif isinstance(kind, str) and kind.startswith("multi:"):
            allowed = kind[6:].split(",")
            chosen = [v for v in form.get(name, []) if v in allowed]
            values[(section, key)] = [o for o in allowed if o in chosen]      # keep canonical order
        elif isinstance(kind, tuple):
            if raw not in kind:
                raise bad("Pick one of the choices")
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
                    raise bad("Unknown time zone")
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
        raise bad("Use a whole number" if as_type is int else "Use a number, like 2.5")
    if as_type is int and not n.is_integer():
        raise bad("Use a whole number")
    if "min" in ui and "max" in ui and not (ui["min"] <= n <= ui["max"]):
        raise bad(f"Must be between {_fmt(ui['min'])} and {_fmt(ui['max'], ui.get('unit', ''))}")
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
