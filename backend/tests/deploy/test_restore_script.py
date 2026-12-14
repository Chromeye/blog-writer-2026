"""deploy/restore.sh, run against a stub `compose` that logs its calls."""

import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "deploy" / "restore.sh"

STUB = """#!/usr/bin/env bash
echo "$*" >> "$STUB_LOG"
cat > /dev/null  # swallow a dump on stdin
if [[ "${STUB_BAD_DUMP:-}" == 1 && "$*" == *"pg_restore -f /dev/null"* ]]; then
  echo "pg_restore: error: could not read from input file" >&2
  exit 1
fi
exit 0
"""


@pytest.fixture
def setup(tmp_path):
    stub = tmp_path / "compose-stub"
    stub.write_text(STUB)
    stub.chmod(0o755)
    dump = tmp_path / "2026-12-14-db.dump"
    dump.write_bytes(b"PGDMP-fake")
    return tmp_path, stub, dump


def run(tmp_path: Path, stub: Path, *args: str, **extra: str):
    env = {
        "PATH": os.environ["PATH"],
        "COMPOSE": str(stub),
        "STUB_LOG": str(tmp_path / "stub.log"),
        **extra,
    }
    r = subprocess.run(
        ["bash", str(SCRIPT), *args],
        check=False,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        stdin=subprocess.DEVNULL,
    )
    log = (tmp_path / "stub.log").read_text().splitlines()
    return r, log


def test_restore_is_one_transaction(setup):
    tmp_path, stub, dump = setup
    r, log = run(tmp_path, stub, "--yes", str(dump))
    assert r.returncode == 0, r.stderr
    [check] = [c for c in log if "pg_restore -f /dev/null" in c]
    [restore] = [c for c in log if "pg_restore" in c and "-f /dev/null" not in c]
    assert log.index(check) < next(
        i for i, c in enumerate(log) if c.startswith("stop api")
    )
    assert "--single-transaction" in restore and "--exit-on-error" in restore
    assert any(c.startswith("stop api") for c in log)
    assert log[-1].startswith("up -d api")


def test_bad_dump_is_refused_before_the_api_stops(setup):
    tmp_path, stub, dump = setup
    r, log = run(tmp_path, stub, "--yes", str(dump), STUB_BAD_DUMP="1")
    assert r.returncode != 0
    assert "not a readable dump" in r.stderr
    assert not any(c.startswith("stop api") for c in log)
    assert not any("pg_restore" in c and "-f /dev/null" not in c for c in log)
