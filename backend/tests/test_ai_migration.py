import os
import sqlite3
import subprocess
import sys
from pathlib import Path


def test_ai_migration_moves_gemini_keys_both_ways(tmp_path: Path) -> None:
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

    migrate("upgrade", "8d2f0c4a913b")
    with sqlite3.connect(path) as db:
        db.executemany(
            "INSERT INTO users (id,email,display_name,password_hash,gemini_api_key_encrypted,"
            "gemini_model) VALUES (?,?,'User','hash',?,?)",
            [(1, "a", "cipher", "gemini-2.5-pro"), (2, "b", None, None)],
        )
        db.execute("INSERT INTO tasks (user_id,title) VALUES (1,'Keep my task')")
    migrate("upgrade", "c91e5d27ab40")
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT * FROM ai_connections").fetchall() == [
            (1, "gemini", "cipher", None, "gemini-2.5-pro")
        ]
        assert db.execute("SELECT ai_provider FROM users ORDER BY id").fetchall() == [
            ("gemini",),
            (None,),
        ]
        assert db.execute("SELECT title FROM tasks").fetchall() == [("Keep my task",)]
    migrate("downgrade", "8d2f0c4a913b")
    with sqlite3.connect(path) as db:
        assert db.execute(
            "SELECT gemini_api_key_encrypted, gemini_model FROM users ORDER BY id"
        ).fetchall() == [("cipher", "gemini-2.5-pro"), (None, None)]
