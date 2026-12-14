"""deploy/backup.sh, run against a fake install root and a stub `compose`."""

import os
import stat
import subprocess
import tarfile
from datetime import date
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "deploy" / "backup.sh"
TODAY = date.today().isoformat()

STUB = """#!/usr/bin/env bash
# Stands in for deploy/compose.sh: `exec -T db pg_dump ...` prints a dump.
echo "$@" >> "$STUB_LOG"
if [[ "${STUB_FAIL:-}" == 1 ]]; then
  printf 'PARTIAL'
  exit 1
fi
printf 'DUMP-BYTES'
"""


@pytest.fixture
def root(tmp_path):
    r = tmp_path / "install"
    (r / "deploy").mkdir(parents=True)
    (r / "blog_samples" / "a").mkdir(parents=True)
    (r / ".env").write_text("POSTGRES_PASSWORD=x\nBACKUP_DIR=\n")
    (r / "deploy" / "models.json").write_text('{"models": []}')
    (r / "blog_samples" / "a" / "x.md").write_text("# x\n")
    stub = tmp_path / "compose-stub"
    stub.write_text(STUB)
    stub.chmod(0o755)
    return r


@pytest.fixture
def backups(tmp_path):
    d = tmp_path / "backups"
    d.mkdir()
    return d


def run(root: Path, backup_dir: Path | None, **extra: str):
    env = {
        "PATH": os.environ["PATH"],
        "HOME": os.environ.get("HOME", "/tmp"),
        "BLOG_AGENT_ROOT": str(root),
        "COMPOSE": str(root.parent / "compose-stub"),
        "STUB_LOG": str(root.parent / "stub.log"),
        **extra,
    }
    if backup_dir is not None:
        env["BACKUP_DIR"] = str(backup_dir)
    return subprocess.run(
        ["bash", str(SCRIPT)],
        check=False,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


def seed(backups: Path, n: int) -> list[str]:
    """`n` dated pairs in 2020, oldest first; returns the dates."""
    dates = [f"2020-01-{day:02d}" for day in range(1, n + 1)]
    for d in dates:
        (backups / f"{d}-db.dump").write_text("old")
        (backups / f"{d}-config.tar.gz").write_text("old")
    return dates


def names(backups: Path, kind: str) -> list[str]:
    return sorted(p.name for p in backups.glob(f"*-{kind}"))


def mode(p: Path) -> int:
    return stat.S_IMODE(p.stat().st_mode)


def test_writes_dated_db_and_config(root, backups):
    r = run(root, backups)
    assert r.returncode == 0, r.stderr
    db = backups / f"{TODAY}-db.dump"
    cfg = backups / f"{TODAY}-config.tar.gz"
    assert db.read_bytes() == b"DUMP-BYTES"
    with tarfile.open(cfg) as t:
        members = set(t.getnames())
    assert {".env", "deploy/models.json", "blog_samples/a/x.md"} <= members
    assert mode(db) == 0o600 and mode(cfg) == 0o600
    assert mode(backups) == 0o700
    assert "pg_dump" in (root.parent / "stub.log").read_text()


def test_keeps_newest_eight_of_each(root, backups):
    dates = seed(backups, 10)
    r = run(root, backups)
    assert r.returncode == 0, r.stderr
    keep = sorted(dates[-7:] + [TODAY])
    assert names(backups, "db.dump") == [f"{d}-db.dump" for d in keep]
    assert names(backups, "config.tar.gz") == [f"{d}-config.tar.gz" for d in keep]


def test_missing_backup_dir_fails_and_writes_nothing(root, tmp_path):
    missing = tmp_path / "not-mounted"
    r = run(root, missing)
    assert r.returncode != 0
    assert str(missing) in r.stderr
    assert not missing.exists()


def test_unset_backup_dir_fails(root):
    r = run(root, None)
    assert r.returncode != 0
    assert "BACKUP_DIR" in r.stderr


def test_dump_failure_leaves_no_file_and_prunes_nothing(root, backups):
    seed(backups, 10)
    before = sorted(p.name for p in backups.iterdir())
    r = run(root, backups, STUB_FAIL="1")
    assert r.returncode != 0
    assert sorted(p.name for p in backups.iterdir()) == before


def test_backup_dir_from_env_file(root, backups):
    (root / ".env").write_text(f"POSTGRES_PASSWORD=x\nBACKUP_DIR={backups}\n")
    r = run(root, None)
    assert r.returncode == 0, r.stderr
    assert (backups / f"{TODAY}-db.dump").exists()


def test_chmod_failure_only_warns(root, backups, tmp_path):
    """Drives formatted vfat/exFAT, or a folder owned by someone else, refuse chmod:
    warn and carry on rather than fail every weekly backup."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "chmod"
    fake.write_text("#!/usr/bin/env bash\nexit 1\n")
    fake.chmod(0o755)
    r = run(root, backups, PATH=f"{bin_dir}:{os.environ['PATH']}")
    assert r.returncode == 0, r.stderr
    assert "warning" in r.stderr.lower()
    assert (backups / f"{TODAY}-db.dump").exists()
