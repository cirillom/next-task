from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from app.database import SessionLocal
from app.models import Notification, UndoSnapshot
from app.services.undo import UNDO_WINDOW, delete_expired_undo
from fastapi.testclient import TestClient
from sqlalchemy import select


def make(client: TestClient, title: str, **values) -> int:
    response = client.post("/api/tasks", json={"title": title, **values})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def everything(client: TestClient) -> list[dict]:
    """Every task as the API shows it, without the scores, which move with the clock."""
    tasks = [
        client.get(f"/api/tasks/{task['id']}").json() for task in client.get("/api/tasks").json()
    ]
    return sorted(
        [{k: v for k, v in task.items() if "score" not in k} for task in tasks],
        key=lambda task: task["id"],
    )


def undo(client: TestClient, task_id: int, action: str) -> int:
    return client.post(f"/api/tasks/{task_id}/undo", json={"action": action}).status_code


@pytest.fixture
def family(logged_in_client: Callable[[str], TestClient]) -> tuple[TestClient, int, int, int]:
    client = logged_in_client("owner@example.com")
    tag = client.post("/api/tags", json={"name": "Work"}).json()["id"]
    grandparent = make(client, "Grandparent")
    parent = make(
        client, "Parent", tag_ids=[tag], parent_task_id=grandparent, due_date="2027-01-02"
    )
    child = make(client, "Child", parent_task_id=parent)
    make(client, "Done child", parent_task_id=parent)
    done = client.get("/api/tasks").json()
    done_id = next(task["id"] for task in done if task["title"] == "Done child")
    client.post(f"/api/tasks/{done_id}/finish")
    dependent = make(client, "Dependent")
    client.post(f"/api/tasks/{dependent}/block", json={"blocking_task_id": parent})
    later = (datetime.now(UTC) + timedelta(days=2)).isoformat()
    response = client.post(
        f"/api/tasks/{child}/block", json={"reason": "Waiting", "unblocked_at": later}
    )
    assert response.status_code == 201, response.text
    return client, parent, child, dependent


@pytest.mark.parametrize("action", ["finish", "abandon", "delete"])
def test_undo_restores_everything(family, action: str) -> None:
    client, parent, _child, dependent = family
    before = everything(client)
    if action == "delete":
        assert client.delete(f"/api/tasks/{parent}").status_code == 204
    else:
        assert client.post(f"/api/tasks/{parent}/{action}").status_code == 200
    assert everything(client) != before
    with SessionLocal() as db:
        assert db.scalar(select(Notification.task_id)) == dependent

    assert undo(client, parent, action) == 204
    assert everything(client) == before
    with SessionLocal() as db:
        assert db.scalars(select(Notification)).all() == []
        assert db.scalars(select(UndoSnapshot)).all() == []
    assert undo(client, parent, action) == 409


def test_undo_refuses_to_overwrite_later_changes(family) -> None:
    client, parent, child, dependent = family
    client.post(f"/api/tasks/{parent}/finish")
    client.patch(f"/api/tasks/{child}", json={"title": "Edited since"})
    edited = everything(client)
    assert undo(client, parent, "finish") == 409
    assert everything(client) == edited

    client.delete(f"/api/tasks/{parent}")
    client.delete(f"/api/tasks/{dependent}")
    remaining = everything(client)
    assert undo(client, parent, "delete") == 409
    assert everything(client) == remaining


def test_undo_delete_needs_the_old_parent_and_a_free_id(
    logged_in_client: Callable[[str], TestClient],
) -> None:
    client = logged_in_client("owner@example.com")
    task = make(client, "Last task")
    client.delete(f"/api/tasks/{task}")
    reused = make(client, "Newer task")
    assert undo(client, task, "delete") == 409
    assert client.get(f"/api/tasks/{reused}").json()["title"] == "Newer task"

    # Undoing must not close a loop between a task and its former subtask.
    parent = make(client, "Parent")
    middle = make(client, "Middle", parent_task_id=parent)
    child = make(client, "Child", parent_task_id=middle)
    client.delete(f"/api/tasks/{middle}")
    assert client.patch(f"/api/tasks/{parent}", json={"parent_task_id": child}).status_code == 200
    assert undo(client, middle, "delete") == 409
    assert client.get(f"/api/tasks/{child}").json()["parent_task_id"] is None


def test_undo_is_private_and_expires(logged_in_client: Callable[[str], TestClient]) -> None:
    owner = logged_in_client("owner@example.com")
    other = logged_in_client("other@example.com")
    task = make(owner, "Private")
    owner.delete(f"/api/tasks/{task}")
    assert undo(other, task, "delete") == 409
    with SessionLocal() as db:
        delete_expired_undo(db, datetime.now(UTC))
        assert db.scalar(select(UndoSnapshot)) is not None
        db.scalar(select(UndoSnapshot)).created_at = datetime.now(UTC) - 2 * UNDO_WINDOW
        db.commit()
    assert undo(owner, task, "delete") == 409
