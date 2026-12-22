from __future__ import annotations

import base64
import hashlib
import re
from urllib.parse import parse_qs, urlparse

from app.main import app
from fastapi.testclient import TestClient

BASE_URL = "http://localhost:8000"


def _pkce_pair(
    verifier: str = "next-task-pkce-verifier-0123456789abcdef0123456",
) -> tuple[str, str]:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def _mcp_rpc(
    client: TestClient, token: str, method: str, params: dict | None = None, req_id: int = 1
):
    payload: dict = {"jsonrpc": "2.0", "id": req_id, "method": method}
    if params is not None:
        payload["params"] = params
    return client.post(
        "/mcp",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
        },
        json=payload,
    )


def _create_pat(
    client: TestClient, permissions: list[str], name: str = "Gemini Chat"
) -> tuple[int, str]:
    resp = client.post(
        "/api/access-tokens",
        json={
            "name": name,
            "current_password": "correct horse",
            "permissions": permissions,
        },
    )
    assert resp.status_code == 201, resp.text
    data = resp.json()
    return int(data["id"]), str(data["token"])


def _complete_oauth(
    client: TestClient,
    pat: str,
    *,
    redirect_uri: str = "https://gemini.google.com/oauth/callback",
    client_name: str = "Gemini Chat",
) -> tuple[dict, str, str]:
    reg = client.post(
        "/register",
        json={
            "client_name": client_name,
            "redirect_uris": [redirect_uri],
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "client_secret_post",
        },
    )
    assert reg.status_code == 201, reg.text
    info = reg.json()
    client_id = info["client_id"]
    client_secret = info["client_secret"]

    verifier, challenge = _pkce_pair()
    auth_resp = client.get(
        "/authorize",
        params={
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": "nt-state-42",
            "scope": "tasks",
            "resource": f"{BASE_URL}/mcp",
        },
        follow_redirects=False,
    )
    assert auth_resp.status_code == 302, auth_resp.text
    consent_url = auth_resp.headers["location"]
    assert "/oauth/consent?txn=" in consent_url

    consent_get = client.get(consent_url)
    assert consent_get.status_code == 200
    assert consent_get.headers["x-frame-options"] == "DENY"
    csrf = re.search(r'name="csrf_token" value="([^"]+)"', consent_get.text).group(1)
    txn = re.search(r'name="txn" value="([^"]+)"', consent_get.text).group(1)

    consent_post = client.post(
        "/oauth/consent",
        data={
            "txn": txn,
            "csrf_token": csrf,
            "pat": pat,
            "action": "approve",
        },
        follow_redirects=False,
    )
    assert consent_post.status_code == 302, consent_post.text
    qs = parse_qs(urlparse(consent_post.headers["location"]).query)
    assert qs["state"] == ["nt-state-42"]
    code = qs["code"][0]

    token_resp = client.post(
        "/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "client_id": client_id,
            "client_secret": client_secret,
            "code_verifier": verifier,
            "resource": f"{BASE_URL}/mcp",
        },
    )
    assert token_resp.status_code == 200, token_resp.text
    return token_resp.json(), client_id, client_secret


