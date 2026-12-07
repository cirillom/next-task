from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import get_args

import pytest
from app.auth.permissions import Permission
from app.auth.security import hash_token, replace_password
from app.database import SessionLocal
from app.main import app
from app.models import PersonalAccessToken, User
from fastapi.testclient import TestClient
from sqlalchemy import select


def mint(owner: TestClient, permissions: list[str]) -> dict:
    response = owner.post(
        "/api/access-tokens",
        json={"name": "PhoneBox", "current_password": "correct horse", "permissions": permissions},
    )
    assert response.status_code == 201, response.text
    assert response.headers["cache-control"] == "no-store"
    return response.json()


def bearer(token: str) -> TestClient:
    return TestClient(app, headers={"Authorization": f"Bearer {token}"})


def test_token_is_shown_once_hashed_and_limited_to_its_owner(logged_in_client: Callable) -> None:
    owner = logged_in_client("owner@example.com")
    other = logged_in_client("other@example.com")
    access = mint(owner, ["profile:read", "tasks:read", "tasks:write"])
    token = access["token"]
    assert token.startswith("nt_pat_") and len(token) == 50
    with SessionLocal() as db:
        record = db.get(PersonalAccessToken, access["id"])
        assert record.token_hash == hash_token(token)
        assert token not in record.token_hash
    listing = owner.get("/api/access-tokens").json()
    assert listing[0]["permissions"] == access["permissions"]
    assert "token" not in listing[0] and "token_hash" not in listing[0]
    assert other.get("/api/access-tokens").json() == []
    assert other.delete(f"/api/access-tokens/{access['id']}").status_code == 404
    foreign = other.post("/api/tasks", json={"title": "Private task"}).json()
    api = bearer(token)
    assert api.get("/api/auth/me").json()["email"] == "owner@example.com"
    assert api.get(f"/api/tasks/{foreign['id']}").status_code == 404
    assert api.patch(f"/api/tasks/{foreign['id']}", json={"title": "Changed"}).status_code == 404
    own = api.post("/api/tasks", json={"title": "API task"})
    assert own.status_code == 201
    assert owner.get(f"/api/tasks/{own.json()['id']}").json()["title"] == "API task"
    assert owner.delete(f"/api/access-tokens/{access['id']}").status_code == 204
    assert api.get("/api/tasks").status_code == 401
    assert owner.get("/api/auth/me").status_code == 200


@pytest.mark.parametrize("permissions", [None, [], ["unknown:read"], ["tasks:write"]])
def test_permissions_must_be_explicit_and_valid(logged_in_client: Callable, permissions) -> None:
    owner = logged_in_client("owner@example.com")
    body = {"name": "Script", "current_password": "correct horse"}
    if permissions is not None:
        body["permissions"] = permissions
    assert owner.post("/api/access-tokens", json=body).status_code == 422


def test_creation_requires_password_and_nonblank_name(logged_in_client: Callable) -> None:
    owner = logged_in_client("owner@example.com")
    body = {"name": "Script", "current_password": "wrong", "permissions": ["tasks:read"]}
    assert owner.post("/api/access-tokens", json=body).status_code == 400
    body.update(name=" ", current_password="correct horse")
    assert owner.post("/api/access-tokens", json=body).status_code == 422
    assert owner.get("/api/access-tokens").json() == []


def test_invalid_bearer_never_falls_back_to_a_browser_cookie(logged_in_client: Callable) -> None:
    owner = logged_in_client("owner@example.com")
    for value in ("Bearer invalid", "Basic invalid", "Bearer"):
        response = owner.get("/api/tasks", headers={"Authorization": value})
        assert response.status_code == 401
        assert response.headers["www-authenticate"] == "Bearer"
    assert TestClient(app).get("/api/tasks?token=invalid").status_code == 401


def test_scope_controls_resources_and_references(logged_in_client: Callable) -> None:
    owner = logged_in_client("owner@example.com")
    api = bearer(mint(owner, ["tasks:read"])["token"])
    assert api.get("/api/tasks").status_code == 200
    assert api.get("/api/drafts").status_code == 200
    for path in (
        "/api/tags",
        "/api/auth/me",
        "/api/pomodoro/session",
        "/api/pomodoro/settings",
        "/api/notifications",
        "/api/settings/scoring",
        "/api/integrations/gemini",
        "/api/references?query=private",
    ):
        assert api.get(path).status_code == 403, path
    assert api.post("/api/references/resolve", json={"items": []}).status_code == 403
    both = bearer(mint(owner, ["tasks:read", "tags:read"])["token"])
    assert both.get("/api/references").status_code == 200
    assert both.post("/api/references/resolve", json={"items": []}).status_code == 200


