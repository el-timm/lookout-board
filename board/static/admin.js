/* The settings pages' behavior: save a row the moment it changes, say the
   value in words under a slider, keep a slider and its number box together,
   and the small things (steppers, the No ceiling switch, the Remove switch).
   Plain ES2020, no modules, no libraries. Without this file every page is
   still a form with a Save button; with it the button is hidden. */

// The language pack the page was served with (window.LANG, docs/languages.md):
// t() is shared by every block in this file, so it sits outside them.
const STRINGS = (window.LANG && window.LANG.strings) || {};
function t(s, kw) {
  let out = Object.prototype.hasOwnProperty.call(STRINGS, s) ? STRINGS[s] : s;
  if (kw) out = out.replace(/\{(\w+)\}/g, (m, k) => (k in kw ? String(kw[k]) : m));
  return out;
}

(function () {
  'use strict';
  const $ = (sel, root) => (root || document).querySelector(sel);
  const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));
  const page = (document.body.className.match(/page-(\S+)/) || [])[1] || '';
  const pill = $('#pill');
  let pillTimer = 0;

  function say(text, bad) {
    if (!pill) return;
    pill.textContent = text;
    pill.classList.toggle('err', !!bad);
    pill.classList.add('show');
    clearTimeout(pillTimer);
    pillTimer = setTimeout(() => pill.classList.remove('show'), bad ? 6000 : 3000);
  }

  // Number words ---------------------------------------------------------
  function num(n, digits) {
    return Number(n).toLocaleString(undefined, { maximumFractionDigits: digits == null ? 1 : digits });
  }
  function duration(s) {
    s = Math.round(s);
    if (s < 60) return s === 1 ? t('{n} second', { n: s }) : t('{n} seconds', { n: s });
    const h = Math.floor(s / 3600), m = Math.round((s % 3600) / 60);
    const parts = [];
    if (h) parts.push(h === 1 ? t('{n} hour', { n: h }) : t('{n} hours', { n: h }));
    if (m) parts.push(m === 1 ? t('{n} minute', { n: m }) : t('{n} minutes', { n: m }));
    if (!h && s % 60) parts.push(t('{n} seconds', { n: s % 60 }));
    return parts.join(' ');
  }
  function covers(nm, knots) {              // how long something at a steady speed takes to cover a distance
    const s = nm * 3600 / knots;
    return s < 120 ? t('about {n} seconds', { n: Math.round(s / 5) * 5 }) : t('about {duration}', { duration: duration(Math.round(s / 30) * 30) });
  }
  function approach(nm) {                   // an airliner on approach at about 140 knots
    return covers(nm, 140);
  }
  const miles = (nm) => num(nm * 1.15078), km = (nm) => num(nm * 1.852);
  const PREVIEWS = {
    distance_nm: (v) => t('about {mi} miles, {km} km; an airliner on approach covers it in {time}', { mi: miles(v), km: km(v), time: approach(v) }),
    distance_nm_train: (v) => t('about {mi} miles, {km} km; a train at 60 mph covers it in {time}', { mi: miles(v), km: km(v), time: covers(v, 52) }),
    distance_nm_boat: (v) => t('about {mi} miles, {km} km; a boat at 7 knots covers it in {time}', { mi: miles(v), km: km(v), time: covers(v, 7) }),
    distance_nm_plain: (v) => t('about {mi} miles, {km} km', { mi: miles(v), km: km(v) }),
    distance_km: (v) => t('about {mi} miles, {nm} nm', { mi: num(v / 1.609344), nm: num(v / 1.852) }),
    distance_mi: (v) => t('about {km} km, {nm} nm', { km: num(v * 1.609344), nm: num(v / 1.15078) }),
    altitude_ft: (v) => t('about {m} m; airliners cruise at 30,000 to 40,000 ft', { m: num(Math.round(v * 0.3048 / 10) * 10, 0) }),
    seconds: (v) => duration(v),
    minutes: (v) => v === 1 ? t('{n} minute of warning', { n: num(v) }) : t('{n} minutes of warning', { n: num(v) }),
    minutes_plain: (v) => duration(v * 60),
    days: (v) => {
      if (v < 7) return v === 1 ? t('{n} day', { n: num(v, 0) }) : t('{n} days', { n: num(v, 0) });
      if (v < 60) { const w = Math.round(v / 7); return w === 1 ? t('about {n} week', { n: num(w, 0) }) : t('about {n} weeks', { n: num(w, 0) }); }
      return t('about {n} months', { n: num(Math.round(v / 30), 0) });
    },
    db: () => t('lower if trains show late, higher if they show while still far off'),
    nature_others: (v) => v <= 0 ? t('only the favorite kind') : v >= 6 ? t('no limit: the six newest reports of any kind') : t('up to {n} of the 6 cards; the favorite kind fills the rest', { n: num(v, 0) }),
    magnitude: (v) => v < 2 ? t('below 2 almost nobody notices a quake') : v < 2.5 ? t('about the smallest anyone notices') : v < 4 ? t('cuts the quarry blasts; felt near the epicenter') : t('felt across the region'),
  };
  function preview(p) {
    const box = document.getElementById(p.dataset.for);
    if (!box) return;
    const v = parseFloat(box.value);
    if (box.disabled || box.value === '' || isNaN(v)) { p.textContent = box.disabled ? '' : ''; return; }
    if (p.dataset.zero === 'off' && v === 0) { p.textContent = t('Off'); return; }
    const f = PREVIEWS[p.dataset.preview];
    p.textContent = f ? f(v) : '';
  }
  $$('.preview').forEach(preview);

  // Sliders, steppers, the No ceiling switch -------------------------------
  $$('.slider').forEach((s) => {
    const box = document.getElementById(s.dataset.for);
    if (!box) return;
    s.addEventListener('input', () => { box.value = s.value; refresh(box); });
    s.addEventListener('change', () => box.dispatchEvent(new Event('change', { bubbles: true })));
    box.addEventListener('input', () => { if (box.value !== '') s.value = box.value; refresh(box); });
  });
  $$('.step').forEach((b) => {
    b.addEventListener('click', () => {
      const box = document.getElementById(b.dataset.for);
      const step = parseFloat(box.step || '1') * parseInt(b.dataset.step, 10);
      let v = (parseFloat(box.value) || 0) + step;
      if (box.min !== '') v = Math.max(parseFloat(box.min), v);
      if (box.max !== '') v = Math.min(parseFloat(box.max), v);
      box.value = String(Math.round(v * 1000) / 1000);
      box.dispatchEvent(new Event('change', { bubbles: true }));
    });
  });
  $$('.none').forEach((sw) => {
    const box = document.getElementById(sw.dataset.for);
    const slider = $(`.slider[data-for="${sw.dataset.for}"]`);
    const apply = () => {
      box.disabled = sw.checked;
      if (slider) slider.disabled = sw.checked;
      if (!sw.checked && box.value === '') { box.value = slider ? slider.value : (box.min || '0'); }
      refresh(box);
    };
    sw.addEventListener('change', apply);
  });
  function refresh(box) {
    $$(`.preview[data-for="${box.id}"]`).forEach(preview);
  }

  // Autosave -------------------------------------------------------------
  const forms = $$('form[data-autosave]');
  forms.forEach((f) => $$('.save', f).forEach((b) => { b.hidden = true; }));
  const timers = new WeakMap();
  function rowOf(el) { return el.closest('.row'); }
  function paramsOf(row) {
    const p = new URLSearchParams();
    const named = $$('[name]', row);
    const sent = new Set();
    named.forEach((c) => {
      if (c.disabled) return;
      if (c.type === 'checkbox' || c.type === 'radio') { if (c.checked) { p.append(c.name, c.value); sent.add(c.name); } }
      else { p.append(c.name, c.value); sent.add(c.name); }
    });
    named.forEach((c) => { if (!sent.has(c.name) && !c.disabled) { p.append(c.name, ''); sent.add(c.name); } });
    if (row.classList.contains('int_or_none') || $('.none', row)) {
      // The number box is disabled while No ceiling is on: say so by name.
      const box = $('input[type=number]', row);
      if (box && box.disabled) p.set(box.name, '');
    }
    p.append('_page', page);
    return p;
  }
  function mark(row, ok, message) {
    row.classList.toggle('bad', !ok);
    const msg = $('.msg', row);
    if (msg) msg.textContent = ok ? '' : message;
    if (ok) {
      row.classList.add('saved');
      clearTimeout(timers.get(row));
      timers.set(row, setTimeout(() => row.classList.remove('saved'), 2000));
    }
  }
  async function save(row) {
    const body = paramsOf(row);
    try {
      const r = await fetch('/admin/set', { method: 'POST', headers: { 'Content-Type': 'application/x-www-form-urlencoded' }, body });
      const j = await r.json();
      if (!j.ok) {
        mark(row, false, j.message || t('Not saved'));
        say(j.message ? t('Not saved. {message}', { message: j.message }) : t('Not saved.'), true);
        return;
      }
      mark(row, true);
      const intro = $('#intro');
      if (intro && j.summary) intro.innerHTML = j.summary;
      say(t('Saved. The board applies it within a few seconds.'));
      // A key just saved or removed: the badge and the box follow.
      $$('.badge', row).forEach((b) => {
        const name = $('input[type=password]', row);
        if (name && name.name in j.values) { const set = !!j.values[name.name]; b.textContent = set ? t('Set') : t('Not set'); b.classList.toggle('ok', set); name.value = ''; }
      });
      $$('input[name$=".remove"]', row).forEach((sw) => { if (sw.name.replace(/\.remove$/, '') in j.values && !j.values[sw.name.replace(/\.remove$/, '')]) sw.closest('label').hidden = true; });
    } catch (e) {
      mark(row, false, t('The board did not answer. Check it is running, then try again.'));
      say(t('Not saved: the board did not answer.'), true);
    }
  }
  forms.forEach((f) => {
    f.addEventListener('change', (ev) => {
      const row = rowOf(ev.target);
      if (!row || ev.target.classList.contains('slider')) return;
      save(row);
    });
    f.addEventListener('keydown', (ev) => {
      if (ev.key === 'Enter' && ev.target.tagName === 'INPUT' && ev.target.type !== 'checkbox') {
        ev.preventDefault(); ev.target.blur();   // blur fires change when the value moved
      }
    });
  });
})();

