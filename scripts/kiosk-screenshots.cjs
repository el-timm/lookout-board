#!/usr/bin/env node
// Screenshots of the kiosk at every screen size it is meant for, in each of
// its states, for review after a change to board/render/kiosk.html. Needs
// playwright and the system Chrome; the playwright package is not installed
// here, so point NODE_PATH at a copy (docs/screens.md):
//
//   NODE_PATH=/path/to/node_modules node scripts/kiosk-screenshots.cjs \
//       http://localhost:8080 ~/Desktop [size ...] [--states board,idle,day,night,sheet,dialog]
//
// Writes <dir>/kiosk-<state>-<size>.png and prints any JavaScript error the
// page raised. Put a followed flight up first (POST /simulate/flight) to see
// the flight tile, its sheet and the dialog with a row in it.
const path = require('path');
const { chromium } = require('playwright');

const SIZES = {
  'phone-portrait': [390, 844], 'phone-landscape': [844, 390],
  'tablet-portrait': [768, 1024], 'tablet-landscape': [1024, 768],
  'laptop': [1440, 900], 'tv': [1920, 1080], 'tv-4k': [3840, 2160],
};
const STATES = ['board', 'idle', 'day', 'night', 'sheet', 'dialog'];

const args = process.argv.slice(2);
const statesArg = args.find(a => a.startsWith('--states='));
const states = statesArg ? statesArg.slice(9).split(',') : STATES;
const positional = args.filter(a => !a.startsWith('--'));
const [base = 'http://localhost:8080', dir = '.', ...only] = positional;
const sizes = only.length ? only : Object.keys(SIZES);

(async () => {
  const browser = await chromium.launch({ channel: 'chrome' });
  let failed = 0;
  for (const size of sizes) {
    const wh = SIZES[size];
    if (!wh) { console.error(`unknown size ${size}; one of ${Object.keys(SIZES).join(', ')}`); failed++; continue; }
    const [w, h] = wh;
    for (const state of states) {
      const p = await browser.newPage({ viewport: { width: w, height: h }, deviceScaleFactor: 1 });
      const errors = [];
      p.on('pageerror', e => errors.push(String(e)));
      const preview = ['idle', 'day', 'night'].includes(state) ? '?preview=' + state : '';
      // "load", not "networkidle": the kiosk's event stream never goes idle.
      const r = await p.goto(base + '/kiosk' + preview, { waitUntil: 'load' });
      if (!r || r.status() !== 200) { console.error(`${base}/kiosk: ${r ? r.status() : 'no response'}`); await p.close(); failed++; continue; }
      await p.waitForTimeout(3500);
      try {
        if (state === 'sheet') {
          // The first tile, else the weather panel: both open the sheet.
          const target = (await p.$('.tile[data-tap]')) || (await p.$('.panel.weather'));
          await target.click();
          await p.waitForTimeout(600);
        } else if (state === 'dialog') {
          const btn = await p.$('#follow-btn.on');
          if (!btn) { console.log(`${size} ${state}: the Follow-a-flight button is off (flights.screen_add)`); await p.close(); continue; }
          await btn.click();
          await p.waitForTimeout(500);
        }
      } catch (e) { errors.push(String(e)); }
      const file = path.join(dir, `kiosk-${state}-${size}.png`);
      await p.screenshot({ path: file });
      console.log(`${file}${errors.length ? '  ERRORS: ' + errors.join(' | ') : ''}`);
      if (errors.length) failed++;
      await p.close();
    }
  }
  await browser.close();
  process.exit(failed ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
