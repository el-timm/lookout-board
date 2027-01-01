# Recognise the place by its network, and switch from the kiosk

Written and built 2027-01-01. Built as planned, with one addition found in the
test: a notice set or cleared by a tap is pushed to the screens at once (the
state bumps its version) instead of riding the loop's next pass, and the
Follow-a-flight button lifts above the bar. Proven on a scratch board with
LOOKOUT_NETID: new network with a kiosk tap and a stubbed device location,
lake network learned, automatic switch home, ask mode with Switch, hotspot
(no notice), dismiss, and the CA-signed https certificate.

## Context

The board now keeps settings per place, but changing place is still a trip to
the settings page: type or tap a location there, on an https page, on a
device that may not be the iPad on the wall. Coming home from the lake the
board sat on "Lake house" until someone did that. The owner wants the board
to notice where it is and either switch or ask, with the answer a tap on the
kiosk, and a new place to default to "use this device's location".

Decisions taken with the owner (2027-01-01): a network it knows as Home
switches automatically; any other known place asks on the kiosk first; at a
new place the kiosk offers the device's location, which means the kiosk must
be served over https, because browsers share a location only with a secure
page.

How a place is recognised: the router it is behind. On both machines the
default gateway's hardware address is readable (`ip neigh` on the Pi, `arp`
on the Mac; the home router reads the same address from both), and on the Pi
the Wi-Fi name as well. A place remembers the networks it was confirmed on;
matching is by any shared identifier. The board's own hotspot has no gateway
and so never matches anything.

## What the user sees

- **Back at Home:** the board moves by itself within a minute of the network
  coming up and the kiosk shows "Moved to Home" in a banner for a minute.
- **At another saved place:** a banner "Looks like you are at Lake house.
  Switch?" with Switch and Not now. Switch moves the board and learns the
  network; Not now hides the banner until the network changes, and the
  Location page keeps the suggestion.
- **Somewhere new** (a network no saved place knows, and not one the current
  place knows): a banner "New network. Where is the board?" with three
  buttons: Use this device's location (the kiosk asks the iPad and moves the
  board, the roaming place as before), We are at Lake house (learn this
  network for the current place, no move), Not now.
- **The Location page** shows the same suggestion with the same buttons, a
  card to trust the board's certificate on a tablet, and each saved place
  lists the networks it knows.

Learning is only ever from a confirmed move or an explicit "we are at":
never from mere presence, so a board that boots on the wrong place cannot
teach that place the wrong network. Today that means the first banner at
home will be the "new network" one; one tap on "Use this device's location"
matches Home by coordinates, moves there and learns the home router.

## Changes

### `board/netid.py` (new)

`fingerprint() -> list[str]`: identifiers of the network the board is on now,
e.g. `["gw:aa:bb:cc:dd:ee:ff", "ssid:HomeWifi"]`, empty when there is no
default route (hotspot mode, no network). Linux: `ip -4 route show default`
for the gateway and interface, `ip neigh show <gw>` for its address, `nmcli
-t -f ACTIVE,SSID dev wifi` for the name when the route is on Wi-Fi. macOS:
`ipconfig getoption en0 router` and `arp -n`, no SSID (redacted by the OS).
Every call is a short subprocess with a timeout; failures give `[]`. The
environment variable `LOOKOUT_NETID` (comma-separated) overrides the result,
for tests and the scratch board. Cached for 30 seconds.

### `board/places.py`

- Entries gain `networks: [str]`. `learn(doc, entry, ids)` merges ids into
  it. `match(entries, ids)` returns the saved place sharing an identifier
  (saved places before the roaming one), else None.
- `arrive()` learns the current fingerprint into the destination entry (the
  move is the confirmation). `remember()` does not learn.
- `move(cfg, address, source="typed", name="", ids=None) -> str`: the
  discover, apply, reload and banner-text logic lifted out of the web
  handler's `_move` (board/render/web.py), so the main loop, the kiosk
  routes and the settings page all move the board the same way. The handler
  keeps a two-line wrapper.

### `board/placewatch.py` (new)

`PlaceWatch(cfg, state)` with `tick(now)` called from the main loop every
pass but doing work at most once a minute: read the fingerprint, find the
current place (by coordinates, `places.find`), then:

1. Fingerprint empty, or shared with the current place: clear any notice.
2. Matches another saved place: if that place is the home place and
   `location.auto_switch` allows, call `places.move()` to its coordinates
   with its name, then post a plain notice "Moved to Home" that clears
   itself after 60 s; otherwise post the "switch?" notice.
3. Matches nothing: post the "new network" notice, unless the same
   fingerprint was dismissed.

A notice is `{"id": <fingerprint key>, "kind": "switch"|"new"|"moved",
"text", "place": <name or null>, "actions": [{"label", "post", "fields"}]}`,
kept on `state` and published as `env["notice"]` (`SSE_ENV_KEYS` in
web.py gains `notice`). Dismissals are a set of fingerprint keys on `state`,
in memory; a reboot asks again, which is right.

Settings, on the Location dataclass (`board/config.py`, so older code
ignores them through `_known`): `location.auto_switch` with choices `home`
(default), `all`, `ask`, `off`, and `location.home_place` (text, default
"Home"): the saved place allowed to switch without asking. Both rows on the
Location page through TUNABLES and ADMIN_PAGES, with help text.

### Routes (`board/render/web.py`)

