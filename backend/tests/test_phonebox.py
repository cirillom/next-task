from collections.abc import Callable
from pathlib import Path

import pytest
from app.config import get_settings
from fastapi.testclient import TestClient


def token(owner: TestClient, permissions: list[str]) -> dict[str, str]:
    response = owner.post(
        "/api/access-tokens",
        json={
            "name": "PhoneBox",
            "current_password": "correct horse",
            "permissions": permissions,
        },
    )
    assert response.status_code == 201
    return {"Authorization": "Bearer " + response.json()["token"], "Origin": "null"}


def test_standalone_widget_and_public_copy(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    public = Path(__file__).resolve().parents[2] / "frontend/public"
    monkeypatch.setattr(get_settings(), "frontend_dir", public)
    monkeypatch.setattr(get_settings(), "public_app_url", "")
    for path in ("/phonebox", "/phonebox/", "/phonebox/embed"):
        page = client.get(path)
        assert page.status_code == 200
        assert "http://testserver/phonebox.js" in page.text
        assert 'id="app"' not in page.text
    monkeypatch.setattr(get_settings(), "public_app_url", "https://tasks.example/")
    assert "https://tasks.example/phonebox.js" in client.get("/phonebox/embed").text
    copy = client.get("/api/phonebox/copy/pt-BR", headers={"Origin": "null"})
    assert copy.status_code == 200 and copy.json()["start"] == "Iniciar"
    assert copy.headers["access-control-allow-origin"] == "null"
    assert "access-control-allow-credentials" not in copy.headers


def test_only_isolated_widget_api_accepts_opaque_origin(client: TestClient):
    headers = {
        "Origin": "null",
        "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Headers": "authorization,content-type",
    }
    allowed = client.options("/api/phonebox/tasks", headers=headers)
    assert allowed.status_code == 200
    assert allowed.headers["access-control-allow-origin"] == "null"
    assert "access-control-allow-credentials" not in allowed.headers
    assert (
        "access-control-allow-origin" not in client.options("/api/tasks", headers=headers).headers
    )
    denied = client.options(
        "/api/phonebox/tasks", headers={**headers, "Origin": "https://untrusted.example"}
    )
    assert denied.status_code == 400


def test_widget_rejects_cookies_and_requires_pat_permissions(logged_in_client: Callable):
    owner = logged_in_client("owner@example.com")
    assert owner.get("/api/auth/me").status_code == 200
    assert owner.get("/api/phonebox/me", headers={"Origin": "null"}).status_code == 401
    reader = token(owner, ["profile:read", "tasks:read", "tags:read", "pomodoro:read"])
    for path in ("me", "tasks", "tags", "settings", "session"):
        response = owner.get("/api/phonebox/" + path, headers=reader)
        assert response.status_code == 200, response.text
    assert (
        owner.post("/api/phonebox/session", headers=reader, json={"tag_id": None}).status_code
        == 403
    )
    restricted = token(owner, ["profile:read"])
    assert owner.get("/api/phonebox/tasks", headers=restricted).status_code == 403


def test_widget_controls_timer_but_has_no_task_edit_routes(logged_in_client: Callable):
    owner = logged_in_client("owner@example.com")
    task = owner.post("/api/tasks", json={"title": "Focus task"}).json()
    controls = token(
        owner, ["profile:read", "tasks:read", "tags:read", "pomodoro:read", "pomodoro:write"]
    )
    session = owner.post(
        "/api/phonebox/session",
        headers=controls,
        json={
            "tag_id": None,
            "task_id": task["id"],
            "scope": {"include_tag_ids": [], "exclude_tag_ids": [], "tag_match": "all"},
        },
    )
    assert session.status_code == 201
    started = owner.post("/api/phonebox/session/start", headers=controls).json()
    assert started["state"] == "running" and started["task_id"] == task["id"]
    assert owner.get("/api/pomodoro/session").json()["ends_at"] == started["ends_at"]
    assert (
        owner.patch(
            "/api/phonebox/tasks/" + str(task["id"]), headers=controls, json={"title": "Edit"}
        ).status_code
        == 405
    )
    assert (
        owner.post("/api/phonebox/tasks", headers=controls, json={"title": "New"}).status_code
        == 405
    )
    assert (
        owner.post(f"/api/phonebox/tasks/{task['id']}/finish", headers=controls).status_code == 403
    )
    writer = token(owner, ["tasks:read", "tasks:write", "pomodoro:read", "pomodoro:write"])
    finished = owner.post(f"/api/phonebox/tasks/{task['id']}/finish", headers=writer)
    assert finished.status_code == 200 and finished.json()["finished_at"]
    next_task = owner.post("/api/tasks", json={"title": "Next task"}).json()
    selected = owner.put(
        "/api/phonebox/session/task", headers=writer, json={"task_id": next_task["id"]}
    )
    assert selected.status_code == 200 and selected.json()["task_id"] == next_task["id"]
    assert selected.json()["ends_at"] == started["ends_at"]
    other = logged_in_client("other@example.com")
    foreign = other.post("/api/tasks", json={"title": "Private"}).json()
    assert (
        owner.get("/api/phonebox/tasks/" + str(foreign["id"]), headers=controls).status_code == 404
    )
    assert (
        owner.post(f"/api/phonebox/tasks/{foreign['id']}/finish", headers=writer).status_code == 404
    )
    assert owner.delete("/api/phonebox/session", headers=controls).status_code == 204
