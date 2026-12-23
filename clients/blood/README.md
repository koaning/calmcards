# CalmCards desktop app (experimental, Blood)

A native desktop app for reviewing your CalmCards, written in [Blood](https://github.com/anomalyco/blood).
It is the desktop counterpart of the web app's review page: open it, enter your server and API key
once, and review your due cards in a window of its own.

It is built on Blood's `pkg/ui` (window and drawing), `pkg/http` (the `/api/v1` calls) and `pkg/image` (decoding card
images). It is an exploration of Blood, not a replacement for the web app or the
[LÖVE client](../love2d/README.md).

What it does:

- asks for your server URL and API key on first start, saves them, and lets you change them
  later under **Settings** (`S`);
- lists your tags ("All due cards" first) and opens a deck of due cards;
- shows each card's front, then its back, with `**bold**` spans in bold and the card's hosted
  images (`/api/v1/media/<hash>?variant=device`) above the text;
- rates cards Again / Hard / Good / Easy (FSRS on the server); Again puts the card back at the
  end of this session, like the LÖVE client;
- flags and unflags cards;
- leaves out cards that need a browser (maths, chord diagrams, raw HTML) and says how many.

> [!WARNING]
> HTTPS goes through Blood's own `pkg/tls`, which is **pre-alpha and unaudited**. Use it to try
> things out, not as the way you reach a production server. The client prints a reminder on
> start when the server is `https://`, and shows one in its header and in Settings.

## Run it locally (quick start)

On a Mac with Apple Silicon (macOS 15+), from the repository root:

```bash
xcode-select --install          # Clang, if you don't have it yet
# Install Blood 0.0.19+: download, read, then run the installer from
# https://github.com/anomalyco/blood (tools/install/install.sh); it installs into ~/.blood
~/.blood/bin/blood --version    # blood 0.0.19 or newer
make blood-demo                 # builds the client, starts the sample server, opens the window
```

The first build fetches the pinned Blood packages and takes a minute or so; later runs are quick.
Press `Enter` to open "All due cards", `Space` to flip, `1`–`4` to rate, `F` to flag and `Esc`
to quit. Closing the window also stops the sample server.

To review your own cards instead, run `make blood`: the app opens on a **Connect to CalmCards**
screen where you type your server URL and paste an API key (create one on your profile page in
the web app), then press `Enter`. `make test-blood` runs the headless tests; it needs no window.

On Linux, see the window requirements below first (`make test-blood` works without them).

## Requirements

- **Blood 0.0.19 or newer.** The scripts use `blood` from `PATH`, else `~/.blood/bin/blood`
  (override with `BLOOD_BIN`).
- **Clang 16 or newer** for native builds. When `BLOOD_CC` is unset the scripts pick `clang`, or
  else the newest of `clang-19`, `clang-18`, `clang-17`, `clang-16`.
- **To open a window:**
  - macOS on Apple Silicon (Metal/AppKit) and Windows (D3D12/Win32) work out of the box.
  - Linux needs Wayland or X11, [`wgpu-native`](https://github.com/gfx-rs/wgpu-native) (v29, in
    `/usr/local/{include/webgpu,lib}`), a Vulkan driver, and HarfBuzz, FreeType and Fontconfig
    (plus their `-dev` headers, and `libxkbcommon`/`libxcb`/`libwayland` dev packages). Without
    them `blood build` still succeeds, since `pkg/ui` marks those libraries optional, but the
    window cannot open.
- **Tests need none of that:** `make test-blood` runs everything headless (no window, no GPU, no
  network) on any platform Blood supports.

### Linux compiler shim

On Linux the scripts run Clang through [`tools/clang`](tools/clang). When the desktop headers
are installed, `pkg/ui`'s Linux host records its libraries with a one-line inline-asm directive,
but Blood 0.0.19 compiles package C code with `-fno-gnu-inline-asm`, so the build fails on exactly
the machines that can show a window. The shim swaps that one flag back. It is used only through
`make` and the scripts here; running `blood` by hand on such a machine needs
`BLOOD_REAL_CC=clang-19 BLOOD_CC=$PWD/tools/clang`.

## Running

Against the local demo server (the same sample cards as `make love-demo`, including two card
images; no account needed):

```bash
make blood-demo          # DEMO_PORT=18082 by default
```

Against your own server:

```bash
make blood
```

Both build `clients/blood/calmcards-blood` (gitignored) and start it.

## Settings

The first start shows **Connect to CalmCards**: a *Server URL* field (`http://` or `https://`) and
an *API key* field (leave it empty for a server that needs none). `Enter` or **Save and connect**
checks the URL, saves both and loads your decks; `Esc` quits. Later, **Settings (S)** in the header
(or on an error screen, e.g. after a 401 for a wrong key) opens the same form filled in, with the
saved key shown as dots and its last four characters until you press **Show**; `Esc` cancels.

The settings are saved as JSON, readable only by you (mode `0600`), at:

| Platform | File |
|---|---|
| Linux, macOS | `$XDG_CONFIG_HOME/calmcards/desktop.json`, else `~/.config/calmcards/desktop.json` |
| Windows | `%APPDATA%\CalmCards\desktop.json` |
| Anywhere | `CALMCARDS_BLOOD_SETTINGS`, when set, names the file instead |

