"""Contract tests for the Blood desktop client (clients/blood) and its demo API.

The Blood toolchain is optional: tests that need it are skipped when it is absent.
"""

import importlib.util
import json
import os
import shutil
import subprocess
import threading
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
BLOOD_DIR = ROOT / "clients" / "blood"


def _find_blood():
    found = shutil.which("blood")
    if found:
        return found
    fallback = Path.home() / ".blood" / "bin" / "blood"
    return str(fallback) if fallback.exists() else None


def _find_clang():
    return next((c for c in ("clang", "clang-19", "clang-18", "clang-17", "clang-16") if shutil.which(c)), None)


BLOOD = _find_blood()
needs_blood = pytest.mark.skipif(BLOOD is None or _find_clang() is None, reason="Blood or Clang 16+ not installed")


def _start_demo_server():
    path = ROOT / "clients" / "love2d" / "demo_server.py"
    spec = importlib.util.spec_from_file_location("blood_demo_server", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    handler = type("Handler", (module.DemoHandler,), {"reviewed": set(), "pairing": None})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


def _due(base, query=""):
    with urllib.request.urlopen(f"{base}/api/v1/review/due.json{query}", timeout=5) as response:
        return [card["card_uuid"] for card in json.loads(response.read())["cards"]]


def test_demo_server_filters_due_cards_by_tags():
    server, base = _start_demo_server()
    try:
        everything = _due(base)
        assert len(everything) == 4
        assert _due(base, "?tags=") == everything
        assert _due(base, "?skip_browser=1&limit=20") == everything
        assert _due(base, "?skip_browser=1&limit=20&tags=images") == ["demo-image"]
        # Comma-separated tags must all match, case-insensitively, as on the real server.
        assert _due(base, "?tags=demo,%20Images") == ["demo-image"]
        assert _due(base, "?tags=images,offline") == []
        assert _due(base, "?tags=nope") == []
    finally:
        server.shutdown()


def _run_demo_script(tmp_path, **env):
    full_env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "TMPDIR": str(tmp_path)} | env
    return subprocess.run(
        ["sh", str(BLOOD_DIR / "run-demo.sh")],
        capture_output=True, text=True, env=full_env, timeout=30, check=False,
    )


def test_run_demo_reports_missing_blood(tmp_path):
    result = _run_demo_script(tmp_path, BLOOD_BIN=str(tmp_path / "no-blood"), BLOOD_CC="clang")
    assert result.returncode == 1
    assert "Blood was not found" in result.stderr
    # It fails before starting the demo server, so nothing is left behind.
    assert not list(tmp_path.glob("calmcards-blood-demo.*.log"))


def test_run_demo_reports_missing_python(tmp_path):
    result = _run_demo_script(tmp_path, PYTHON_BIN=str(tmp_path / "no-python"), BLOOD_BIN="sh", BLOOD_CC="clang")
    assert result.returncode == 1
    assert "Python was not found" in result.stderr


def test_blood_scripts_are_executable():
    for name in ("run-demo.sh", "blood.sh", "tools/clang"):
        assert os.access(BLOOD_DIR / name, os.X_OK), name


def _blood(*args, env=None, timeout=900):
    full_env = os.environ | {"BLOOD_BIN": BLOOD} | (env or {})
    return subprocess.run(
        [str(BLOOD_DIR / "blood.sh"), *args],
        capture_output=True, text=True, env=full_env, timeout=timeout, check=False,
    )


@needs_blood
@pytest.mark.parametrize("command", [["check"], ["test"], ["lint"]])
def test_blood_package_checks_tests_and_lints(command):
    result = _blood(*command)
    assert result.returncode == 0, result.stdout[-4000:] + result.stderr[-4000:]


@needs_blood
def test_blood_client_talks_to_the_demo_server_over_loopback():
    server, base = _start_demo_server()
    try:
        result = _blood("test", "loopback_tests.blood", env={"CALMCARDS_LOOPBACK_URL": base})
        assert result.returncode == 0, result.stdout[-4000:] + result.stderr[-4000:]
        assert "passed=1" in result.stdout + result.stderr
        # The client rated a card on the server.
        assert "demo-offline" not in _due(base)
    finally:
        server.shutdown()


def test_desktop_app_bundles_inter_and_the_logo():
    """brand.blood loads these from clients/blood/assets (fonts from Inter 4.1, logo from make build-icons)."""
    import re
    import struct

    assets = BLOOD_DIR / "assets"
    listed = re.search(r"fn inter_files\(\) -> Vec<str> \{ \[(.*?)\] \}", (BLOOD_DIR / "brand.blood").read_text())
    names = re.findall(r'"([^"]+)"', listed.group(1))
    assert names == ["Inter-Regular.ttf", "Inter-Medium.ttf", "Inter-SemiBold.ttf", "Inter-Bold.ttf"]
    for name in names:
        # The TTF name table stores the copyright as UTF-16BE.
        assert "The Inter Project Authors".encode("utf-16-be") in (assets / "fonts" / name).read_bytes(), name
    assert "SIL Open Font License" in (assets / "fonts" / "LICENSE.txt").read_text()
    for size in (64, 128):
        png = (assets / f"logo-white-{size}.png").read_bytes()
        assert png[:8] == b"\x89PNG\r\n\x1a\n"
        assert struct.unpack(">II", png[16:24]) == (size, size)
