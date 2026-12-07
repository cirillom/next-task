import os
import sqlite3
import subprocess
import sys
from pathlib import Path


def test_access_token_migration_keeps_existing_data_and_browser_sessions(tmp_path: Path) -> None:
    path = tmp_path / "existing.sqlite3"
    environment = {**os.environ, "NEXT_TASK_DATABASE_URL": f"sqlite:///{path.as_posix()}"}

    def migrate(command: str, revision: str) -> None:
        subprocess.run(
            [sys.executable, "-m", "alembic", command, revision],
            cwd=Path(__file__).resolve().parents[2],
            env=environment,
            check=True,
            capture_output=True,
            text=True,
        )

    migrate("upgrade", "37352aaf2cb5")
    with sqlite3.connect(path) as db:
        db.execute(
            "INSERT INTO users (id,email,display_name,password_hash) "
            "VALUES (1,'owner','Owner','hash')"
        )
        db.execute("INSERT INTO tasks (user_id,title) VALUES (1,'Keep my task')")
        db.execute(
            "INSERT INTO user_sessions (user_id,token_hash,expires_at) "
            "VALUES (1,'session','2030-01-01')"
        )
    migrate("upgrade", "head")
    with sqlite3.connect(path) as db:
        db.execute(
            "INSERT INTO personal_access_tokens (user_id,name,token_hash,permissions,expires_at) "
            "VALUES (1,'Reader','hash','[\"tasks:read\"]','2030-01-01')"
        )
        assert db.execute("SELECT permissions FROM personal_access_tokens").fetchone() == (
            '["tasks:read"]',
        )
    migrate("downgrade", "37352aaf2cb5")
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT title FROM tasks").fetchone() == ("Keep my task",)
        assert db.execute("SELECT token_hash FROM user_sessions").fetchone() == ("session",)
        assert (
            db.execute(
                "SELECT name FROM sqlite_master WHERE name='personal_access_tokens'"
            ).fetchall()
            == []
        )
