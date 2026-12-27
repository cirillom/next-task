from collections.abc import Callable

from app.database import engine
from fastapi.testclient import TestClient
from sqlalchemy import event


def make_task(
    client: TestClient,
    title: str,
    priority: int,
    parent_task_id: int | None = None,
) -> dict:
    response = client.post(
        "/api/tasks",
        json={
            "title": title,
            "priority": priority,
            "parent_task_id": parent_task_id,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_parent_score_lifts_children_but_siblings_keep_own_score_order(
    logged_in_client: Callable[[str], TestClient],
) -> None:
    client = logged_in_client("owner@example.com")

    parent = make_task(client, "Parent", priority=4)
    child_a = make_task(
        client,
        "Child A",
        priority=2,
        parent_task_id=parent["id"],
    )
    child_b = make_task(
        client,
        "Child B",
        priority=1,
        parent_task_id=parent["id"],
    )
    unrelated = make_task(client, "Unrelated", priority=3)

    tasks = client.get(
        "/api/tasks",
        params={"finished": False},
    ).json()

    assert [task["id"] for task in tasks] == [
        child_a["id"],
        child_b["id"],
        parent["id"],
        unrelated["id"],
    ]

    parent_read = next(task for task in tasks if task["id"] == parent["id"])
    child_a_read = next(task for task in tasks if task["id"] == child_a["id"])
    child_b_read = next(task for task in tasks if task["id"] == child_b["id"])

    assert child_a_read["score"] > child_b_read["score"]
    assert child_a_read["ranking_score"] == parent_read["score"]
    assert child_b_read["ranking_score"] == parent_read["score"]
    assert child_a_read["ranking_source_task_id"] == parent["id"]
    assert child_b_read["ranking_source_task_id"] == parent["id"]
    assert child_a_read["ranking_source_score"] == parent_read["score"]
    assert child_b_read["ranking_source_score"] == parent_read["score"]
    assert parent_read["ranking_source_task_id"] is None


def test_hierarchy_ranking_does_not_force_low_score_family_above_unrelated_work(
    logged_in_client: Callable[[str], TestClient],
) -> None:
    client = logged_in_client("owner@example.com")

    parent = make_task(client, "Low parent", priority=1)
    important = make_task(
        client,
        "Important child",
        priority=5,
        parent_task_id=parent["id"],
    )
    minor = make_task(
        client,
        "Minor child",
        priority=1,
        parent_task_id=parent["id"],
    )
    unrelated = make_task(client, "Unrelated", priority=3)

    tasks = client.get(
        "/api/tasks",
        params={"finished": False},
    ).json()

    assert [task["id"] for task in tasks] == [
        important["id"],
        unrelated["id"],
        minor["id"],
        parent["id"],
    ]


def test_actionable_ranking_uses_parent_boost_without_changing_own_score(
    logged_in_client: Callable[[str], TestClient],
) -> None:
    client = logged_in_client("owner@example.com")

    parent = make_task(client, "Urgent parent", priority=4)
    child = make_task(
        client,
        "Low child",
        priority=1,
        parent_task_id=parent["id"],
    )
    unrelated = make_task(client, "Unrelated", priority=3)

    tasks = client.get(
        "/api/tasks",
        params={
            "finished": False,
            "blocked": False,
            "actionable": True,
        },
    ).json()

    assert [task["id"] for task in tasks] == [child["id"], unrelated["id"]]
    child_read, unrelated_read = tasks
    parent_read = client.get(f"/api/tasks/{parent['id']}").json()
    assert child_read["score"] < unrelated_read["score"]
    assert child_read["ranking_score"] == parent_read["score"]
    assert child_read["ranking_source_task_id"] == parent["id"]
    assert child_read["ranking_source_score"] == parent_read["score"]
    assert unrelated_read["ranking_score"] == unrelated_read["score"]


def test_blocker_inherits_blocked_task_score_through_chains_and_subtasks(
    logged_in_client: Callable[[str], TestClient],
) -> None:
    client = logged_in_client("owner@example.com")
    urgent_parent = make_task(client, "Urgent parent", priority=6)
    blocked = make_task(client, "Blocked", 2, parent_task_id=urgent_parent["id"])
    middle = make_task(client, "Middle", priority=1)
    first = make_task(client, "First", priority=1)
    step = make_task(client, "Step of first", 1, parent_task_id=first["id"])
    unrelated = make_task(client, "Unrelated", priority=4)
    for task, blocker in ((blocked, middle), (middle, first)):
        response = client.post(
            f"/api/tasks/{task['id']}/block", json={"blocking_task_id": blocker["id"]}
        )
        assert response.status_code == 201, response.text

    tasks = client.get("/api/tasks").json()
    assert [task["id"] for task in tasks] == [
        step["id"],
        first["id"],
        middle["id"],
        blocked["id"],
        urgent_parent["id"],
        unrelated["id"],
    ]
    for task in tasks[:4]:
        assert task["ranking_source_task_id"] == urgent_parent["id"]
    actionable = client.get("/api/tasks", params={"blocked": False, "actionable": True}).json()
    assert [task["id"] for task in actionable] == [step["id"], unrelated["id"]]

    # An abandoned task no longer needs its blocker.
    client.post(f"/api/tasks/{blocked['id']}/abandon")
    ranked = {task["id"]: task for task in client.get("/api/tasks").json()}
    assert ranked[middle["id"]]["ranking_source_task_id"] is None
    client.post(f"/api/tasks/{blocked['id']}/restore")
    client.post(f"/api/tasks/{middle['id']}/unblock")
    ranked = {task["id"]: task for task in client.get("/api/tasks").json()}
    assert ranked[first["id"]]["ranking_source_task_id"] is None
    assert ranked[middle["id"]]["ranking_source_task_id"] == urgent_parent["id"]


def test_ranking_handles_a_subtask_blocked_by_its_parent(
    logged_in_client: Callable[[str], TestClient],
) -> None:
    client = logged_in_client("owner@example.com")
    parent = make_task(client, "Parent", priority=6)
    child = make_task(client, "Child", 5, parent_task_id=parent["id"])
    unrelated = make_task(client, "Unrelated", priority=1)
    client.post(f"/api/tasks/{child['id']}/block", json={"blocking_task_id": parent["id"]})
    # Tasks that wait for each other must not sink below unrelated work.
    assert [task["id"] for task in client.get("/api/tasks").json()] == [
        parent["id"],
        child["id"],
        unrelated["id"],
    ]


def test_task_list_query_count_does_not_grow_with_tasks(
    logged_in_client: Callable[[str], TestClient],
) -> None:
    client = logged_in_client("owner@example.com")
    work = client.post("/api/tags", json={"name": "Work"}).json()
    review = client.post("/api/tags", json={"name": "Review", "parent_tag_id": work["id"]}).json()

    def add_family(index: int) -> None:
        parent = make_task(client, f"Parent {index}", priority=3)
        child = make_task(client, f"Child {index}", 1, parent_task_id=parent["id"])
        blocker = make_task(client, f"Blocker {index}", priority=1)
        client.patch(f"/api/tasks/{child['id']}", json={"tag_ids": [review["id"]]})
        client.post(f"/api/tasks/{child['id']}/block", json={"blocking_task_id": blocker["id"]})

    def count_queries() -> int:
        statements: list[str] = []

        def record(_conn, _cursor, statement, *_args) -> None:
            statements.append(statement)

        event.listen(engine, "before_cursor_execute", record)
        try:
            assert client.get("/api/tasks").status_code == 200
        finally:
            event.remove(engine, "before_cursor_execute", record)
        return len(statements)

    add_family(0)
    before = count_queries()
    for index in range(1, 5):
        add_family(index)
    assert count_queries() == before
    child = next(task for task in client.get("/api/tasks").json() if task["title"] == "Child 0")
    assert [tag["name"] for tag in child["inherited_tags"]] == ["Work"]