def test_read_only_tokens_cannot_write_through_any_resource_endpoint(logged_in_client: Callable):
    owner = logged_in_client("owner@example.com")
    api = bearer(mint(owner, [p for p in get_args(Permission) if p.endswith(":read")])["token"])
    denied = [
        ("POST", "/api/tasks"),
        ("PATCH", "/api/tasks/1"),
        ("DELETE", "/api/tasks/1"),
        ("POST", "/api/tasks/1/finish"),
        ("POST", "/api/tasks/1/abandon"),
        ("POST", "/api/tasks/1/restore"),
        ("POST", "/api/tasks/1/reopen"),
        ("POST", "/api/tasks/1/block"),
        ("POST", "/api/tasks/1/unblock"),
        ("POST", "/api/tasks/1/blocks/1/unblock"),
        ("POST", "/api/tasks/1/reblock"),
        ("DELETE", "/api/tasks/1/blocks/1"),
        ("POST", "/api/drafts"),
        ("POST", "/api/tags"),
        ("PATCH", "/api/tags/1"),
        ("DELETE", "/api/tags/1"),
        ("POST", "/api/tags/1/merge"),
        ("POST", "/api/tags/1/parents"),
        ("DELETE", "/api/tags/1/parents/2"),
        ("PUT", "/api/pomodoro/settings"),
        ("POST", "/api/pomodoro/session"),
        ("PUT", "/api/pomodoro/session/task"),
        ("PUT", "/api/pomodoro/session/scope"),
        ("POST", "/api/pomodoro/session/start"),
        ("POST", "/api/pomodoro/session/skip"),
        ("POST", "/api/pomodoro/session/dismiss"),
        ("DELETE", "/api/pomodoro/session"),
        ("PUT", "/api/notifications/settings"),
        ("POST", "/api/notifications/subscriptions"),
        ("POST", "/api/notifications/unsubscribe"),
        ("POST", "/api/notifications/test"),
        ("POST", "/api/notifications/read"),
        ("PUT", "/api/settings/scoring"),
        ("POST", "/api/task-drafts/from-text"),
    ]
    for method, path in denied:
        assert api.request(method, path, json={}).status_code == 403, (method, path)


def test_even_full_tokens_cannot_manage_credentials_or_mint_other_tokens(
    logged_in_client: Callable,
):
    owner = logged_in_client("owner@example.com")
    api = bearer(mint(owner, list(get_args(Permission)))["token"])
    for method, path in (
        ("GET", "/api/access-tokens"),
        ("POST", "/api/access-tokens"),
        ("DELETE", "/api/access-tokens/1"),
        ("GET", "/api/auth/email"),
        ("POST", "/api/auth/email"),
        ("PUT", "/api/auth/language"),
        ("POST", "/api/auth/change-password"),
        ("POST", "/api/auth/logout"),
        ("PUT", "/api/integrations/gemini"),
        ("PUT", "/api/integrations/gemini/model"),
        ("DELETE", "/api/integrations/gemini"),
    ):
        assert api.request(method, path, json={}).status_code == 403, (method, path)


def test_expired_tokens_and_password_revocation(logged_in_client: Callable) -> None:
    owner = logged_in_client("owner@example.com")
    first = mint(owner, ["tasks:read"])
    second = mint(owner, ["tasks:read"])
    with SessionLocal() as db:
        db.get(PersonalAccessToken, first["id"]).expires_at = datetime.now(UTC) - timedelta(
            seconds=1
        )
        db.commit()
    assert bearer(first["token"]).get("/api/tasks").status_code == 401
    assert bearer(second["token"]).get("/api/tasks").status_code == 200
    response = owner.post(
        "/api/auth/change-password",
        json={"current_password": "correct horse", "new_password": "replacement password"},
    )
    assert response.status_code == 200
    assert bearer(second["token"]).get("/api/tasks").status_code == 401
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == "owner@example.com"))
        db.add(
            PersonalAccessToken(
                user_id=user.id,
                name="Reset",
                token_hash=hash_token("reset-token"),
                permissions=["tasks:read"],
                expires_at=datetime.now(UTC) + timedelta(days=1),
            )
        )
        db.commit()
        replace_password(db, user, "another password")
        db.commit()
        assert db.scalar(select(PersonalAccessToken)) is None