The form shows the path it saves to. Delete the file to start over.

### Environment variables

Environment variables (also read from the repository's gitignored `.env` by `make blood`) still
work and win over the saved settings when the app starts, which is handy for scripts:

| Variable | Meaning |
|---|---|
| `CALMCARDS_URL` | Your server, e.g. `https://cards.example.com` (a trailing `/` is fine). Overrides the saved URL and key. |
| `CALMCARDS_API_KEY` | An API key from your profile page (sent as `Authorization: Bearer`). |
| `CALMCARDS_TAGS` | A tag to preselect in the deck list. |
| `CALMCARDS_LIMIT` | Cards per deck, 1 to 200 (default 20). |
| `CALMCARDS_DEMO_URL` | Set by `run-demo.sh`: use this demo server, without a key. Wins over `CALMCARDS_URL`. |

`CALMCARDS_TAGS` and `CALMCARDS_LIMIT` also apply to a server from the saved settings.

## Keys

| Screen | Keys |
|---|---|
| Settings | `Tab`/click to move between fields, `Enter` save and connect, `Esc` cancel (quit on first start) |
| Decks | `↑`/`↓` choose, `Enter`/`Space` open (or click), `R` refresh, `S` settings, `Esc` quit |
| Card front | `Space`/`Enter` show the answer, `F` flag, `R`/`Backspace`/`Esc` back to the decks |
| Card back | `1` Again, `2` Hard, `3` Good, `4` Easy; `←`/`→` move the selection (Good first), `Space`/`Enter` rate; `F`, `R` as above |
| All caught up | `Enter`/`Space`/`R` choose another deck, or click Check again; `S` settings |
| Error | `Enter`/`Space` retry, `R`/`Backspace` back to the decks (once tags loaded), `S` settings, `Esc` quit |

A rating or flag that fails to save shows a banner over the card instead of leaving the review.

## Card images

Images listed in a card's `images` are downloaded as the device variant (at most 640x480) on a
background worker, decoded there with `pkg/image`, and uploaded to the GPU when they arrive. Until
then the card shows a box of the image's final size with "Loading image...", so the text doesn't
jump; an image that cannot be loaded shows "Image unavailable". The current and the next card's
images are kept; textures are released when you move past a card, change decks or quit. Images sit
on a framed mat so white-background diagrams stay visible on the dark card.

## Logo and fonts

The app looks like the web app: the CalmCards logo sits next to the name in the header and above
the settings and loading screens, and text is set in Inter, the web app's typeface. Both ship in
`assets/`:

- `assets/fonts/Inter-{Regular,Medium,SemiBold,Bold}.ttf`, the static TTFs of Inter 4.1 (SIL Open
  Font License, `assets/fonts/LICENSE.txt`), registered as `pkg/ui`'s app font slots
  (`ui.FACE_USER` and up) once the window opens;
- `assets/logo-white-{64,128}.png`, rendered from `static/icons/icon-white.svg` by
  `make build-icons` (`pkg/ui` can't draw SVG).

The app finds `assets/` next to its binary (`CALMCARDS_BLOOD_ASSETS` overrides that). If a font is
missing it says so on stderr and falls back to the system font; a missing logo is left out.

## How it is put together

| File | What it does |
|---|---|
| `config.blood` | Environment settings, URL percent-encoding, HTTPS detection |
| `settings.blood` | The saved settings file (path, load, owner-only save), URL checks, env-vs-saved precedence |
| `model.blood` | `std.Json` shapes for `/api/v1`, side text and image helpers |
| `api.blood` | `fetch_tags`, `fetch_due`, `rate_card`, `set_flag`, `fetch_image` over `http.Client`, with `ApiError` |
| `rich_text.blood` | `**bold**` parsing, word wrap, `fit_image_size` |
| `worker.blood` | Background worker: `NetReq` in, `NetEvent` out over `std.sync.Channel` |
| `app.blood` | The session state machine (`Screen`, `Msg`, `update`, image table) |
| `view.blood` | The `pkg/ui` screens |
| `brand.blood` | Inter's face slots and the logo: finding `assets/`, registering fonts, uploading the PNGs |
| `main.blood` | Wires the host, worker and `ui.app.Runner`; GPU uploads and releases |

The UI thread never waits on the network: `update` queues requests, `main` hands them to the
worker, and while any are in flight a 30 ms timer wakes the loop to collect the answers (when
nothing is in flight the client sleeps until you press a key).

## Tests

```bash
make test-blood          # blood check, blood test, blood lint (headless)
```

`*_tests.blood` cover config parsing, the settings file and form (typing a URL and key, saving,
masking, cancelling), JSON decoding (real and demo payloads), bold parsing and
wrapping, image sizing, the API client under `http.Client.Stub` (headers, query encoding, PNG
decoding, error mapping), the worker, and the screens rendered headless with keyboard and button
flows. `loopback_tests.blood` talks to a real `demo_server.py` when `CALMCARDS_LOOPBACK_URL` is set;
`tests/test_blood_client.py` does that as part of `make test` when Blood is installed.
