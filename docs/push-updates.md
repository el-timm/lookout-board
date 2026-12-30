# Push updates: Server-Sent Events instead of polling

Decided 2026-12-20. The kiosk page polled `/state.json` (about 38 KB) once a
second, whether or not anything changed: 38 KB/s per screen, all day. With a
local ADS-B receiver updating positions every second, the server should push
what changed, and the screen should run its own second-by-second timers from
timestamps, not from strings re-fetched each second.

Why Server-Sent Events and not WebSockets: the board only needs server to
client; the server is the stdlib `ThreadingHTTPServer` (SSE is a plain
long-lived HTTP response, one thread per screen, no new dependency, automatic
reconnect in the browser); the iPad mini 2 (iOS 12 Safari) supports
`EventSource`. Why no frontend framework: one kiosk page, ES2017 only, no build
step on the Pi, and old-Safari layout handled by hand in `layout()`.

## Contract

### `GET /events` (both the http and https listeners)

Response headers: `Content-Type: text/event-stream`, `Cache-Control: no-store`,
`Connection: keep-alive`, `X-Accel-Buffering: no`.

Stream, in order:

1. `retry: 2000`
1b. `event: now` with `{"now": <epoch float>}` after every write, and in place
   of the keepalive comment when nothing changed. The client re-anchors its
   clock offset when this differs from what it holds by more than two
   seconds: a Pi without a battery clock boots on its last saved time and NTP
   steps the clock minutes later, which would otherwise leave every countdown
   wrong until the next reconnect.
2. `event: hello` with `{"server_started": <epoch>, "now": <epoch float>, "version": <int>}`.
   `now` lets the client compute its clock offset; `version` is the server's
   state counter.
3. `event: state` with the full snapshot (same JSON as `/state.json`).
4. Then, whenever the board publishes (every poll loop), for each **section**
   whose JSON changed since the last send to this client: one event named
   after the section, with that section's JSON as data. Sections are the
   top-level keys of the snapshot (`tiles`, `idle`, `server_started`, and
   with `?debug=1` also `events`, `sightings`, `uptime_s`), except that `env`
   is pushed one key at a time as `env.sun`, `env.weather`, `env.birds` and
   so on: the sun part changes every loop but is tiny, the weather, sky and
   details parts are large and rare. Fields the screen computes for itself
   (`age_s`, the `timer`/`ago` strings, `in_min`, `eta_min`, `start_in_s`,
   `in_s`) are ignored when deciding whether a section changed. Coalesce so
   no section is sent more than once per second.
5. A comment line `: ping` every 15 s when nothing was sent, so the socket is
   known alive. A client that hears nothing for 45 s treats the server as gone
   (offline banner, reconnect).

Each event is `event: <name>\ndata: <one line of JSON>\n\n`. Data has no raw
newlines (JSON escapes them). Write errors (client went away) end that
thread quietly.

Implementation: `BoardState` gains a `threading.Condition` notified on every
`publish()` and a monotonically increasing `version`. The handler for
`/events` loops: wait on the condition (timeout 15 s for the ping), take a
snapshot, diff each section's `json.dumps(section, sort_keys=True)` against
what it last sent, write the changed ones, flush.

### Timestamps on the state so the client ticks by itself

`tile_model()` adds, next to the existing `timer` strings (kept for the LED
and the debug page):

- `timer_mode`: `"cpa"` (aircraft: counts down to closest approach, then up),
  `"eta"` (heads-up: "in N min"), `"age"` (train and other live tiles: "here
  m:ss"), or `null` (no timer: birds, dimmed tiles).
- `timer_epoch`: unix seconds of the moment the timer counts to or from
  (closest approach, arrival, or first seen). For `cpa`, this is
  `last_seen + closest_approach_s(data)` so it stays correct between updates.
- `ended_epoch` on dimmed (last-pass) tiles: when it ended, for "m:ss ago".

Also: next-up aircraft get `eta_epoch`, next-up trains get `due_epoch`,
satellite passes get `start_epoch` and `end_epoch`, `sun.next_event` gets
`at_epoch`. The client renders every countdown from these, once a second,
using its clock offset from `hello.now`.

### Client

`board/render/kiosk.html` opens `new EventSource('/events' + (debug ? '?debug=1' : ''))`.
`hello` sets the clock offset and the `server_started` check (the existing
fetch-then-swap restart logic stays as is, driven by `server_started` from
`hello`/`state`). `state` replaces the whole model; a section event replaces
that key in the model; after either, `render(model)`. A separate 1 s interval
updates only the timer and countdown text from the epochs (the existing
`.timer[data-key]` elements, the `ago` lines, the Next up minute counts and
the strip's "in N min"); it never rebuilds markup.

Polling `/state.json` remains only as a fallback: if `EventSource` is
undefined, or the stream has errored and not recovered for 30 s, poll every
5 s until a stream connects again.

Nothing else on the page changes. ES2017 only (`npx acorn --ecma2017` on the
script must pass). No frameworks.

### Debug page

`board/render/web.html` keeps polling `/state.json` (it is a developer page);
optional to move it to the stream with `?debug=1`.

## Packaging note (Pi)

Nothing new to install: Python plus the existing `requirements.txt`, a
systemd unit (`docs/PI-SETUP.md`). No Node, no build step. The https listener
needs `openssl` on the Pi, which Raspberry Pi OS ships.
