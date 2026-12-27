"""One-step undo for finishing, abandoning and deleting a task.

The rows an action touches are stored before it runs. Undo puts them back only while they
still look the way the action left them, so it can never overwrite later work.
"""

import json
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import Table, delete, insert, or_, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Notification, Task, TaskBlock, TaskTag, UndoSnapshot

UndoAction = Literal["finish", "abandon", "delete"]
UNDO_WINDOW = timedelta(minutes=10)

tasks: Table = Task.__table__
blocks: Table = TaskBlock.__table__
task_tags: Table = TaskTag.__table__


class UndoConflictError(RuntimeError):
    pass


def _rows(db: Session, table: Table, condition: Any) -> list[dict[str, Any]]:
    # Read stored values as they are, so dates and flags go back exactly as they were.
    query = select(*(text(f"{table.name}.{column.name}") for column in table.columns))
    rows = db.execute(
        query.select_from(table).where(condition).order_by(*table.primary_key.columns)
    ).all()
    return [dict(zip(table.columns.keys(), row, strict=True)) for row in rows]


def _state(db: Session, task_ids: list[int], block_ids: list[int]) -> dict[str, Any]:
    db.flush()
    return {
        "tasks": _rows(db, tasks, tasks.c.id.in_(task_ids)),
        "tags": _rows(db, task_tags, task_tags.c.task_id.in_(task_ids)),
        "blocks": _rows(
            db,
            blocks,
            or_(
                blocks.c.task_id.in_(task_ids),
                blocks.c.blocking_task_id.in_(task_ids),
                blocks.c.id.in_(block_ids),
            ),
        ),
    }


def capture(db: Session, task_ids: list[int]) -> dict[str, Any]:
    before = _state(db, task_ids, [])
    # Deleting a task clears the task of its notifications.
    before["notifications"] = list(
        db.scalars(select(Notification.id).where(Notification.task_id.in_(task_ids)))
    )
    before["task_ids"] = task_ids
    return before


def save_undo(
    db: Session, user_id: int, action: UndoAction, task_id: int, before: dict[str, Any]
) -> None:
    after = _state(db, before["task_ids"], [block["id"] for block in before["blocks"]])
    db.merge(
        UndoSnapshot(
            user_id=user_id,
            action=action,
            task_id=task_id,
            before_json=json.dumps(before),
            after_json=json.dumps(after),
            created_at=datetime.now(UTC),
        )
    )


def delete_expired_undo(db: Session, now: datetime) -> None:
    db.execute(delete(UndoSnapshot).where(UndoSnapshot.created_at < now - UNDO_WINDOW))


def _put_back(db: Session, table: Table, rows: list[dict[str, Any]]) -> None:
    names = table.columns.keys()
    updates = ", ".join(f"{name} = excluded.{name}" for name in names if name != "id")
    statement = text(
        f"INSERT INTO {table.name} ({', '.join(names)}) "
        f"VALUES ({', '.join(f':{name}' for name in names)}) "
        f"ON CONFLICT (id) DO UPDATE SET {updates}"
    )
    for row in rows:
        db.execute(statement, row)


def undo(db: Session, user_id: int, action: UndoAction, task_id: int) -> None:
    delete_expired_undo(db, datetime.now(UTC))
    snapshot = db.get(UndoSnapshot, user_id)
    if snapshot is None or (snapshot.action, snapshot.task_id) != (action, task_id):
        raise UndoConflictError
    before = json.loads(snapshot.before_json)
    after = json.loads(snapshot.after_json)
    if _state(db, before["task_ids"], [block["id"] for block in before["blocks"]]) != after:
        raise UndoConflictError
    try:
        # A deleted task must exist again before its subtasks and blocks can point to it.
        _put_back(db, tasks, sorted(before["tasks"], key=lambda row: row["id"] != task_id))
        db.execute(delete(task_tags).where(task_tags.c.task_id.in_(before["task_ids"])))
        if before["tags"]:
            db.execute(insert(task_tags), before["tags"])
        _put_back(db, blocks, before["blocks"])
    except IntegrityError as error:
        # For example, the parent task or a tag was deleted in the meantime.
        raise UndoConflictError from error
    db.expire_all()
    seen: set[int] = set()
    current = db.get(Task, task_id)
    while current is not None:
        if current.id in seen:
            raise UndoConflictError
        seen.add(current.id)
        current = current.parent
    db.execute(
        update(Notification)
        .where(Notification.id.in_(before["notifications"]), Notification.task_id.is_(None))
        .values(task_id=task_id)
    )
    # The dependants are blocked again, so "ready to work on" is no longer true.
    db.execute(
        delete(Notification).where(
            Notification.user_id == user_id,
            Notification.dedup_key.startswith(f"dep:{action}:{task_id}:"),
        )
    )
    db.delete(snapshot)
