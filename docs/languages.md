# Languages

The board shows its words in the language chosen under Screen on the settings
pages (`display.language`). The code is written in American English; a
language pack maps each of those source strings to its wording in another
language. A string a pack does not list shows in American English, so a pack
may be partial and the board never breaks because of one.

## Packs

One JSON file per language in `board/lang/`, named by tag:

```json
{
  "name": "English (UK)",
  "strings": {
    "Favorite kind": "Favourite kind",
    "within {d} of the location": "within {d} of the location"
  }
}
```

- `en-US.json` is the catalog: every source string mapped to itself, written
  by `python scripts/lang.py extract`. Never edit it by hand.
- `en-GB.json` is derived: `python scripts/lang.py derive en-GB` applies the
  American-to-British spelling list in `scripts/lang.py` (`SPELLINGS`) to the
  catalog. A wrong or missing spelling goes into that list, not into the file.
- Any other pack is written by hand: copy `en-US.json`, set `name`, translate
  the values, keep every `{name}` placeholder exactly as it is in the key,
  and run `python scripts/lang.py check`. Leave out, or leave as the source,
  any string you do not want to translate.

`check` (run by CI) fails when the catalog is stale, when a pack maps a string
the code no longer has, or when a pack string loses or invents a placeholder.
It only reports how many strings a pack leaves untranslated.

## Adding a language

1. `cp board/lang/en-US.json board/lang/<tag>.json` (an IETF tag: `fr`,
   `de`, `pt-BR`).
2. Set `name` to the language's own name for itself, the way the Screen page
   should list it.
3. Translate the values. Keep placeholders; keep the sentence as one string.
4. `python scripts/lang.py check`, then open a pull request. The Screen page
   lists the file as soon as it exists; no code change.

## What a pack cannot change (v1)

- Plural forms: the code chooses "1 tile" or "2 tiles" itself; a pack
  translates each form.
- Weekday and month names come from Python's `strftime` and the browser's
  `Intl` and stay in English.
- Numbers, units and the 12-hour clock are as the code writes them.
- The documentation and README are in the source language only.
- Sources that cache the cards they build (iNaturalist sightings, looked-up
  photos) keep the old wording until the cache rolls over.
- Identifiers in the code (`normalise()`, `_licence()`, the `--grey` CSS
  variable) keep their spelling; they are not words a person sees.

## How the code uses it

- Python: `from board.i18n import t`, then `t("Favorite kind")` or
  `t("within {d} of the location", d=...)`. `main.py` activates the pack at
  start and after every config reload; the settings pages re-activate it the
  moment a save lands.
- The kiosk gets the pack as `env.lang` on its stream and has its own
  `t(s, kw)`; the settings pages get it inlined as `window.LANG` for
  `admin.js`.
- Text the settings pages read from tables in `board/config.py` (labels,
  help, page blurbs, choice names) and from the receiver catalog goes through
  `t()` at render time; `scripts/lang.py extract` picks those tables up by
  importing them.

## Rules for wrapping strings

These are the rules every change follows, so the catalog stays clean:

1. Wrap only what a person sees on the kiosk or the settings pages: labels,
   help, sentences, card and sheet text, status words. Never log lines,
   exceptions, config keys, identifiers, URLs, or values compared in code.
2. One plain literal per `t()` call: `t("...")`. No f-strings inside `t()`,
   no implicit concatenation, no template literals in JavaScript. An
   f-string becomes `t("... {x} ...", x=...)`; in JavaScript
   `t('... {x} ...', { x: value })`.
3. Keep sentences whole. Do not translate fragments and join them: word
   order differs between languages. Choose the whole sentence per case
   instead, with the values as placeholders.
4. Plural and conditional wording stay as code; each branch wraps its own
   whole string.
4a. Two traps: never name a placeholder `{text}` (it collides with `t()`'s
   first argument), and never use a local variable named `t` in a function
   that calls `t()` (it shadows the import; ruff F402/F823 catch most cases,
   a rename to `tile`, `when`, `at` fixes it). Never compare translated text
   in code (`startswith("Departing")`); compare the key or tone it came from.
5. Spell the source in American English, in strings and in comments. Leave
   identifiers alone.
6. After editing Python: `uvx ruff check board scripts` and
   `uv run --no-project --python 3.11 python -m compileall -q board scripts`.
   After editing `kiosk.html`: the script must parse as ES2017 (`acorn
   --ecma2017`; the kiosk tablet runs iOS 12). Then
   `python scripts/lang.py extract && python scripts/lang.py derive en-GB`.