def test_mcp_oauth_discovery_and_dcr() -> None:
    with TestClient(app, base_url=BASE_URL) as client:
        assert client.get("/api/health").status_code == 200

        as_meta = client.get("/.well-known/oauth-authorization-server")
        assert as_meta.status_code == 200
        assert "S256" in as_meta.json()["code_challenge_methods_supported"]

        for path in (
            "/.well-known/oauth-protected-resource",
            "/.well-known/oauth-protected-resource/mcp",
        ):
            prm = client.get(path)
            assert prm.status_code == 200, path
            assert prm.json()["resource"] == f"{BASE_URL}/mcp"

        unauth = client.post(
            "/mcp",
            headers={"Accept": "application/json, text/event-stream"},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
        assert unauth.status_code == 401
        assert "resource_metadata=" in unauth.headers.get("www-authenticate", "")

        # Any HTTPS client is accepted (Gemini, Claude, ChatGPT, etc.)
        ok = client.post(
            "/register",
            json={
                "client_name": "Claude",
                "redirect_uris": ["https://claude.ai/api/mcp/auth_callback"],
                "grant_types": ["authorization_code", "refresh_token"],
                "response_types": ["code"],
            },
        )
        assert ok.status_code == 201

        # Non-HTTPS non-localhost is rejected
        bad = client.post(
            "/register",
            json={
                "client_name": "Bad",
                "redirect_uris": ["http://evil.example.com/cb"],
                "grant_types": ["authorization_code", "refresh_token"],
                "response_types": ["code"],
            },
        )
        assert bad.status_code == 400


def test_mcp_oauth_end_to_end_tools_permissions_and_pat_kill_switch(create_user) -> None:
    user = create_user("mcp@example.com")
    with TestClient(app, base_url=BASE_URL) as client:
        login = client.post(
            "/api/auth/login", json={"email": user.email, "password": "correct horse"}
        )
        assert login.status_code == 200

        pat_id, rw_pat = _create_pat(
            client,
            ["tasks:read", "tasks:write", "tags:read", "tags:write", "pomodoro:read"],
            name="Gemini RW",
        )
        _, ro_pat = _create_pat(client, ["tasks:read"], name="Gemini RO")

        tokens, client_id, client_secret = _complete_oauth(client, rw_pat)
        access_token = tokens["access_token"]
        refresh_token = tokens["refresh_token"]
        assert access_token.startswith("nt_at_")
        assert refresh_token.startswith("nt_rt_")

        # Tools list excludes permanent delete_task / delete_tag
        tools_resp = _mcp_rpc(client, access_token, "tools/list")
        assert tools_resp.status_code == 200, tools_resp.text
        tools = {t["name"]: t for t in tools_resp.json()["result"]["tools"]}
        assert "list_tasks" in tools
        assert "create_task" in tools
        assert "abandon_task" in tools
        assert "delete_task" not in tools
        assert "delete_tag" not in tools

        # Create tag + task + finish + reopen + abandon + restore
        tag_resp = _mcp_rpc(
            client,
            access_token,
            "tools/call",
            {"name": "create_tag", "arguments": {"name": "work"}},
        )
        assert not tag_resp.json()["result"]["isError"]
        tag_id = tag_resp.json()["result"]["structuredContent"]["id"]

        task_resp = _mcp_rpc(
            client,
            access_token,
            "tools/call",
            {
                "name": "create_task",
                "arguments": {
                    "title": "Ship Next Task MCP",
                    "priority": 3,
                    "tag_ids": [tag_id],
                },
            },
        )
        assert not task_resp.json()["result"]["isError"]
        task_id = task_resp.json()["result"]["structuredContent"]["id"]

        listed = _mcp_rpc(
            client,
            access_token,
            "tools/call",
            {"name": "list_tasks", "arguments": {"actionable": True}},
        )
        assert len(listed.json()["result"]["structuredContent"]["result"]) == 1

        # Static read-only PAT works for list_tasks, rejected for create_task and list_tags
        ro_list = _mcp_rpc(
            client, ro_pat, "tools/call", {"name": "list_tasks", "arguments": {}}
        )
        assert ro_list.status_code == 200
        assert not ro_list.json()["result"]["isError"]

        ro_write = _mcp_rpc(
            client, ro_pat, "tools/call", {"name": "create_task", "arguments": {"title": "Nope"}}
        )
        assert ro_write.json()["result"]["isError"] is True
        assert "tasks:write" in ro_write.text

        ro_tags = _mcp_rpc(client, ro_pat, "tools/call", {"name": "list_tags", "arguments": {}})
        assert ro_tags.json()["result"]["isError"] is True
        assert "tags:read" in ro_tags.text

        # Abandon + restore task
        abandoned = _mcp_rpc(
            client,
            access_token,
            "tools/call",
            {"name": "abandon_task", "arguments": {"task_id": task_id}},
        )
        assert abandoned.json()["result"]["structuredContent"]["abandoned_at"] is not None
        restored = _mcp_rpc(
            client,
            access_token,
            "tools/call",
            {"name": "restore_task", "arguments": {"task_id": task_id}},
        )
        assert restored.json()["result"]["structuredContent"]["abandoned_at"] is None

        # Revoking the PAT in Settings immediately kills active OAuth access & refresh tokens
        rev = client.delete(f"/api/access-tokens/{pat_id}")
        assert rev.status_code == 204

        killed = _mcp_rpc(client, access_token, "tools/list")
        assert killed.status_code == 401

        killed_ref = client.post(
            "/token",
            data={
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
                "client_id": client_id,
                "client_secret": client_secret,
            },
        )
        assert killed_ref.status_code == 400
