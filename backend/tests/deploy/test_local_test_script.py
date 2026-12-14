"""deploy/local-test.sh, run against a stub `compose` that logs its calls."""

import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "deploy" / "local-test.sh"

STUB = """#!/usr/bin/env bash
echo "$*" >> "$STUB_LOG"
"""


@pytest.fixture
def stub(tmp_path):
    s = tmp_path / "compose-stub"
    s.write_text(STUB)
    s.chmod(0o755)
    return s


def run(tmp_path: Path, stub: Path, *args: str, native: str = "http://127.0.0.1:9"):
    env = {
        "PATH": os.environ["PATH"],
        "COMPOSE": str(stub),
        "STUB_LOG": str(tmp_path / "stub.log"),
        # Port 9 (discard) answers nothing: "no native API running".
        "NATIVE_API_URL": native,
    }
    r = subprocess.run(
        ["bash", str(SCRIPT), *args],
        check=False,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    log_file = tmp_path / "stub.log"
    log = log_file.read_text().splitlines() if log_file.exists() else []
    return r, log


def test_up_builds_and_starts_the_local_profile(tmp_path, stub):
    r, log = run(tmp_path, stub, "up")
    assert r.returncode == 0, r.stderr
    assert log == ["--profile local up -d --build"]
    assert "http://localhost:8088" in r.stdout


def test_down_stops_api_web_and_caddy_but_not_the_database(tmp_path, stub):
    r, log = run(tmp_path, stub, "down")
    assert r.returncode == 0, r.stderr
    assert log == ["--profile local stop api web caddy"]


def test_up_refuses_while_a_native_api_answers(tmp_path, stub):
    import http.server
    import threading

    server = http.server.HTTPServer(
        ("127.0.0.1", 0), http.server.SimpleHTTPRequestHandler
    )
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{server.server_port}"
        r, log = run(tmp_path, stub, "up", native=url)
    finally:
        server.shutdown()
    assert r.returncode != 0
    assert "native API" in r.stderr
    assert log == []


def test_unknown_command_shows_usage(tmp_path, stub):
    r, log = run(tmp_path, stub, "start")
    assert r.returncode != 0
    assert "usage" in r.stderr.lower()
    assert log == []
