"""Standalone Flask server for Deno JS tests."""
from __future__ import annotations

import argparse
import os
import signal
import socket
import sys
import tempfile
import threading
from contextlib import closing, suppress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from werkzeug.security import generate_password_hash
from werkzeug.serving import WSGIRequestHandler, make_server

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--pidfile", required=True)
    parser.add_argument("--portfile", required=True)
    return parser.parse_args()


def choose_port(host: str, requested_port: int) -> int:
    if requested_port:
        return requested_port
    with closing(socket.socket(socket.AF_INET, socket.SOCK_STREAM)) as sock:
        sock.bind((host, 0))
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        return int(sock.getsockname()[1])


def configure_environment(database_url: str) -> None:
    os.environ.update(
        {
            "TESTING": "1",
            "FLASK_SKIP_DOTENV": "1",
            "DATABASE_URL": database_url,
            "SECRET_KEY": "test-secret-key-for-js",
        }
    )


@dataclass
class RuntimeFiles:
    db_path: Path
    pidfile: Path
    portfile: Path


def seed_database() -> None:
    # src.* imports stay deferred: this is a standalone script and src.app/config
    # must not be imported until configure_environment() has set the test env.
    from src.extensions import db  # noqa: PLC0415
    from src.models import Card, Tag, User  # noqa: PLC0415

    user = User(
        username="testuser",
        password_hash=generate_password_hash("testpassword123"),
        card_style="sans",
    )
    db.session.add(user)
    db.session.flush()

    tag_names = ["biology", "history", "math", "science"]
    tags = {name: Tag(name=name, user_id=user.id) for name in tag_names}
    db.session.add_all(tags.values())
    db.session.flush()

    now = datetime.now(UTC)
    cards = [
        Card(
            front="Cell membrane",
            back="Selective barrier",
            user_id=user.id,
            tags=[tags["biology"], tags["science"]],
            next_due=now - timedelta(days=1),
            last_rating="Good",
            times_reviewed=3,
        ),
        Card(
            front="Pythagorean theorem",
            back="a^2 + b^2 = c^2",
            user_id=user.id,
            tags=[tags["math"]],
            next_due=now + timedelta(days=3),
            last_rating="Easy",
            times_reviewed=5,
        ),
        Card(
            front="Moon landing year",
            back="1969",
            user_id=user.id,
            tags=[tags["history"], tags["science"]],
            next_due=now - timedelta(hours=6),
            flagged=True,
        ),
        Card(
            front="Photosynthesis",
            back="Plants turn light into sugar",
            user_id=user.id,
            tags=[tags["biology"]],
        ),
        Card(
            front="Prime number",
            back="Divisible only by 1 and itself",
            user_id=user.id,
            tags=[tags["math"], tags["science"]],
        ),
    ]
    db.session.add_all(cards)
    db.session.commit()


def write_runtime_files(paths: RuntimeFiles, port: int) -> None:
    paths.pidfile.write_text(f"{os.getpid()}\n", encoding="utf-8")
    paths.portfile.write_text(f"{port}\n", encoding="utf-8")


def cleanup(paths: RuntimeFiles) -> None:
    for file_path in (paths.pidfile, paths.portfile):
        with suppress(FileNotFoundError):
            file_path.unlink()

    with suppress(FileNotFoundError):
        paths.db_path.unlink()


def make_quiet_request_handler():
    class QuietRequestHandler(WSGIRequestHandler):
        """Suppress per-request access logs during the JS test run."""

        def log_request(self, code: int | str = "-", size: int | str = "-") -> None:
            return

    return QuietRequestHandler


def main() -> None:
    args = parse_args()
    pidfile = Path(args.pidfile)
    portfile = Path(args.portfile)
    pidfile.parent.mkdir(parents=True, exist_ok=True)
    portfile.parent.mkdir(parents=True, exist_ok=True)

    db_fd, db_path_str = tempfile.mkstemp(suffix=".db")
    os.close(db_fd)
    db_path = Path(db_path_str)
    runtime_files = RuntimeFiles(db_path=db_path, pidfile=pidfile, portfile=portfile)

    configure_environment(f"sqlite:///{db_path}")

    # Deferred until after configure_environment() above has set the test env.
    from src.app import create_app  # noqa: PLC0415
    from src.extensions import db  # noqa: PLC0415

    app = create_app()
    app.config["TESTING"] = True

    with app.app_context():
        db.drop_all()
        db.create_all()
        seed_database()

    port = choose_port(args.host, args.port)
    server = make_server(
        args.host,
        port,
        app,
        threaded=True,
        request_handler=make_quiet_request_handler(),
    )
    stop_event = threading.Event()

    def serve() -> None:
        server.serve_forever()

    def request_stop(_signum: int, _frame: object) -> None:
        stop_event.set()

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)

    server_thread = threading.Thread(target=serve, name="js-test-server", daemon=True)
    server_thread.start()
    write_runtime_files(runtime_files, port)

    try:
        stop_event.wait()
    finally:
        server.shutdown()
        server_thread.join(timeout=5)
        cleanup(runtime_files)


if __name__ == "__main__":
    main()
