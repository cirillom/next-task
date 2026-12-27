import io
import tarfile
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from app import backup
from app.config import get_settings


def archive(path: Path, *, broken: bool = False) -> Path:
    """The real sender's output, optionally with a damaged database."""
    output = io.BytesIO()
    backup.send(output)
    if broken:
        damaged = io.BytesIO()
        output.seek(0)
        with tarfile.open(fileobj=output) as old, tarfile.open(fileobj=damaged, mode="w") as new:
            for entry in old:
                content = old.extractfile(entry).read()
                if entry.name == "next-task.sqlite3":
                    content = content[:5000] + b"x" * 5000 + content[10000:]
                new.addfile(entry, io.BytesIO(content))
        output = damaged
    path.write_bytes(output.getvalue())
    return path


def test_backup_keeps_one_good_copy(tmp_path: Path, monkeypatch, create_user) -> None:
    create_user("owner@example.com")
    import sqlite3

    oauth = tmp_path / "oauth.sqlite3"
    sqlite3.connect(oauth).execute("CREATE TABLE clients (id INTEGER)").connection.close()
    monkeypatch.setattr(get_settings(), "mcp_oauth_db_path", oauth)
    monkeypatch.setenv("NEXT_TASK_CREDENTIAL_SECRET", "keep=this")
    root = tmp_path / "backup"
    root.mkdir()

    backup.store(archive(tmp_path / "one.tar"), root)
    assert "NEXT_TASK_CREDENTIAL_SECRET=keep=this\n" in (root / "latest/settings.env").read_text()
    with sqlite3.connect(root / "latest/next-task.sqlite3") as db:
        assert db.execute("SELECT email FROM users").fetchall() == [("owner@example.com",)]
    db.close()

    marker = root / "latest/marker"
    marker.touch()
    (tmp_path / "empty.tar").touch()
    for bad in (archive(tmp_path / "bad.tar", broken=True), tmp_path / "empty.tar"):
        with pytest.raises(Exception):  # noqa: B017
            backup.store(bad, root)
        assert marker.exists()

    backup.store(archive(tmp_path / "two.tar"), root)
    assert not marker.exists()
    assert [item.name for item in root.iterdir()] == ["latest"]

    # A run stopped between the two renames keeps the older copy.
    (root / "latest").rename(root / "previous")
    with pytest.raises(tarfile.ReadError):
        backup.store(tmp_path / "empty.tar", root)
    assert (root / "latest/next-task.sqlite3").exists()


def test_backup_is_due_once_a_day(tmp_path: Path) -> None:
    now = datetime(2026, 12, 27, 3, 0, 5).astimezone()
    assert backup.is_due(tmp_path, now, "03:00")
    (tmp_path / "latest").mkdir()
    (tmp_path / "latest/completed").write_text(now.isoformat())
    assert not backup.is_due(tmp_path, now + timedelta(hours=23, minutes=59), "03:00")
    assert backup.is_due(tmp_path, now + timedelta(days=1), "03:00")
    # A container started after a missed night catches up at once.
    assert backup.is_due(tmp_path, now + timedelta(days=1, hours=9), "03:00")
