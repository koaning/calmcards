# CalmCards LÖVE client

This LÖVE game reviews due CalmCards on a handheld or a desktop. It talks
HTTPS to your CalmCards server (through the system `curl`, since LÖVE has no
TLS of its own) and sets itself up by QR pairing. The only thing it needs to
know is the server URL, and there is no built-in default.

## First start: telling it about your server

On first start the game shows a setup screen with a QR code and a 4-digit PIN.

1. Scan the QR code with a phone on the same Wi-Fi (or open the address shown
   under it in any browser on that network).
2. Enter your server URL, e.g. `https://cards.example.com`.
3. Save. The game restarts and shows a pairing code for that server.

The page optionally takes an API key too. Leaving it empty and pairing is the
safer route: the setup page is plain HTTP on your local network, while pairing
hands the key over your server's HTTPS connection.

How it stays safe: the setup server (`lovegame/setup_server.lua`, the same
pattern as Geyser's upload server) runs only while the setup screen is open.
Only someone who can see the screen can use it: the PIN changes every 15
seconds, a wrong guess pauses PIN checks for 2 seconds, and only a browser that
sent the right PIN gets the session key needed to save. The settings land in
`server.json` in the LÖVE save directory.

To switch servers later, choose **Settings → Change server** in the tag picker,
or press **Y** on the pairing and connection-error screens. Changing to a
different server forgets the old key, queue and caches.

Alternatively, skip the setup page entirely:

- `CALMCARDS_URL` in the environment (it wins over everything, and disables
  Change server), or
- `url = https://cards.example.com` in `config.txt` next to `main.lua`
  (see `lovegame/config.example.txt`).

Ratings and flag changes are written to a local queue before they are sent. If
Wi-Fi disappears, the cached deck remains usable and queued changes are
replayed in order once the server is reachable again.

## Pairing

When the game starts without an API key it shows a pairing screen: a QR code
for the server's pair page and the same code in large text.

1. Scan the QR code with your phone.
2. Log in to CalmCards.
3. Approve the device. The handheld picks up its new API key within a few
   seconds and opens the tag picker.

The key is saved as `pairing.json` in the LÖVE save directory, together with
the server URL it belongs to, and is reused on the next start. If the code
expires or the request is denied, press A for a new code. Offline, the screen
retries every few seconds.

To unpair, choose **Settings** at the bottom of the tag picker, then
**Unpair this device**. This deletes the saved key and the cached decks,
tags, and unsynced ratings, then shows a fresh code. If the key is revoked
on the server, the next rejected request does the same automatically.

The client uses these endpoints:

| Request | Reply |
| --- | --- |
| `POST /api/v1/pair` `{"device_name": "..."}` | `200 {"code", "device_token", "pair_url", "expires_in", "interval"}` |
| `POST /api/v1/pair/poll` `{"device_token": "..."}` | `202 pending`, `200 {"status": "approved", "api_key"}`, `403 denied`, `410 expired` |

It polls every `interval` seconds and also treats the code as expired after
`expires_in` seconds. Set `CALMCARDS_DEVICE_NAME` to override the device name
it sends.

### Where the key comes from

The first match wins:

1. `CALMCARDS_DEMO_URL` (demo server, no key needed).
2. `CALMCARDS_URL`, with `CALMCARDS_API_KEY` if set. Without a key, the game
   pairs against that URL.
3. `server.json` from the setup page: its `url` and optional `api_key`.
4. `config.txt`: its `url` and optional `api_key`. A missing `api_key` (or
   the `rc_replace_with_your_api_key` placeholder) means pairing.
5. The key saved by pairing, if it was issued by the same URL.
6. Otherwise, the pairing screen. Without any URL, the setup screen.

**Settings** offers **Change server** unless `CALMCARDS_URL` pins it, and
**Unpair this device** for keys that came from pairing. Keys from the
environment, the setup page or `config.txt` are managed by hand.

## PortMaster requirements

- MustardOS 2601 Jacaranda or newer.
- PortMaster installed and up to date. The port uses its shared LÖVE 11.5
  runtime and standard controller/platform setup.
- `curl`, included with Jacaranda.
- Wi-Fi, and a CalmCards server reachable over HTTPS.

## Install or update

On the active storage card:

- copy `CalmCards.sh` and `lovegame/` into `ports/calmcards`;
- put a second copy of `CalmCards.sh` in `ROMS/PORTS`;
- optionally, to skip the setup screen, add `ports/calmcards/lovegame/config.txt`
  with your `url` (and an `api_key` to skip pairing too), following
  `lovegame/config.example.txt`.

Launch it from **Explore Content → Ports → CalmCards**. The game asks for the
server on first start unless `config.txt` sets it, then shows the pairing
code. If Ports has not been assigned yet, assign the folder to
**External → Ports** and refresh the content list. To update, copy the files
again; pairing, caches and queued ratings live in `ports/calmcards/conf`, which
copying the game files does not touch.

The port log is `ports/calmcards/log.txt` on the active storage card.

## Card images

Images dropped into a card in the web editor show on the handheld above the
card text. When a deck loads, the game downloads each image's device variant
(a PNG or JPEG of at most 640×480) through the background network thread and
caches it by hash in the save directory, under `images/`. Reviews then work
offline. The cache entry is the file curl writes, never a Lua string, so
binary data arrives intact. An image that can't be downloaded or decoded
shows a small "Image unavailable" chip; nothing crashes. Unpairing clears the
cache.

## Controls

| Control | Action |
| --- | --- |
| A | Show the answer; confirm the selected rating |
| D-pad left/right | Select Again, Hard, Good, or Easy |
| D-pad up/down | Scroll a long card |
| R1 (right shoulder) | Flag or unflag the card (shown top right, as on the web) |
| Start | Return to the tag picker |
| B | Back out of Settings or the unpair confirmation |
| Select | Quit |

On a keyboard, use A/Space/Enter, arrows, `1`–`4`, `F` to flag, `R`,
Backspace for B, and Escape.

At startup, choose **All due cards** or one of the tags attached to your cards.
The selected tag filters the due-card request, and each review card displays its
own tags above the prompt.

## Logo and fonts

The game uses the web app's logo and typeface. LÖVE can't load SVG, so
`make build-icons` renders `static/icons/icon-{white,black}.svg` to
`lovegame/logo-*.png` at each size the game draws. The fonts are static Inter
TTFs (`font.ttf` Bold, `font_regular.ttf` Medium; see
`lovegame/FONTS_LICENSE.txt`).

## Store art

The Geyser store draws each game as a cartridge with a square screen window,
so a 4:3 screenshot loses its edges there. `screenshots/cover.png` is a square
cover made for that window, drawn by `coverart/main.lua` with the game's own
palette, fonts, and widgets. `screenshots/` also holds 640×480 captures of the
tag picker, a question, its answer, and the pairing screen for the store's web
page backdrops. Regenerate them all (headless via `xvfb-run` when there is no
display) with:

```sh
clients/love2d/screenshots.sh
```

The captures use the demo server, so they never show real cards. Neither
`coverart/` nor `screenshots/` is packed into the cart.

## Desktop runs

Run a disposable mock API with three sample cards and launch the desktop LÖVE
client:

```sh
make love-demo
```

The demo does not read `.env`, use the production API key, or contact the VM.
The mock server stops when the LÖVE window closes.

To walk through QR pairing against the mock server, run:

```sh
make love-demo-pair
```

The client starts unpaired, and the mock server approves the request after a
few polls. The paired key goes into a temporary save directory that is deleted
on exit. Pass extra `demo_server.py` flags with `DEMO_PAIR_ARGS`:

```sh
DEMO_PAIR_ARGS="--pair-outcome deny" make love-demo-pair     # denied screen
DEMO_PAIR_ARGS="--pair-outcome expire" make love-demo-pair   # expired screen
DEMO_PAIR_ARGS="--pair-outcome manual" make love-demo-pair   # wait for approval
curl http://127.0.0.1:18081/pair/approve                     # ...then approve
curl http://127.0.0.1:18081/pair/revoke                      # revoke the key
```

`/pair/deny` denies by hand. Both default to the newest request; add
`?code=ABCD-1234` to target a specific one.

To review real cards, set `CALMCARDS_URL` (and optionally
`CALMCARDS_API_KEY`) in the root `.env` and run:

```sh
make love
```

Without a key the desktop client pairs by QR code like the handheld. To run
it without `make`, copy `lovegame/config.example.txt` to the ignored
`lovegame/config.txt`, set `url`, and run `love clients/love2d/lovegame`.

On the handheld, cached cards and the offline queue live under the port's
`conf/love/calmcards` directory.
