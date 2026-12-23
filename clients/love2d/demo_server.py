"""Disposable local API used by ``make love-demo`` and ``make love-demo-pair``.

With ``--pairing`` the server also fakes the device pairing endpoints:

- ``POST /api/v1/pair`` hands out a code and device token;
- ``POST /api/v1/pair/poll`` answers pending until the request is resolved;
- ``GET /pair/approve?code=...`` or ``/pair/deny?code=...`` resolve it by hand
  (``code=latest`` targets the newest request);
- ``--pair-outcome`` resolves requests automatically after ``--approve-after``
  polls (``approve``, ``deny``, ``expire``, or ``manual`` to wait for a URL hit);
- ``GET /pair/revoke`` invalidates every issued key so the client must re-pair.

In pairing mode the review endpoints require one of the issued keys.

The first card carries images (``demo_media/*.png``), served like the real
``GET /api/v1/media/<sha256>?variant=device``.
"""

import argparse
import hashlib
import json
import re
import secrets
import struct
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

MEDIA_DIR = Path(__file__).resolve().parent / "demo_media"


def _load_media():
    """Return {sha256: png_bytes} plus {filename: image entry} for the demo images."""
    blobs, entries = {}, {}
    for path in sorted(MEDIA_DIR.glob("*.png")):
        data = path.read_bytes()
        width, height = struct.unpack(">II", data[16:24])  # PNG IHDR
        sha = hashlib.sha256(data).hexdigest()
        blobs[sha] = data
        entries[path.name] = {"hash": sha, "width": width, "height": height}
    return blobs, entries


MEDIA, _IMAGES = _load_media()

CARDS = [
    {
        "card_uuid": "demo-image",
        "front_text": "Which **planet** is this?",
        "back_text": "**Saturn**: the ringed gas giant, about **nine times** wider than Earth.",
        "images": [
            {"side": "front", **_IMAGES["saturn.png"]},
            {"side": "back", **_IMAGES["saturn-vs-earth.png"]},
        ],
        "tags": ["demo", "images"],
    },
    {
        "card_uuid": "demo-ssh",
        "front_text": "What protects the handheld connection?",
        "back_text": "HTTPS to your server, with a key issued by QR pairing.",
        "tags": ["demo", "device"],
        "flagged": True,
    },
    {
        "card_uuid": "demo-fsrs",
        "front_text": "What schedules the next review?",
        "back_text": "The same FSRS scheduler used by the web app.",
        "tags": ["demo", "learning"],
    },
    {
        "card_uuid": "demo-offline",
        "front_text": "What happens when Wi-Fi disappears?",
        "back_text": "Ratings stay queued locally until the connection returns.",
        "tags": ["demo", "offline"],
    },
]


class Pairing:
    """In-memory pairing requests for the demo server."""

    def __init__(self, outcome="approve", approve_after=3, expires_in=600, interval=2):
        self.outcome = outcome
        self.approve_after = approve_after
        self.expires_in = expires_in
        self.interval = interval
        self.requests = {}  # device_token -> request dict
        self.keys = set()
        self.lock = threading.Lock()

    def start(self, base_url, device_name):
        alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ"
        code = "".join(secrets.choice(alphabet) for _ in range(4)) + "-" + f"{secrets.randbelow(10000):04d}"
        token = secrets.token_urlsafe(24)
        with self.lock:
            self.requests[token] = {
                "code": code,
                "device_name": device_name,
                "status": "pending",
                "polls": 0,
                "created": time.monotonic(),
                "api_key": None,
            }
        return {
            "code": code,
            "device_token": token,
            "pair_url": f"{base_url}/pair?code={code}",
            "expires_in": self.expires_in,
            "interval": self.interval,
        }

    def _find(self, code):
        if code == "latest":
            return max(self.requests.values(), key=lambda r: r["created"], default=None)
        return next((r for r in self.requests.values() if r["code"] == code), None)

    def resolve(self, code, status):
        with self.lock:
            request = self._find(code)
            if request is None or request["status"] != "pending":
                return False
            request["status"] = status
            return True

    def poll(self, token):
        """Return (http_status, payload) for one poll."""
        with self.lock:
            request = self.requests.get(token)
            if request is None:
                return 404, {"error": "Unknown device token"}
            request["polls"] += 1
            expired = time.monotonic() - request["created"] > self.expires_in
            if request["status"] == "pending":
                if expired:
                    request["status"] = "expired"
                elif self.outcome != "manual" and request["polls"] >= self.approve_after:
                    request["status"] = {"approve": "approved", "deny": "denied", "expire": "expired"}[self.outcome]
            status = request["status"]
            if status == "pending":
                return 202, {"status": "pending"}
            if status == "approved":
                if request["api_key"] is not None:
                    # The key is delivered exactly once.
                    return 410, {"status": "expired"}
                request["api_key"] = "rc_demo_" + secrets.token_hex(8)
                self.keys.add(request["api_key"])
                return 200, {"status": "approved", "api_key": request["api_key"]}
            if status == "denied":
                return 403, {"status": "denied"}
            return 410, {"status": "expired"}

    def authorized(self, header):
        with self.lock:
            return header.removeprefix("Bearer ").strip() in self.keys

    def revoke(self):
        with self.lock:
            self.keys.clear()