/* The home page's status cards and the sidebar's status line: a small poll of
   /admin/status.json every 5 seconds. A poll that fails means the board is
   down, which is the one red thing on the page. */
(function () {
  'use strict';
  const $ = (sel, root) => (root || document).querySelector(sel);
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const navStatus = $('#navstatus');
  const onHome = !!$('#card-board');
  if (!navStatus && !onHome) return;
  function fmtMin(m) { return t('{n} min', { n: (Number.isInteger(m) ? m : Math.round(m * 10) / 10).toLocaleString() }); }
  // The same lines board/render/admin.py's update_lines() renders first.
  function updateLines(u) {
    const out = [];
    if (u.version) {
      const d = new Date(u.version.date * 1000);
      const when = d.toLocaleString([], { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }).replace(' AM', ' am').replace(' PM', ' pm');
      out.push('<div class="line">' + t('Version {version}, {when}', { version: '<b>' + esc(u.version.short) + '</b>', when: esc(when) }) + '</div>');
    }
    let tone = { failed: 'err', error: 'warn', restart_pending: 'ok', updating: 'ok' }[u.phase] || '';
    if (u.behind && u.phase === 'idle') tone = u.can_update ? 'ok' : 'warn';
    out.push(`<div class="line update ${tone}">${esc(u.text || '')}</div>`);
    if (u.titles && u.titles.length) out.push('<ul class="changes">' + u.titles.map((title) => `<li>${esc(title)}</li>`).join('') + '</ul>');
    if (u.install_changed) out.push('<div class="line small warn">' + esc(t('This update changes the install script; run scripts/install-pi.sh once after it.')) + '</div>');
    if (u.checked_ago != null && ['idle', 'failed', 'error'].includes(u.phase)) {
      const a = u.checked_ago;
      const when = a < 90 ? t('just now') : a < 3600 ? t('{m} min ago', { m: Math.floor(a / 60) }) : t('{h} h ago', { h: Math.floor(a / 3600) });
      const checked = u.mode !== 'off'
        ? t('Checked {when}; {mode}, every {every}.', { when: when, mode: esc(u.mode), every: esc(fmtMin(u.every_min)) })
        : t('Checked {when}; {mode}.', { when: when, mode: esc(u.mode) });
      out.push(`<div class="line small">${checked} <a href="/admin/advanced">${esc(t('Change'))}</a></div>`);
    }
    const buttons = [];
    if (u.can_update && u.mode !== 'automatic') buttons.push('<button type="button" class="primary" data-update="now">' + esc(t('Update now')) + '</button>');
    if (u.can_check) buttons.push('<button type="button" data-update="check">' + esc(t('Check now')) + '</button>');
    if (u.can_restart) buttons.push(`<button type="button" ${u.ahead ? 'class="primary" ' : ''}data-update="restart">${esc(t('Restart'))}</button>`);
    if (buttons.length) out.push('<div class="buttons">' + buttons.join('') + '</div>');
    return out.join('');
  }
  // The buttons are re-rendered by every poll, so the handler sits on the card.
  const updCard = $('[data-status="update"]');
  if (updCard) {
    updCard.addEventListener('click', async (ev) => {
      const b = ev.target.closest('button[data-update]');
      if (!b) return;
      b.disabled = true;
      b.textContent = { now: t('Updating...'), check: t('Checking...'), restart: t('Restarting...') }[b.dataset.update];
      try { await fetch('/admin/update/' + b.dataset.update, { method: 'POST' }); } catch (e) { /* the next poll says */ }
      setTimeout(poll, 1500);
      setTimeout(() => { b.disabled = false; }, 4000);
    });
  }
  function render(s) {
    const online = !!(s && s.online);
    const word = esc(online ? t('Online') : t('Offline'));
    if (navStatus) {
      navStatus.innerHTML = `<span class="state"><span class="dot ${online ? 'ok' : 'err'}"></span>${word}</span>` + (s ? '<br>' + t('up {uptime}', { uptime: esc(s.uptime) }) : '');
    }
    if (!onHome) return;
    const on = $('[data-status="online"]');
    if (on) on.innerHTML = `<span class="dot ${online ? 'ok' : 'err'}"></span>${word}`;
    if (!s) return;
    const up = $('[data-status="uptime"]'); if (up) up.textContent = s.uptime;
    const rx = $('[data-status="receivers"]');
    if (rx) {
      rx.innerHTML = s.receivers.length
        ? s.receivers.map((r) => `<div class="rxrow"><span class="state"><span class="dot ${esc(r.dot)}"></span>${esc(r.word)}</span><b>${esc(r.device)}</b> <span>${esc(r.label)}</span></div>`).join('')
        : `<div class="line">${esc(s.library ? t('No dongles: public feeds and the Amtrak tracker.') : t('No librtlsdr, so no dongle can be seen.'))}</div>`;
    }
    const last = $('[data-status="last"]');
    if (last) {
      last.innerHTML = s.last
        ? `<div class="big">${esc(s.last.title)}</div><div class="line">${esc(s.last.subtitle)}</div><div class="line">${esc(s.last.ago)}</div>`
        : '<div class="line">' + esc(t('Nothing yet since the board started.')) + '</div>';
    }
    const tiles = $('[data-status="tiles"]');
    if (tiles) tiles.textContent = !s.tiles ? t('On screen now: quiet') : s.tiles === 1 ? t('On screen now: {n} tile', { n: s.tiles }) : t('On screen now: {n} tiles', { n: s.tiles });
    const upd = $('[data-status="update"]');
    if (upd && s.update && !upd.querySelector('button:disabled')) upd.innerHTML = updateLines(s.update);
  }
  async function poll() {
    try {
      const r = await fetch('/admin/status.json', { cache: 'no-store' });
      render(r.ok ? await r.json() : null);
    } catch (e) {
      render(null);
    }
  }
  poll();
  setInterval(poll, 5000);
})();

