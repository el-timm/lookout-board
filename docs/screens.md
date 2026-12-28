# Screens: the sizes the kiosk is checked at

The kiosk page (`/kiosk`) was built on an iPad mini on the wall, but it is
opened on phones, laptops and TVs too, and every one of them is a different
shape. This is the matrix a change to `board/render/kiosk.html` is checked
against, and the rules that keep the page working across it.

## The matrix

| Size | Stands for | Shape classes |
|---|---|---|
| 390 x 844 | a phone in the hand, upright | `portrait narrow phone` |
| 844 x 390 | a phone on its side | `short phone` |
| 768 x 1024 | the wall tablet, upright | `portrait` |
| 1024 x 768 | the wall tablet, on its side (the design reference) | none |
| 1440 x 900 | a laptop window | none |
| 1920 x 1080 | a TV | none |
| 3840 x 2160 | a 4K TV | none |

States: the board as it is, `?preview=idle`, `?preview=day`, `?preview=night`
(what fills the screen between passes), the tap-for-detail sheet, and the
Follow-a-flight dialog.

## Taking the captures

`scripts/kiosk-screenshots.cjs` takes every size in every state and prints
any JavaScript error a page raised. It needs the Playwright package and the
system Chrome; point `NODE_PATH` at a copy of `node_modules` that has
playwright in it:

```bash
curl -s -X POST localhost:8080/simulate/flight        # a followed flight up, for its tile, sheet and dialog row
NODE_PATH=/path/to/node_modules node scripts/kiosk-screenshots.cjs http://localhost:8080 ~/Desktop
NODE_PATH=... node scripts/kiosk-screenshots.cjs http://localhost:8080 ~/Desktop phone-portrait --states=sheet,dialog
```

Look at every capture before committing a change to the kiosk page. The
settings pages have `scripts/admin-screenshots.cjs` at a phone width, a
desktop width and a TV width.

## The rules

- **Everything scales from the smaller side of its own box, never from the
  height alone.** `layout()` sets each panel's and tile's `--u` from its
  width and height; the sheet and the dialog take theirs from
  `min(width, height)`. A tall narrow screen sized from its height makes
  giant titles that wrap one word per line.
- **Floors in px on a phone.** `layout()` marks the board, and the body (for
  the fixed-position sheet, dialog and button), `narrow` under 600 px wide,
  `short` under 500 px tall and `phone` for either. CSS under `body.phone`
  and a media query set floors: 12 px for the bar, 14 px for sheet rows and
  dialog rows, 16 px for inputs (iOS does not zoom into a 16 px field), 44 px
  tall buttons. No `clamp()`, `min()` or `max()` in CSS: Safari 12 on the
  iPad mini 2 has none of them.
- **Fit by scaling, never by clipping.** In portrait the top strip is capped
  at 45 % of the height; when Now, Weather and the third panel would exceed
  it, every panel's unit shrinks so both rows fit, and the third panel keeps
  one row of cards if it still runs long (`.one-row`). A phone keeps one row
  of cards from the start.
- **A phone may scroll; a kiosk never does.** On a wall the sheet shrinks its
  rows until they all fit, so a walk-away never leaves it half read. On a
  phone the rows keep a readable size and scroll, and the dialog's body
  scrolls as it always did.
- **One bar item at a time on a narrow screen.** The bottom bar holds high
  fliers, what is next while two tiles cover the column, and followed
  flights after their tile. Wide screens show all of it on one line; a
  narrow one shows one item and turns to the next every six seconds.
- **Sizes that depend on a flex box's height are set in px from `layout()`**:
  old Safari resolves percentage heights inside flex items to zero.
- **ES2017 only** in the page's script (`npx acorn --ecma2017`), one IIFE, no
  framework: the self-restart swaps the page in with `document.write`.
