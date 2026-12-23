---
title: Handheld client
blurb: Review due cards offline on a PortMaster / LÖVE handheld or desktop.
---

# Handheld client

The LÖVE client in `clients/love2d` reviews due cards on a Linux handheld (PortMaster on MustardOS) or on a desktop. It talks HTTPS to your CalmCards server and queues ratings locally when Wi-Fi is unavailable.

## Install on a handheld

With MustardOS 2601+ and PortMaster installed on the device, copy `CalmCards.sh` and `lovegame/` from `clients/love2d` into `ports/calmcards` on the SD card, and put a second copy of `CalmCards.sh` in `ROMS/PORTS`.

Launch from **Explore Content &rarr; Ports &rarr; CalmCards**. First start shows a local QR code and 4-digit PIN so you can enter your server URL from a phone browser instead of typing on a D-pad.

## QR pairing

When started without an API key, the client displays a QR code for your server's pair page:

1. Scan the QR code with your phone.
2. Log in to CalmCards.
3. Approve the device.

The issued key is saved locally. Ratings and flag changes are queued on disk first and replayed in order once Wi-Fi returns; dropped card images cache automatically at up to 640&times;480.

## Controls

| Control | Action |
| --- | --- |
| `A` | Show answer; confirm selected rating |
| D-pad left / right | Select Again, Hard, Good, or Easy |
| D-pad up / down | Scroll a long card |
| `R1` | Flag or unflag the card |
| `Start` | Return to the tag picker |
| `Select` | Quit |

## Desktop demo

For a native desktop window instead, see the [Desktop app](/docs/desktop). To try the LÖVE client on a desktop against a disposable local mock server with sample cards:

<terminal title="Desktop demo">
make love-demo
</terminal>