/* The move form's "Use this device's location", the Advanced page's test
   buttons, and the radios page's refresh while nothing on it is being edited. */
(function () {
  'use strict';
  const $ = (sel, root) => (root || document).querySelector(sel);
  const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));
  const pill = $('#pill');
  function say(text, bad) {
    if (!pill) return;
    pill.textContent = text; pill.classList.toggle('err', !!bad); pill.classList.add('show');
    setTimeout(() => pill.classList.remove('show'), bad ? 6000 : 3000);
  }

  const form = $('#move');
  if (form) {
    const addr = $('#address'), note = $('#here-note'), go = $('#move-go');
    const tlsPort = parseInt(form.dataset.tlsPort || '0', 10);
    form.addEventListener('submit', (e) => {
      if (!addr.value.trim()) { e.preventDefault(); note.textContent = t("Type an address, or use this device's location."); return; }
      go.textContent = t('Finding airports and rail lines...'); go.disabled = true;
    });
    $('#here').addEventListener('click', () => {
      if (addr.value.trim()) { form.requestSubmit(); return; }           // a typed address takes priority
      if (!window.isSecureContext || !navigator.geolocation) {
        if (tlsPort && location.protocol !== 'https:') {
          const url = 'https://' + location.hostname + ':' + tlsPort + '/admin/location';
          note.innerHTML = t("Browsers only share a location with a secure page. Open {link}, accept the board's own certificate once, and tap again.",
            { link: '<a href="' + url + '">' + url + '</a>' });
        } else {
          note.textContent = t('This browser will not share its location with the board.');
        }
        return;
      }
      note.textContent = t('Asking for the location...');
      navigator.geolocation.getCurrentPosition((pos) => {
        addr.value = pos.coords.latitude.toFixed(5) + ', ' + pos.coords.longitude.toFixed(5);
        note.textContent = t('Moving the board to {where}...', { where: addr.value });
        form.requestSubmit();
      }, (err) => {
        note.textContent = err.code === 1 ? t('Location permission was refused.') : t('Could not get a location ({error}).', { error: err.message });
      }, { enableHighAccuracy: true, timeout: 20000, maximumAge: 60000 });
    });
  }

  $$('button[data-simulate]').forEach((b) => {
    b.addEventListener('click', async () => {
      b.disabled = true;
      try {
        const r = await fetch('/simulate/' + b.dataset.simulate, { method: 'POST' });
        const text = await r.text();
        say(r.ok && text === 'ok' ? t('Sent. Watch the screen.') : t('Nothing to simulate right now.'), !r.ok);
      } catch (e) {
        say(t('The board did not answer.'), true);
      }
      setTimeout(() => { b.disabled = false; }, 1500);
    });
  });

  // The Aircraft page's Flights you follow card: the list from /flights.json
  // every 10 s, and the same look up, search, follow and remove as the kiosk's
  // dialog (board/flights.py), for a phone.
  const card = $('#flights-card');
  if (card) {
    const esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
    const date = () => ($('#fl-date') || { value: '0' }).value;
    const row = (r, action) => {
      const when = r.departs ? ` <span class="when">${esc(r.day ? r.day + ' ' : '')}${esc(r.departs)}${r.lands ? ' > ' + esc(r.lands) : ''}</span>` : '';
      const btn = action === 'remove' ? `<button type="button" data-fremove="${esc(r.id)}">${esc(t('Remove'))}</button>`
        : r.followed ? `<button type="button" disabled>${esc(t('Following'))}</button>`
        : `<button type="button" class="primary" data-ffollow="${esc(r.fa_flight_id || '')}" data-fident="${esc(r.ident_icao || r.ident_iata || '')}">${esc(t('Follow'))}</button>`;
      return `<div class="flrow"><div class="txt"><div class="t1"><b>${esc(r.title)}</b> ${esc(r.route)}${when}</div>` +
        `<div class="t2 ${esc(r.tone || '')}">${esc(r.airline ? r.airline + ' · ' : '')}${esc(r.status || '')}</div></div>${btn}</div>`;
    };
    const get = async (url) => (await fetch(url, { cache: 'no-store' })).json();
    const post = async (url, p) => (await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/x-www-form-urlencoded' }, body: p.toString() })).json();
    async function refresh() {
      try {
        const j = await get('/flights.json');
        const list = j.list || [];
        $('#fl-list').innerHTML = list.length ? list.map((r) => row(r, 'remove')).join('') : `<p class="help">${esc(t('No flights followed yet.'))}</p>`;
      } catch (e) { /* the next poll says */ }
    }
    function put(id, j, loading) {
      const el = $(id); if (!el) return;
      if (loading) { el.innerHTML = `<p class="help">${esc(loading)}</p>`; return; }
      el.innerHTML = (j.ok ? '' : `<p class="help err">${esc(j.message || t('Nothing found.'))}</p>`) + (j.results || []).map((r) => row(r)).join('');
    }
    const failed = { ok: false, message: t('The board did not answer. Try again.') };
    async function lookup() {
      const ident = $('#fl-ident').value.trim();
      if (!ident) { put('#fl-lookup-results', { ok: false, message: t('Type a flight number first.') }); return; }
      put('#fl-lookup-results', null, t('Looking up {ident}...', { ident: ident.toUpperCase() }));
      try { put('#fl-lookup-results', await get('/flights/lookup?ident=' + encodeURIComponent(ident) + '&date=' + date())); } catch (e) { put('#fl-lookup-results', failed); }
    }
    async function search() {
      const from = ($('#fl-from') || { value: '' }).value.trim(), to = ($('#fl-to') || { value: '' }).value.trim();
      if (!from || !to) { put('#fl-search-results', { ok: false, message: t('Name both airports: a code (RDU) or a city.') }); return; }
      put('#fl-search-results', null, t('Searching...'));
      try { put('#fl-search-results', await get('/flights/search?from=' + encodeURIComponent(from) + '&to=' + encodeURIComponent(to) + '&date=' + date())); } catch (e) { put('#fl-search-results', failed); }
    }
    card.addEventListener('click', async (ev) => {
      const b = ev.target.closest('button'); if (!b) return;
      if (b.id === 'fl-lookup') { lookup(); return; }
      if (b.id === 'fl-search') { search(); return; }
      if (b.dataset.ffollow !== undefined) {
        const p = new URLSearchParams();
        if (b.dataset.ffollow) p.append('fa_flight_id', b.dataset.ffollow); else p.append('ident', b.dataset.fident);
        p.append('date', date());
        b.disabled = true;
        try {
          const j = await post('/flights/follow', p);
          say(j.message || (j.ok ? t('Following.') : t('Could not follow it.')), !j.ok);
          if (j.ok) b.textContent = t('Following'); else b.disabled = false;
        } catch (e) { b.disabled = false; say(t('The board did not answer.'), true); }
        refresh();
      } else if (b.dataset.fremove) {
        b.disabled = true;
        try { await post('/flights/unfollow', new URLSearchParams({ id: b.dataset.fremove })); } catch (e) { say(t('The board did not answer.'), true); }
        refresh();
      }
    });
    card.addEventListener('keydown', (ev) => {
      if (ev.key !== 'Enter') return;
      if (ev.target.id === 'fl-ident') { ev.preventDefault(); lookup(); }
      else if (ev.target.id === 'fl-from' || ev.target.id === 'fl-to') { ev.preventDefault(); search(); }
    });
    // Airports for the From and To fields, as the browser's own suggestions.
    let suggTimer = 0;
    card.addEventListener('input', (ev) => {
      if (ev.target.id !== 'fl-from' && ev.target.id !== 'fl-to') return;
      clearTimeout(suggTimer);
      const q = ev.target.value.trim();
      if (q.length < 2) return;
      suggTimer = setTimeout(async () => {
        try {
          const j = await get('/flights/airports?q=' + encodeURIComponent(q));
          $('#fl-airports').innerHTML = (j.results || []).map((a) => `<option value="${esc(a.code)}">${esc(a.city || a.name)}${a.region ? ', ' + esc(a.region) : ''}</option>`).join('');
        } catch (e) { /* no suggestions then */ }
      }, 300);
    });
    refresh();
    setInterval(refresh, 10000);
  }

  const main = $('main[data-refresh]');
  if (main) {
    // The dongle table's states stay current: reload unless something is being edited.
    let dirty = false;
    $$('#receivers input, #receivers select').forEach((el) => el.addEventListener('change', () => { dirty = true; }));
    setInterval(() => {
      const a = document.activeElement;
      if (dirty || (a && /^(INPUT|SELECT|TEXTAREA)$/.test(a.tagName))) return;
      location.replace(location.pathname);
    }, parseInt(main.dataset.refresh, 10) * 1000);
  }
})();
