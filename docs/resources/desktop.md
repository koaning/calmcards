---
title: Desktop app
blurb: Review due cards in a native desktop window on macOS, Windows or Linux.
---

# Desktop app

Besides the web app, CalmCards has a native desktop app for reviewing: `clients/blood` in the repository. It opens in a window of its own, with the web app's logo and typeface (Inter), talks to your server over the [API](/docs/api), and does everything from the keyboard: pick a deck, flip cards (with **bold** text and card images), rate them Again / Hard / Good / Easy, and flag them.

It is experimental and written in [Blood](https://github.com/anomalyco/blood), a young programming language. Blood's HTTPS support is pre-alpha and unaudited, so don't rely on it for a production server yet.

## Install and start

You need Blood 0.0.19 or newer and Clang 16 or newer. A window opens out of the box on macOS (Apple Silicon) and Windows; Linux needs Wayland or X11, `wgpu-native`, HarfBuzz and FreeType. From a checkout of the repository:

<terminal title="Desktop app">
make blood
</terminal>

To try it first against sample cards, with no server or account:

<terminal title="Desktop demo">
make blood-demo
</terminal>

## Connect to your server

The first start asks for two things:

1. **Server URL**, e.g. `https://cards.example.com`.
2. **API key**: create one on your **Profile** page in the web app and paste it in. Leave it empty for a server that needs no key.

Press `Enter` (or **Save and connect**) and your decks load. The app remembers both, so the next start goes straight to your decks. To change them later, press `S` or click **Settings** in the header; the saved key shows as dots until you press **Show**.

The settings are saved to `~/.config/calmcards/desktop.json` (on Windows, `%APPDATA%\CalmCards\desktop.json`), readable only by you. `CALMCARDS_URL` and `CALMCARDS_API_KEY` in the environment still work, and win over the saved settings.

## Keys

| Key | Action |
| --- | --- |
| `↑` / `↓`, `Enter` | Choose and open a deck |
| `Space` / `Enter` | Show the answer; rate with the selected button |
| `1` `2` `3` `4` | Again, Hard, Good, Easy |
| `←` / `→` | Move the rating selection |
| `F` | Flag or unflag the card |
| `R` | Back to the decks (refresh on the deck list) |
| `S` | Settings |
| `Esc` | Back, cancel or quit |

Cards that need a browser (maths, chord diagrams, raw HTML) are left out, and the app says how many. More detail is in the [client guide](https://github.com/koaning/calmcards/blob/main/clients/blood/README.md).
