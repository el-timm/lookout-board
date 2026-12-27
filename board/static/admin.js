/* The settings pages' behaviour: save a row the moment it changes, say the
   value in words under a slider, keep a slider and its number box together,
   and the small things (steppers, the No ceiling switch, the Remove switch).
   Plain ES2020, no modules, no libraries. Without this file every page is
   still a form with a Save button; with it the button is hidden. */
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
    if (s < 60) return s + ' second' + (s === 1 ? '' : 's');
    const h = Math.floor(s / 3600), m = Math.round((s % 3600) / 60);
    const parts = [];
    if (h) parts.push(h + ' hour' + (h === 1 ? '' : 's'));
    if (m) parts.push(m + ' minute' + (m === 1 ? '' : 's'));
    if (!h && s % 60) parts.push((s % 60) + ' seconds');
    return parts.join(' ');
  }
  function approach(nm) {                   // an airliner on approach at about 140 knots
    const s = nm * 3600 / 140;
    return s < 120 ? 'about ' + (Math.round(s / 5) * 5) + ' seconds' : 'about ' + duration(Math.round(s / 30) * 30);
  }
  function covers(nm, knots) {              // how long something at a steady speed takes to cover a distance
    const s = nm * 3600 / knots;
    return s < 120 ? 'about ' + (Math.round(s / 5) * 5) + ' seconds' : 'about ' + duration(Math.round(s / 30) * 30);
  }
  const PREVIEWS = {
    distance_nm: (v) => `about ${num(v * 1.15078)} miles, ${num(v * 1.852)} km; an airliner on approach covers it in ${approach(v)}`,
    distance_nm_train: (v) => `about ${num(v * 1.15078)} miles, ${num(v * 1.852)} km; a train at 60 mph covers it in ${covers(v, 52)}`,
    distance_nm_boat: (v) => `about ${num(v * 1.15078)} miles, ${num(v * 1.852)} km; a boat at 7 knots covers it in ${covers(v, 7)}`,
    distance_nm_plain: (v) => `about ${num(v * 1.15078)} miles, ${num(v * 1.852)} km`,
    distance_km: (v) => `about ${num(v / 1.609344)} miles, ${num(v / 1.852)} nm`,
    distance_mi: (v) => `about ${num(v * 1.609344)} km, ${num(v / 1.15078)} nm`,
    altitude_ft: (v) => `about ${num(Math.round(v * 0.3048 / 10) * 10, 0)} m; airliners cruise at 30,000 to 40,000 ft`,
    seconds: (v) => duration(v),
    minutes: (v) => `${num(v)} minute${v === 1 ? '' : 's'} of warning`,
    days: (v) => v < 7 ? `${num(v, 0)} day${v === 1 ? '' : 's'}` : v < 60 ? `about ${num(Math.round(v / 7), 0)} week${Math.round(v / 7) === 1 ? '' : 's'}` : `about ${num(Math.round(v / 30), 0)} months`,
    db: () => 'lower if trains show late, higher if they show while still far off',
    nature_others: (v) => v <= 0 ? 'only the favourite kind' : v >= 6 ? 'no limit: the six newest reports of any kind' : `up to ${num(v, 0)} of the 6 cards; the favourite kind fills the rest`,
    magnitude: (v) => v < 2 ? 'below 2 almost nobody notices a quake' : v < 2.5 ? 'about the smallest anyone notices' : v < 4 ? 'cuts the quarry blasts; felt near the epicentre' : 'felt across the region',
  };
  function preview(p) {
    const box = document.getElementById(p.dataset.for);
    if (!box) return;
    const v = parseFloat(box.value);
    if (box.disabled || box.value === '' || isNaN(v)) { p.textContent = box.disabled ? '' : ''; return; }
    if (p.dataset.zero === 'off' && v === 0) { p.textContent = 'Off'; return; }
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
  $$('.none').forEach((t) => {
    const box = document.getElementById(t.dataset.for);
    const slider = $(`.slider[data-for="${t.dataset.for}"]`);
    const apply = () => {
      box.disabled = t.checked;
      if (slider) slider.disabled = t.checked;
      if (!t.checked && box.value === '') { box.value = slider ? slider.value : (box.min || '0'); }
      refresh(box);
    };
    t.addEventListener('change', apply);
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
      if (!j.ok) { mark(row, false, j.message || 'Not saved'); say('Not saved. ' + (j.message || ''), true); return; }
      mark(row, true);
      const intro = $('#intro');
      if (intro && j.summary) intro.innerHTML = j.summary;
      say('Saved. The board applies it within a few seconds.');
      // A key just saved or removed: the badge and the box follow.
      $$('.badge', row).forEach((b) => {
        const name = $('input[type=password]', row);
        if (name && name.name in j.values) { const set = !!j.values[name.name]; b.textContent = set ? 'Set' : 'Not set'; b.classList.toggle('ok', set); name.value = ''; }
      });
      $$('input[name$=".remove"]', row).forEach((t) => { if (t.name.replace(/\.remove$/, '') in j.values && !j.values[t.name.replace(/\.remove$/, '')]) t.closest('label').hidden = true; });
    } catch (e) {
      mark(row, false, 'The board did not answer. Check it is running, then try again.');
      say('Not saved: the board did not answer.', true);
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
  function plural(n, word) { return n + ' ' + word + (n === 1 ? '' : 's'); }
  function fmtMin(m) { return (Number.isInteger(m) ? m : Math.round(m * 10) / 10).toLocaleString() + ' min'; }
  // The same lines board/render/admin.py's update_lines() renders first.
  function updateLines(u) {
    const out = [];
    if (u.version) {
      const d = new Date(u.version.date * 1000);
      const when = d.toLocaleString([], { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }).replace(' AM', ' am').replace(' PM', ' pm');
      out.push(`<div class="line">Version <b>${esc(u.version.short)}</b>, ${esc(when)}</div>`);
    }
    let tone = { failed: 'err', error: 'warn', restart_pending: 'ok', updating: 'ok' }[u.phase] || '';
    if (u.behind && u.phase === 'idle') tone = u.can_update ? 'ok' : 'warn';
    out.push(`<div class="line update ${tone}">${esc(u.text || '')}</div>`);
    if (u.titles && u.titles.length) out.push('<ul class="changes">' + u.titles.map((t) => `<li>${esc(t)}</li>`).join('') + '</ul>');
    if (u.install_changed) out.push('<div class="line small warn">This update changes the install script; run scripts/install-pi.sh once after it.</div>');
    if (u.checked_ago != null && ['idle', 'failed', 'error'].includes(u.phase)) {
      const a = u.checked_ago;
      const ago = a < 90 ? 'just now' : a < 3600 ? Math.floor(a / 60) + ' min ago' : Math.floor(a / 3600) + ' h ago';
      out.push(`<div class="line small">Checked ${ago}; ${esc(u.mode)}${u.mode !== 'off' ? ', every ' + esc(fmtMin(u.every_min)) : ''}. <a href="/admin/advanced">Change</a></div>`);
    }
    const buttons = [];
    if (u.can_update && u.mode !== 'automatic') buttons.push('<button type="button" class="primary" data-update="now">Update now</button>');
    if (u.can_check) buttons.push('<button type="button" data-update="check">Check now</button>');
    if (u.can_restart) buttons.push(`<button type="button" ${u.ahead ? 'class="primary" ' : ''}data-update="restart">Restart</button>`);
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
      b.textContent = { now: 'Updating...', check: 'Checking...', restart: 'Restarting...' }[b.dataset.update];
      try { await fetch('/admin/update/' + b.dataset.update, { method: 'POST' }); } catch (e) { /* the next poll says */ }
      setTimeout(poll, 1500);
      setTimeout(() => { b.disabled = false; }, 4000);
    });
  }
  function render(s) {
    const online = !!(s && s.online);
    if (navStatus) {
      navStatus.innerHTML = `<span class="state"><span class="dot ${online ? 'ok' : 'err'}"></span>${online ? 'Online' : 'Offline'}</span>` + (s ? `<br>up ${esc(s.uptime)}` : '');
    }
    if (!onHome) return;
    const on = $('[data-status="online"]');
    if (on) on.innerHTML = `<span class="dot ${online ? 'ok' : 'err'}"></span>${online ? 'Online' : 'Offline'}`;
    if (!s) return;
    const up = $('[data-status="uptime"]'); if (up) up.textContent = s.uptime;
    const rx = $('[data-status="receivers"]');
    if (rx) {
      rx.innerHTML = s.receivers.length
        ? s.receivers.map((r) => `<div class="rxrow"><span class="state"><span class="dot ${esc(r.dot)}"></span>${esc(r.word)}</span><b>${esc(r.device)}</b> <span>${esc(r.label)}</span></div>`).join('')
        : `<div class="line">${s.library ? 'No dongles: public feeds and the Amtrak tracker.' : 'No librtlsdr, so no dongle can be seen.'}</div>`;
    }
    const last = $('[data-status="last"]');
    if (last) {
      last.innerHTML = s.last
        ? `<div class="big">${esc(s.last.title)}</div><div class="line">${esc(s.last.subtitle)}</div><div class="line">${esc(s.last.ago)}</div>`
        : '<div class="line">Nothing yet since the board started.</div>';
    }
    const tiles = $('[data-status="tiles"]');
    if (tiles) tiles.textContent = s.tiles ? 'On screen now: ' + plural(s.tiles, 'tile') : 'On screen now: quiet';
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
      if (!addr.value.trim()) { e.preventDefault(); note.textContent = 'Type an address, or use this device\'s location.'; return; }
      go.textContent = 'Finding airports and rail lines...'; go.disabled = true;
    });
    $('#here').addEventListener('click', () => {
      if (addr.value.trim()) { form.requestSubmit(); return; }           // a typed address takes priority
      if (!window.isSecureContext || !navigator.geolocation) {
        if (tlsPort && location.protocol !== 'https:') {
          const url = 'https://' + location.hostname + ':' + tlsPort + '/admin/location';
          note.innerHTML = 'Browsers only share a location with a secure page. Open <a href="' + url + '">' + url + '</a>, accept the board\'s own certificate once, and tap again.';
        } else {
          note.textContent = 'This browser will not share its location with the board.';
        }
        return;
      }
      note.textContent = 'Asking for the location...';
      navigator.geolocation.getCurrentPosition((pos) => {
        addr.value = pos.coords.latitude.toFixed(5) + ', ' + pos.coords.longitude.toFixed(5);
        note.textContent = 'Moving the board to ' + addr.value + '...';
        form.requestSubmit();
      }, (err) => {
        note.textContent = err.code === 1 ? 'Location permission was refused.' : 'Could not get a location (' + err.message + ').';
      }, { enableHighAccuracy: true, timeout: 20000, maximumAge: 60000 });
    });
  }

  $$('button[data-simulate]').forEach((b) => {
    b.addEventListener('click', async () => {
      b.disabled = true;
      try {
        const r = await fetch('/simulate/' + b.dataset.simulate, { method: 'POST' });
        const text = await r.text();
        say(r.ok && text === 'ok' ? 'Sent. Watch the screen.' : 'Nothing to simulate right now.', !r.ok);
      } catch (e) {
        say('The board did not answer.', true);
      }
      setTimeout(() => { b.disabled = false; }, 1500);
    });
  });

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
