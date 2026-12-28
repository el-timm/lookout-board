#!/usr/bin/env node
// Screenshots of the settings pages at a phone width and a desktop width,
// for review after a change. Needs playwright and the system Chrome; the
// playwright package is not installed here, so point NODE_PATH at a copy:
//
//   NODE_PATH=/path/to/node_modules node scripts/admin-screenshots.cjs \
//       http://localhost:8080 ~/Desktop admin-1 [page ...]
//
// Writes <dir>/<prefix>-<width>.png for /admin and <dir>/<prefix>-<page>-<width>.png
// for every other page (default: every admin page), full page, at 390, 1280 and 1920 px
// (a phone, a laptop, a TV's browser; docs/screens.md).
const path = require('path');
const { chromium } = require('playwright');

const [base = 'http://localhost:8080', dir = '.', prefix = 'admin', ...only] = process.argv.slice(2);
const PAGES = ['', 'screen', 'aircraft', 'trains', 'ships', 'traffic', 'radios', 'weather', 'space', 'nature', 'location', 'lookups', 'advanced'];
const WIDTHS = [[390, 844], [1280, 800], [1920, 1080]];

(async () => {
  const browser = await chromium.launch({ channel: 'chrome' });
  for (const page of (only.length ? only : PAGES)) {
    for (const [w, h] of WIDTHS) {
      const p = await browser.newPage({ viewport: { width: w, height: h }, deviceScaleFactor: 1 });
      const url = base + '/admin' + (page ? '/' + page : '');
      // "load", not "networkidle": a dongle's raw view keeps its event stream open.
      const r = await p.goto(url, { waitUntil: 'load' });
      if (!r || r.status() !== 200) { console.error(`${url}: ${r ? r.status() : 'no response'}`); await p.close(); continue; }
      await p.waitForTimeout(1500);
      const file = path.join(dir, `${prefix}${page ? '-' + page.replace(/\//g, '-') : ''}-${w}.png`);
      await p.screenshot({ path: file, fullPage: true });
      console.log(file);
      await p.close();
    }
  }
  await browser.close();
})().catch((e) => { console.error(e); process.exit(1); });
