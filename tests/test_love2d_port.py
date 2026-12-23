"""Contract tests for the LÖVE client launchers and its demo API."""

import hashlib
import importlib.util
import json
import os
import shutil
import struct
import subprocess
import textwrap
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest


def _write_executable(path, contents):
    path.write_text(textwrap.dedent(contents))
    path.chmod(0o755)


def test_portmaster_launcher_runs_love(tmp_path):
    source = Path(__file__).parents[1] / "clients" / "love2d"
    storage = tmp_path / "storage"
    port_dir = storage / "ports" / "calmcards"
    shutil.copytree(source, port_dir)

    events = tmp_path / "events"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _write_executable(
        fake_bin / "love",
        f"""\
        #!/bin/sh
        echo "love:$*" >> {events}
        exit 0
        """,
    )

    portmaster = tmp_path / "xdg" / "PortMaster"
    runtime = portmaster / "runtimes" / "love_11.5"
    runtime.mkdir(parents=True)
    (portmaster / "control.txt").write_text(textwrap.dedent(f"""\
        CFW_NAME=test
        DEVICE_ARCH=aarch64
        directory={str(storage).lstrip('/')}
        sdl_controllerconfig=
        ESUDO=
        GPTOKEYB=true
        get_controls() {{ :; }}
        pm_message() {{ :; }}
        pm_finish() {{ :; }}
        pm_platform_helper() {{ :; }}
    """))
    (runtime / "love.txt").write_text(textwrap.dedent(f"""\
        LOVE_GPTK=love.aarch64
        LOVE_BINARY={fake_bin / 'love'}
        LOVE_RUN={fake_bin / 'love'}
    """))

    env = os.environ | {
        "PATH": f"{fake_bin}:{os.environ['PATH']}",
        "XDG_DATA_HOME": str(tmp_path / "xdg"),
    }
    result = subprocess.run(
        ["bash", str(port_dir / "CalmCards.sh")],
        capture_output=True,
        env=env,
        text=True,
        timeout=5,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert events.read_text().splitlines() == [f"love:{port_dir / 'lovegame'}"]


def _start_demo_server(pairing):
    path = Path(__file__).parents[1] / "clients" / "love2d" / "demo_server.py"
    spec = importlib.util.spec_from_file_location("love2d_demo_server", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    handler = type("Handler", (module.DemoHandler,), {"reviewed": set(), "pairing": pairing(module)})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


def _call(url, payload=None, headers=None):
    data = None if payload is None else json.dumps(payload).encode()
    request = urllib.request.Request(url, data=data, headers=headers or {})
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


def test_demo_server_pairing_approves_once_and_gates_api():
    server, base = _start_demo_server(lambda m: m.Pairing(outcome="manual"))
    try:
        status, started = _call(f"{base}/api/v1/pair", {"device_name": "test"})
        assert status == 200
        assert started["pair_url"] == f"{base}/pair?code={started['code']}"
        assert started["expires_in"] > 0 and started["interval"] > 0

        poll = {"device_token": started["device_token"]}
        assert _call(f"{base}/api/v1/pair/poll", poll) == (202, {"status": "pending"})
        assert _call(f"{base}/api/v1/tags.json")[0] == 401

        assert _call(f"{base}/pair/approve?code={started['code']}")[0] == 200
        status, approved = _call(f"{base}/api/v1/pair/poll", poll)
        assert status == 200 and approved["status"] == "approved"
        assert approved["api_key"].startswith("rc_")
        # The key is handed out exactly once.
        assert _call(f"{base}/api/v1/pair/poll", poll)[0] == 410

        auth = {"Authorization": f"Bearer {approved['api_key']}"}
        assert _call(f"{base}/api/v1/tags.json", headers=auth)[0] == 200

        _call(f"{base}/pair/revoke")
        assert _call(f"{base}/api/v1/tags.json", headers=auth)[0] == 401
    finally:
        server.shutdown()


def test_demo_server_pairing_outcomes():
    for outcome, expected in [("deny", (403, {"status": "denied"})), ("expire", (410, {"status": "expired"}))]:
        server, base = _start_demo_server(lambda m, o=outcome: m.Pairing(outcome=o, approve_after=2))
        try:
            token = _call(f"{base}/api/v1/pair", {"device_name": "t"})[1]["device_token"]
            assert _call(f"{base}/api/v1/pair/poll", {"device_token": token})[0] == 202
            assert _call(f"{base}/api/v1/pair/poll", {"device_token": token}) == expected
        finally:
            server.shutdown()


def test_demo_server_without_pairing_needs_no_key():
    server, base = _start_demo_server(lambda m: None)
    try:
        assert _call(f"{base}/api/v1/tags.json")[0] == 200
        assert _call(f"{base}/api/v1/pair", {"device_name": "t"})[0] == 404
    finally:
        server.shutdown()


def test_demo_server_serves_card_images_by_hash():
    server, base = _start_demo_server(lambda m: None)
    try:
        status, due = _call(f"{base}/api/v1/review/due.json")
        assert status == 200
        images = due["cards"][0]["images"]
        assert {image["side"] for image in images} == {"front", "back"}
        for image in images:
            with urllib.request.urlopen(f"{base}/api/v1/media/{image['hash']}?variant=device", timeout=5) as resp:
                data = resp.read()
                assert resp.headers["Content-Type"] == "image/png"
            assert hashlib.sha256(data).hexdigest() == image["hash"]
            assert struct.unpack(">II", data[16:24]) == (image["width"], image["height"])
        assert _call(f"{base}/api/v1/media/{'0' * 64}")[0] == 404
    finally:
        server.shutdown()


@pytest.mark.skipif(shutil.which("luajit") is None, reason="luajit not installed")
def test_love_client_prunes_image_cache_only_after_online_load(tmp_path):
    root = Path(__file__).parents[1]
    result = subprocess.run(
        ["luajit", str(root / "tests" / "lua" / "test_image_prune.lua"),
         str(root / "clients" / "love2d" / "lovegame"), str(tmp_path)],
        capture_output=True, text=True, timeout=30, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "all image-prune checks passed" in result.stdout


@pytest.mark.skipif(shutil.which("luajit") is None, reason="luajit not installed")
def test_love_client_queues_flag_changes(tmp_path):
    root = Path(__file__).parents[1]
    result = subprocess.run(
        ["luajit", str(root / "tests" / "lua" / "test_flag_queue.lua"),
         str(root / "clients" / "love2d" / "lovegame"), str(tmp_path)],
        capture_output=True, text=True, timeout=30, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "all flag-queue checks passed" in result.stdout


@pytest.mark.skipif(shutil.which("luajit") is None, reason="luajit not installed")
def test_love_client_lays_out_bold_text():
    root = Path(__file__).parents[1]
    result = subprocess.run(
        ["luajit", str(root / "tests" / "lua" / "test_rich_text.lua"), str(root / "clients" / "love2d" / "lovegame")],
        capture_output=True, text=True, timeout=30, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "all rich-text checks passed" in result.stdout


def test_demo_server_flags_cards():
    server, base = _start_demo_server(lambda m: None)
    try:
        card = _call(f"{base}/api/v1/review/due.json")[1]["cards"][0]
        uuid, original = card["card_uuid"], card.get("flagged", False)
        request = urllib.request.Request(
            f"{base}/api/v1/cards/{uuid}.json", data=json.dumps({"flagged": not original}).encode(), method="PATCH")
        with urllib.request.urlopen(request, timeout=5) as response:
            assert json.loads(response.read())["card"]["flagged"] is (not original)
        assert _call(f"{base}/api/v1/review/due.json")[1]["cards"][0]["flagged"] is (not original)
        request = urllib.request.Request(
            f"{base}/api/v1/cards/{uuid}.json", data=json.dumps({"flagged": original}).encode(), method="PATCH")
        urllib.request.urlopen(request, timeout=5).close()
    finally:
        server.shutdown()


@pytest.mark.skipif(shutil.which("luajit") is None, reason="luajit not installed")
def test_love_client_reads_the_dpad_as_a_stick():
    root = Path(__file__).parents[1]
    result = subprocess.run(
        ["luajit", str(root / "tests" / "lua" / "test_pad_dirs.lua"), str(root / "clients" / "love2d" / "lovegame")],
        capture_output=True, text=True, timeout=30, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "all pad-direction checks passed" in result.stdout


def test_love_client_bundles_every_logo_it_draws():
    """Each UI.draw_logo(x, y, size, variant) call needs logo-<variant>-<size>.png (from make build-icons)."""
    import re

    game = Path(__file__).parents[1] / "clients" / "love2d" / "lovegame"
    calls = re.findall(r"draw_logo\([^)]*?,\s*(\d+),\s*'(\w+)'\)", (game / "main.lua").read_text())
    assert calls, "main.lua should draw the logo"
    for size, variant in calls:
        png = game / f"logo-{variant}-{size}.png"
        assert png.exists(), f"missing {png.name}; run make build-icons"
        width, height = struct.unpack(">II", png.read_bytes()[16:24])
        assert (width, height) == (int(size), int(size)), png.name
    assert (game / "logo-black-128.png").exists(), "the store cover art draws logo-black-128.png"


def test_love_client_fonts_are_inter():
    game = Path(__file__).parents[1] / "clients" / "love2d" / "lovegame"
    for name in ("font.ttf", "font_regular.ttf"):
        # The name table stores the copyright as UTF-16BE.
        assert "The Inter Project Authors".encode("utf-16-be") in (game / name).read_bytes(), name
    assert "Inter" in (game / "FONTS_LICENSE.txt").read_text()
