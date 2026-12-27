"""Daily backup of a Next Task server, run as a container on another machine.

``python -m app.backup`` keeps the latest copy, ``send`` runs inside the app being backed up and
writes that copy to standard output, and ``check`` is the container's health check.
"""

import io
import logging
import os
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

logger = logging.getLogger(__name__)

ROOT = Path("/backup")
FILES = ("next-task.sqlite3", "mcp-oauth.sqlite3", "settings.env")
DEFAULT_COMMAND = "docker exec next-task /app/.venv/bin/python -m app.backup send"
RETRY_SECONDS = 600
TRANSFER_SECONDS = 1800


def send(output: io.BufferedIOBase) -> None:
    from sqlalchemy.engine import make_url

    from app.config import get_settings

    settings = get_settings()
    databases = (
        Path(make_url(settings.database_url).database),
        settings.resolved_mcp_oauth_db_path,
    )
    with (
        tempfile.TemporaryDirectory() as folder,
        tarfile.open(fileobj=output, mode="w|") as archive,
    ):
        for name, path in zip(FILES, databases, strict=False):
            copy = Path(folder, name)
            # The online backup API gives a consistent copy while the app keeps writing.
            with (
                closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as source,
                closing(sqlite3.connect(copy)) as target,
            ):
                source.backup(target)
            archive.add(copy, arcname=name)
        # Includes the credential secret, without which saved API keys cannot be read.
        values = sorted((k, v) for k, v in os.environ.items() if k.startswith("NEXT_TASK_"))
        content = "".join(f"{key}={value}\n" for key, value in values).encode()
        entry = tarfile.TarInfo("settings.env")
        entry.size = len(content)
        archive.addfile(entry, io.BytesIO(content))


def store(archive_path: Path, root: Path) -> None:
    """Replace the previous backup, but only with one that passes every check."""
    incoming, latest, previous = root / "incoming", root / "latest", root / "previous"
    if previous.exists() and not latest.exists():
        previous.rename(latest)  # An earlier run stopped between the two renames below.
    for leftover in (incoming, previous):
        shutil.rmtree(leftover, ignore_errors=True)
    incoming.mkdir(mode=0o700)
    try:
        with tarfile.open(archive_path) as archive:
            for name in FILES:
                source = archive.extractfile(name)
                if source is None:
                    raise ValueError(f"{name} is not a file")
                with source, open(incoming / name, "wb") as target:
                    shutil.copyfileobj(source, target)
        for name in FILES[:2]:
            with closing(sqlite3.connect(incoming / name)) as db:
                if db.execute("PRAGMA quick_check").fetchone() != ("ok",):
                    raise ValueError(f"{name} failed its integrity check")
                if name == FILES[0] and not db.execute("SELECT COUNT(*) FROM users").fetchone()[0]:
                    raise ValueError(f"{name} has no users")
        (incoming / "completed").write_text(datetime.now().astimezone().isoformat())
        if latest.exists():
            latest.rename(previous)
        incoming.rename(latest)
        shutil.rmtree(previous, ignore_errors=True)
    finally:
        shutil.rmtree(incoming, ignore_errors=True)


def fetch(server: str, command: str, root: Path) -> None:
    archive_path = root / "incoming.tar"
    ssh = [
        *("ssh", "-i", str(root / "ssh/id_ed25519"), "-o", "IdentitiesOnly=yes"),
        *("-o", f"UserKnownHostsFile={root / 'ssh/known_hosts'}"),
        # Remember the server on first contact and refuse a different one later.
        *("-o", "StrictHostKeyChecking=accept-new", "-o", "BatchMode=yes"),
        *("-o", "ConnectTimeout=30", "-o", "ServerAliveInterval=30"),
        *("-p", os.environ.get("NEXT_TASK_BACKUP_PORT", "22"), "--", server, command),
    ]
    try:
        with open(archive_path, "wb") as output:
            result = subprocess.run(
                ssh,
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.PIPE,
                timeout=TRANSFER_SECONDS,
            )
        if result.returncode:
            raise RuntimeError(result.stderr.decode(errors="replace").strip()[-500:])
        store(archive_path, root)
    finally:
        archive_path.unlink(missing_ok=True)


def last_due(now: datetime, at: str) -> datetime:
    hour, minute = map(int, at.split(":"))
    due = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return due if due <= now else due - timedelta(days=1)


def completed_at(root: Path) -> datetime | None:
    try:
        return datetime.fromisoformat((root / "latest/completed").read_text())
    except (FileNotFoundError, ValueError):
        return None


def is_due(root: Path, now: datetime, at: str) -> bool:
    completed = completed_at(root)
    return completed is None or completed < last_due(now, at)


def ensure_key(root: Path, command: str) -> None:
    key = root / "ssh/id_ed25519"
    key.parent.mkdir(mode=0o700, exist_ok=True)
    if not key.exists():
        subprocess.run(
            ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "next-task-backup", "-f", key],
            check=True,
        )
    public_key = key.with_suffix(".pub").read_text().strip()
    # The restriction means this key can produce a backup and nothing else.
    logger.info(
        'The server must have this line in ~/.ssh/authorized_keys:\nrestrict,command="%s" %s',
        command,
        public_key,
    )


def run(root: Path = ROOT) -> None:
    server = os.environ["NEXT_TASK_BACKUP_SERVER"]
    command = os.environ.get("NEXT_TASK_BACKUP_COMMAND") or DEFAULT_COMMAND
    at = os.environ.get("NEXT_TASK_BACKUP_TIME") or "03:00"
    os.umask(0o077)
    ensure_key(root, command)
    logger.info("Backing up %s every day at %s", server, at)
    while True:
        if is_due(root, datetime.now().astimezone(), at):
            try:
                fetch(server, command, root)
                logger.info("Backup saved to %s", root / "latest")
            except Exception as error:
                logger.error("Backup failed, retrying in 10 minutes: %s", error)
                time.sleep(RETRY_SECONDS)
                continue
        time.sleep(30)


def main(arguments: list[str]) -> int:
    if arguments == ["send"]:
        send(sys.stdout.buffer)
        return 0
    if arguments == ["check"]:
        completed = completed_at(ROOT)
        # Two hours of retries before the container is reported unhealthy.
        limit = timedelta(hours=26)
        return int(completed is None or datetime.now().astimezone() - completed > limit)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    run()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