- `POST /admin/places/switch` (name): `places.move()` to the place, clear the
  notice. `POST /admin/places/here` (name): learn the current fingerprint
  into that place, clear the notice. `POST /admin/notice/dismiss` (id): add
  to the dismissed set. `POST /admin/move` unchanged; the kiosk uses it with
  `source=device`.
- The kiosk's fetches are same-origin, so these need nothing new for CORS.

### Kiosk (`board/render/kiosk.html`)

- A notice bar fixed at the bottom of the board (above the mentions strip),
  sized in px from `layout()` like everything else, with large buttons for
  Guided Access. Rendered from `env.notice`; absent means hidden. Button
  taps `fetch()` POST the action; the "device location" action runs
  `navigator.geolocation.getCurrentPosition` and POSTs `/admin/move` with
  `source=device` (and no name), then shows "Moving the board..." until the
  next push replaces the notice. When `window.isSecureContext` is false (the
  http icon) the button instead opens `https://<host>:<tls port>/kiosk`, so
  an un-migrated tablet still gets there.
- ES2017 only; the acorn check as before.

### Https for the kiosk: a certificate the iPad can trust

The current certificate is self-signed per board (`board/render/web.py`
around line 105) and iOS refuses a home-screen web app on an untrusted
certificate, so the kiosk icon cannot simply be re-added from https.

- On first use generate a tiny CA (`.cache/tls/ca.pem`, `ca.key`, 10 years)
  and a leaf signed by it (`cert.pem`, `key.pem`, 800 days, SANs: the
  hostname, `<hostname>.local`, `localhost`, `10.42.0.1`), with the same
  `openssl` calls the code already uses. Regenerate the leaf when the SAN
  list changes (hostname) or it is within 30 days of expiry. The TLS server
  serves the leaf as now.
- `GET /ca.crt` serves the CA certificate as `application/x-x509-ca-cert`.
- The Location page gains a "Trust this board on a tablet" card: the https
  kiosk address, a link to `/ca.crt`, and the iPad steps in order: open the
  link in Safari, allow the profile, Settings > Profile Downloaded > Install,
  then Settings > General > About > Certificate Trust Settings and switch the
  Lookout board CA on, then add the https kiosk address to the home screen.
  The home page's QR code keeps pointing at http; the card is the path for
  the tablet that needs the location button.
- docs/PI-SETUP.md section 6 (Tablet) gets the same steps.

### Settings page

`places_section()` lists each place's known networks in small type (the
Wi-Fi name when known, else "router ...:3c:95") with a "Forget network"
control per entry, and shows the current fingerprint's verdict line at the
top: "This network is Home's", "This network matches Lake house: Switch",
or "This network is new to the board" with the same three buttons as the
kiosk. `board_status()` adds the verdict for the home page's Where card.

### Strings, docs

New sentences through `t()`, `scripts/lang.py extract` and `derive en-GB`.
README's "The board travels" paragraph gains two sentences on recognition.
This plan to `docs/completed/` when done.

## Verification

1. `board/netid.py` alone on the Mac and on the Pi: prints the gateway id
   (and the SSID on the Pi); with `LOOKOUT_NETID=gw:test` prints that.
2. Scratch board on port 8090 from a config copy with `LOOKOUT_NETID` set,
   updates off, receivers empty:
   - `gw:home` with no networks learned anywhere: the "new network" banner
     appears in the stream and on the kiosk (Playwright, `/kiosk` with a
     stubbed geolocation via `context.grantPermissions` and
     `setGeolocation` to the home coordinates shifted 200 m): tap "Use this
     device's location", expect "Back at Home", Home's networks now hold
     `gw:home`, the banner gone.
   - Restart with `gw:lake`: the new-network banner; tap "We are at Home"
     is wrong here, so instead tap the location button with the geolocation
     stubbed to the lake: "Saved as"/roaming per the earlier test, Lake house
     learns `gw:lake`.
   - Restart with `gw:home` while the config says Lake house: with
     `auto_switch: home` the board moves itself within a minute and the
     "Moved to Home" banner shows; with `ask` the switch banner shows and
     Switch moves it; Not now hides it and the Location page still offers it.
   - Hotspot mode (`LOOKOUT_NETID=` empty): no banner.
3. Https: `curl --cacert .cache/tls/ca.pem https://localhost:8099/kiosk`
   succeeds; `/ca.crt` downloads; the leaf's SANs list the hostname and
   `.local` name.
4. On the iPad, once, with the owner: install the CA profile, trust it, add
   the https kiosk to the home screen, open it, confirm the location button
   asks for permission in place.
5. The checks CI runs: ruff, 3.11 compileall, imports, `lang.py check`, plus
   the acorn ES2017 parse of the kiosk.

## Files

- `board/netid.py`, `board/placewatch.py`: new.
- `board/places.py`: `networks`, `learn`, `match`, `move`.
- `board/config.py`: `auto_switch`, `home_place` on Location, their rows.
- `board/main.py`: the watch's tick and `env["notice"]`.
- `board/state.py`: notice and dismissals.
- `board/render/web.py`: the four routes, `/ca.crt`, the CA-signed
  certificate, `notice` in `SSE_ENV_KEYS`.
- `board/render/kiosk.html`: the notice bar and its actions.
- `board/render/admin.py`: the verdict line, networks per place, the trust
  card.
- `docs/PI-SETUP.md`, `README.md`, the language packs.