class DemoHandler(BaseHTTPRequestHandler):
    reviewed = set()
    pairing = None

    def send_json(self, status, payload):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        content_length = int(self.headers.get("Content-Length", "0"))
        return json.loads(self.rfile.read(content_length) or b"{}")

    def base_url(self):
        return f"http://{self.headers.get('Host', '127.0.0.1')}"

    def require_key(self):
        if self.pairing is None or self.pairing.authorized(self.headers.get("Authorization", "")):
            return True
        self.send_json(401, {"error": "Invalid API key"})
        return False

    def handle_pairing_get(self, path, query):
        code = query.get("code", ["latest"])[0]
        if path == "/pair":
            self.send_json(200, {"code": code, "hint": "GET /pair/approve?code=... or /pair/deny?code=..."})
        elif path in ("/pair/approve", "/pair/deny"):
            status = "approved" if path.endswith("approve") else "denied"
            ok = self.pairing.resolve(code, status)
            self.send_json(200 if ok else 404, {"code": code, "status": status if ok else "not pending"})
        elif path == "/pair/revoke":
            self.pairing.revoke()
            self.send_json(200, {"status": "revoked"})
        else:
            return False
        return True

    def do_GET(self):
        url = urlsplit(self.path)
        if self.path == "/health":
            self.send_json(200, {"status": "healthy"})
            return
        if self.pairing is not None and self.handle_pairing_get(url.path, parse_qs(url.query)):
            return
        if self.path.startswith("/api/") and not self.require_key():
            return
        if self.path == "/api/v1/tags.json":
            tags = sorted({tag for card in CARDS for tag in card["tags"]})
            self.send_json(200, {"tags": tags})
            return
        media = re.fullmatch(r"/api/v1/media/([0-9a-f]{64})", url.path)
        if media:
            data = MEDIA.get(media.group(1))
            if data is None:
                self.send_json(404, {"error": "Image not found"})
                return
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "private, max-age=31536000, immutable")
            self.end_headers()
            self.wfile.write(data)
            return
        if url.path == "/api/v1/review/due.json":
            # Like the real server: comma-separated, case-insensitive, a card needs every tag.
            wanted = {t.strip().lower() for t in ",".join(parse_qs(url.query).get("tags", [])).split(",") if t.strip()}
            cards = [
                card
                for card in CARDS
                if card["card_uuid"] not in self.reviewed and wanted <= {t.lower() for t in card["tags"]}
            ]
            self.send_json(200, {"cards": cards, "due_total": len(cards), "new_total": 0})
            return
        self.send_json(404, {"error": "Not found"})

    def do_POST(self):
        try:
            payload = self.read_json()
        except json.JSONDecodeError:
            self.send_json(400, {"error": "Invalid JSON"})
            return

        if self.pairing is not None and self.path == "/api/v1/pair":
            device_name = str(payload.get("device_name") or "Unnamed device")[:80]
            self.send_json(200, self.pairing.start(self.base_url(), device_name))
            return
        if self.pairing is not None and self.path == "/api/v1/pair/poll":
            status, body = self.pairing.poll(str(payload.get("device_token", "")))
            self.send_json(status, body)
            return

        match = re.fullmatch(r"/api/v1/review/([^/]+)\.json", self.path)
        if not match:
            self.send_json(404, {"error": "Not found"})
            return
        if not self.require_key():
            return
        if payload.get("rating") not in {"Again", "Hard", "Good", "Easy"}:
            self.send_json(400, {"error": "Invalid rating"})
            return

        card_uuid = match.group(1)
        card = next((item for item in CARDS if item["card_uuid"] == card_uuid), None)
        if card is None:
            self.send_json(404, {"error": "Card not found"})
            return
        self.reviewed.add(card_uuid)
        self.send_json(200, {"card": {**card, "last_rating": payload["rating"]}})

    def do_PATCH(self):
        match = re.fullmatch(r"/api/v1/cards/([^/]+)\.json", self.path)
        if not match:
            self.send_json(404, {"error": "Not found"})
            return
        if not self.require_key():
            return
        try:
            payload = self.read_json()
        except json.JSONDecodeError:
            self.send_json(400, {"error": "Invalid JSON"})
            return
        card = next((item for item in CARDS if item["card_uuid"] == match.group(1)), None)
        if card is None:
            self.send_json(404, {"error": "Card not found"})
            return
        if "flagged" in payload:
            card["flagged"] = bool(payload["flagged"])
        self.send_json(200, {"card": card})

    def log_message(self, _format, *_args):
        return


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=18081)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--pairing", action="store_true", help="fake the QR pairing endpoints")
    parser.add_argument(
        "--pair-outcome",
        choices=["approve", "deny", "expire", "manual"],
        default="approve",
        help="how pairing requests resolve on their own",
    )
    parser.add_argument("--approve-after", type=int, default=3, help="polls before the outcome applies")
    parser.add_argument("--pair-expires", type=int, default=600, help="seconds a pairing code lives")
    parser.add_argument("--pair-interval", type=int, default=2, help="poll interval sent to the client")
    args = parser.parse_args()
    if args.pairing:
        DemoHandler.pairing = Pairing(args.pair_outcome, args.approve_after, args.pair_expires, args.pair_interval)
    ThreadingHTTPServer((args.host, args.port), DemoHandler).serve_forever()


if __name__ == "__main__":
    main()
