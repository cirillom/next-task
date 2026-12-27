import json
import socket
from collections.abc import Callable

import httpx
import pytest
from app.ai_schemas import AIModelRead, GeneratedTask
from app.database import SessionLocal
from app.models import AIConnection, User
from app.routes import ai as ai_routes
from app.services.ai import AIServiceError, Connection, generate_task_draft, list_models
from fastapi.testclient import TestClient
from sqlalchemy import select


@pytest.fixture(autouse=True)
def dns(monkeypatch) -> dict[str, list[str]]:
    """Names resolve to a public address unless a test says otherwise."""
    names: dict[str, list[str]] = {}

    def lookup(host, port, *_args):
        return [(None, None, None, "", (ip, port)) for ip in names.get(host, ["93.184.215.14"])]

    monkeypatch.setattr(socket, "getaddrinfo", lookup)
    return names


def save_key(client: TestClient, key: str = "AIza-test-key-with-enough-characters") -> dict:
    response = client.put("/api/integrations/gemini", json={"api_key": key})
    assert response.status_code == 200, response.text
    return response.json()


def test_gemini_key_is_encrypted_and_never_returned(
    logged_in_client: Callable[[str], TestClient],
) -> None:
    client = logged_in_client("owner@example.com")
    key = "AIza-test-key-with-enough-characters"

    invalid = client.put("/api/integrations/gemini", json={"api_key": " " * 20})
    assert invalid.status_code == 422

    assert client.get("/api/integrations/gemini").json()["configured"] is False
    status = save_key(client, key)
    assert status == {
        "provider": "gemini",
        "name": "Gemini",
        "active": True,
        "configured": True,
        "masked_key": "••••••••••••",
        "model": "gemini-3.1-flash-lite",
        "server": None,
    }
    assert key not in json.dumps(status)

    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == "owner@example.com"))
        assert user is not None
        saved = db.get(AIConnection, (user.id, "gemini"))
        assert saved is not None and saved.api_key_encrypted
        assert key not in saved.api_key_encrypted

    removed = client.delete("/api/integrations/gemini")
    assert removed.status_code == 200
    assert removed.json()["configured"] is False


def test_google_models_are_filtered_across_pages() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-goog-api-key"] == "secret-key"
        if request.url.params.get("pageToken") == "second":
            return httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "name": "models/gemini-2.5-pro",
                            "displayName": "Gemini 2.5 Pro",
                            "supportedGenerationMethods": ["generateContent"],
                        },
                        {
                            "name": "models/gemini-tts",
                            "supportedGenerationMethods": ["generateContent"],
                        },
                    ]
                },
            )
        return httpx.Response(
            200,
            json={
                "models": [
                    {
                        "name": "models/gemini-3.8-flash",
                        "displayName": "Gemini 3.8 Flash",
                        "supportedGenerationMethods": ["generateContent"],
                    },
                    {
                        "name": "models/text-embedding-004",
                        "supportedGenerationMethods": ["embedContent"],
                    },
                    {
                        "name": "models/gemini-3-pro-image",
                        "supportedGenerationMethods": ["generateContent"],
                    },
                ],
                "nextPageToken": "second",
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as http_client:
        models = list_models(Connection("gemini", "secret-key"), http_client)
    assert [(model.id, model.name) for model in models] == [
        ("gemini-2.5-pro", "Gemini 2.5 Pro"),
        ("gemini-3.8-flash", "Gemini 3.8 Flash"),
    ]


def test_selected_model_is_private_and_used_for_drafts(
    logged_in_client: Callable[[str], TestClient], monkeypatch
) -> None:
    owner = logged_in_client("owner@example.com")
    other = logged_in_client("other@example.com")
    assert owner.get("/api/integrations/gemini/models").status_code == 409
    assert (
        owner.put("/api/integrations/gemini/model", json={"model": "gemini-2.5-pro"}).status_code
        == 409
    )
    save_key(owner)
    save_key(other)
    monkeypatch.setattr(
        ai_routes,
        "list_models",
        lambda _key: [
            AIModelRead(id="gemini-2.5-pro", name="Gemini 2.5 Pro"),
            AIModelRead(id="gemini-3.8-flash", name="Gemini 3.8 Flash"),
        ],
    )
    assert len(owner.get("/api/integrations/gemini/models").json()) == 2
    assert (
        owner.put("/api/integrations/gemini/model", json={"model": "gemini-unknown"}).status_code
        == 422
    )
    selected = owner.put("/api/integrations/gemini/model", json={"model": "gemini-2.5-pro"})
    assert selected.status_code == 200
    assert selected.json()["model"] == "gemini-2.5-pro"
    assert owner.get("/api/integrations/gemini").json()["model"] == "gemini-2.5-pro"
    assert other.get("/api/integrations/gemini").json()["model"] == "gemini-3.1-flash-lite"

    captured: dict = {}

    def fake_generate(connection: Connection, _context: dict, _text: str) -> GeneratedTask:
        captured["model"] = connection.model
        return GeneratedTask(
            title="Draft",
            description=None,
            priority=1,
            due_date=None,
            tag_names=[],
        )

    monkeypatch.setattr(ai_routes, "generate_task_draft", fake_generate)
    draft = owner.post(
        "/api/task-drafts/from-text", json={"text": "Draft something"}
    )
    assert draft.status_code == 200, draft.text
    assert draft.json()["model"] == captured["model"] == "gemini-2.5-pro"

    assert owner.delete("/api/integrations/gemini").json()["model"] == "gemini-3.1-flash-lite"


def test_text_to_task_maps_only_user_tags(
    logged_in_client: Callable[[str], TestClient],
    monkeypatch,
) -> None:
    client = logged_in_client("owner@example.com")
    existing = client.post(
        "/api/tags", json={"name": "backend"}
    ).json()
    save_key(client)
    captured: dict = {}

    def fake_generate(connection: Connection, context: dict, text: str) -> GeneratedTask:
        captured.update(api_key=connection.api_key, context=context, text=text)
        return GeneratedTask(
            title="Ship task drafting",
            description="Add a reviewed **AI draft**.",
            priority=3,
            due_date="2026-09-08",
            tag_names=["#Backend", "ai", "AI", ""],
        )

    monkeypatch.setattr(ai_routes, "generate_task_draft", fake_generate)
    response = client.post(
        "/api/task-drafts/from-text",
        json={"text": "Have Team Mate ship AI task drafting by Tuesday"},
    )

    assert response.status_code == 200, response.text
    assert response.json() == {
        "title": "Ship task drafting",
        "description": "Add a reviewed **AI draft**.",
        "priority": 3,
        "due_date": "2026-09-08",
        "parent_task_id": None,
        "existing_tag_ids": [existing["id"]],
        "new_tag_names": ["ai"],
        "model": "gemini-3.1-flash-lite",
    }
    assert captured["api_key"] == "AIza-test-key-with-enough-characters"
    assert captured["text"].startswith("Have Team Mate")
    assert captured["context"]["existing_tags"] == ["backend"]
    assert "members" not in captured["context"]


def test_text_to_task_does_not_guess_between_duplicate_tag_names(
    logged_in_client: Callable[[str], TestClient],
    monkeypatch,
) -> None:
    client = logged_in_client("owner@example.com")
    work = client.post("/api/tags", json={"name": "Work"}).json()
    personal = client.post("/api/tags", json={"name": "Personal"}).json()
    work_review = client.post(
        "/api/tags", json={"name": "Review", "parent_tag_id": work["id"]}
    ).json()
    client.post("/api/tags", json={"name": "Review", "parent_tag_id": personal["id"]})
    save_key(client)
    captured: dict = {}

    def fake_generate(connection: Connection, context: dict, text: str) -> GeneratedTask:
        captured.update(context=context)
        return GeneratedTask(
            title="Review report",
            description=None,
            priority=1,
            due_date=None,
            tag_names=["Review", "Review (Work)"],
        )

    monkeypatch.setattr(ai_routes, "generate_task_draft", fake_generate)
    response = client.post("/api/task-drafts/from-text", json={"text": "Review report"})
    assert response.status_code == 200, response.text
    assert response.json()["existing_tag_ids"] == [work_review["id"]]
    assert response.json()["new_tag_names"] == []
    assert "Review (Work)" in captured["context"]["existing_tags"]
    assert "Review (Personal)" in captured["context"]["existing_tags"]


def test_text_to_task_includes_tag_parents_and_drops_ancestor_tags(
    logged_in_client: Callable[[str], TestClient],
    monkeypatch,
) -> None:
    client = logged_in_client("owner@example.com")
    work = client.post("/api/tags", json={"name": "Work"}).json()
    backend = client.post(
        "/api/tags", json={"name": "Backend", "parent_tag_id": work["id"]}
    ).json()
    fastapi = client.post(
        "/api/tags", json={"name": "FastAPI", "parent_tag_id": backend["id"]}
    ).json()
    urgent = client.post("/api/tags", json={"name": "Urgent"}).json()
    save_key(client)
    captured: dict = {}

    def fake_generate(connection: Connection, context: dict, text: str) -> GeneratedTask:
        captured.update(context=context)
        return GeneratedTask(
            title="Fix FastAPI endpoint",
            description=None,
            priority=2,
            due_date=None,
            tag_names=["Work", "Backend", "FastAPI", "Urgent"],
        )

    monkeypatch.setattr(ai_routes, "generate_task_draft", fake_generate)
    response = client.post(
        "/api/task-drafts/from-text", json={"text": "Fix urgent FastAPI endpoint"}
    )
    assert response.status_code == 200, response.text
    assert response.json()["existing_tag_ids"] == [fastapi["id"], urgent["id"]]
    assert response.json()["new_tag_names"] == []
    assert captured["context"]["tag_parents"] == {
        "Backend": ["Work"],
        "FastAPI": ["Backend"],
    }


def test_text_to_task_priority_uses_only_this_users_scale(
    logged_in_client: Callable[[str], TestClient],
    monkeypatch,
) -> None:
    owner = logged_in_client("owner@example.com")
    other = logged_in_client("other@example.com")
    for number in range(12):
        owner.post("/api/tasks", json={"title": f"Mine {number}", "priority": 20})
        other.post("/api/tasks", json={"title": f"Theirs {number}", "priority": 900})
    owner.post("/api/drafts", json={"title": "Drafts have no priority"})
    save_key(owner)
    urgency = 1

    def fake_generate(*_args) -> GeneratedTask:
        return GeneratedTask(
            title="T", description=None, priority=urgency, due_date=None, tag_names=[]
        )

    monkeypatch.setattr(ai_routes, "generate_task_draft", fake_generate)
    results = []
    for urgency in (1, 3):  # noqa: B007
        response = owner.post("/api/task-drafts/from-text", json={"text": "Anything"})
        results.append(response.json()["priority"])
    assert results == [20, 22]


def test_text_to_task_fills_valid_active_parent_task_and_ignores_ineligible_ids(
    logged_in_client: Callable[[str], TestClient],
    monkeypatch,
) -> None:
    client = logged_in_client("owner@example.com")
    other = logged_in_client("other@example.com")
    active = client.post("/api/tasks", json={"title": "Launch v2"}).json()
    finished = client.post("/api/tasks", json={"title": "Old task"}).json()
    assert client.post(f"/api/tasks/{finished['id']}/finish").status_code == 200
    draft = client.post("/api/drafts", json={"title": "Rough idea"}).json()
    abandoned = client.post("/api/tasks", json={"title": "Dropped task"}).json()
    assert client.post(f"/api/tasks/{abandoned['id']}/abandon").status_code == 200
    foreign = other.post("/api/tasks", json={"title": "Other user task"}).json()
    save_key(client)
    captured: dict = {}
    returned_parent_id: int | None = active["id"]

    def fake_generate(connection: Connection, context: dict, text: str) -> GeneratedTask:
        captured.update(context=context)
        return GeneratedTask(
            title="Write release notes",
            description=None,
            priority=2,
            due_date=None,
            parent_task_id=returned_parent_id,
            tag_names=[],
        )

    monkeypatch.setattr(ai_routes, "generate_task_draft", fake_generate)
    response = client.post(
        "/api/task-drafts/from-text", json={"text": "Write release notes for Launch v2"}
    )
    assert response.status_code == 200, response.text
    assert response.json()["parent_task_id"] == active["id"]
    assert captured["context"]["existing_tasks"] == [{"id": active["id"], "title": "Launch v2"}]

    for ineligible_id in (finished["id"], draft["id"], abandoned["id"], foreign["id"], 999999):
        returned_parent_id = ineligible_id
        invalid = client.post(
            "/api/task-drafts/from-text", json={"text": "Write release notes"}
        )
        assert invalid.status_code == 200, invalid.text
        assert invalid.json()["parent_task_id"] is None


def test_text_to_task_requires_own_key(
    logged_in_client: Callable[[str], TestClient],
    create_user: Callable[[str, str, str], User],
) -> None:
    owner = logged_in_client("owner@example.com")
    viewer = create_user("viewer@example.com")

    missing = owner.post(
        "/api/task-drafts/from-text",
        json={"text": "Create something"},
    )
    assert missing.status_code == 409

    viewer_client = TestClient(owner.app)
    viewer_client.post(
        "/api/auth/login",
        json={"email": viewer.email, "password": "correct horse"},
    )
    denied = viewer_client.post(
        "/api/task-drafts/from-text",
        json={"text": "Create something"},
    )
    assert denied.status_code == 409


def gemini_context() -> dict:
    return {
        "today": "2026-09-03",
        "members": [{"name": "Owner", "email": "owner@example.com"}],
        "existing_tags": [],
    }


def test_gemini_interactions_request_uses_structured_output() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-goog-api-key"] == "secret-key"
        body = json.loads(request.content)
        assert body["model"] == "gemini-2.5-pro"
        assert "max_output_tokens" not in body
        assert body["generation_config"] == {"max_output_tokens": 2_048}
        assert body["response_format"]["mime_type"] == "application/json"
        assert "status_name" not in body["response_format"]["schema"]["properties"]
        assert "parent_task_id" in body["response_format"]["schema"]["properties"]
        assert "parent_task_id" in body["response_format"]["schema"]["required"]
        assert "never use a tag together with its parent" in body["system_instruction"]
        assert "Calendar:" in body["input"] and "Buy groceries" in body["input"]
        assert (
            "omit their parent or ancestor tags"
            in body["response_format"]["schema"]["properties"]["tag_names"]["description"]
        )
        generated = {
            "title": "Buy groceries",
            "description": None,
            "priority": 1,
            "due_date": None,
            "parent_task_id": None,
            "tag_names": ["errands"],
        }
        return httpx.Response(
            200,
            json={
                "status": "completed",
                "steps": [
                    {
                        "type": "model_output",
                        "content": [{"type": "text", "text": json.dumps(generated)}],
                    }
                ],
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        draft = generate_task_draft(
            Connection("gemini", "secret-key", model="gemini-2.5-pro"),
            gemini_context(),
            "Buy groceries",
            client,
        )
    assert draft.title == "Buy groceries"
    assert draft.tag_names == ["errands"]


def test_gemini_request_error_keeps_useful_detail_and_redacts_key() -> None:
    api_key = "secret-key"

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={
                "error": {
                    "code": 400,
                    "status": "INVALID_ARGUMENT",
                    "message": f'Invalid JSON payload for {api_key}: unknown field "bad_field".',
                }
            },
        )

    with (
        httpx.Client(transport=httpx.MockTransport(handler)) as client,
        pytest.raises(AIServiceError) as caught,
    ):
        generate_task_draft(
            Connection("gemini", api_key, model="m"), gemini_context(), "Buy groceries", client
        )

    assert caught.value.status_code == 400
    assert "unknown field" in str(caught.value)
    assert api_key not in str(caught.value)
    assert "[redacted]" in str(caught.value)


GENERATED = {
    "title": "Buy groceries",
    "description": None,
    "priority": 1,
    "due_date": "2026-12-28",
    "parent_task_id": None,
    "tag_names": [],
}


def draft_with(connection: Connection, status: int, payload: dict, seen: list) -> GeneratedTask:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status, content=iter([json.dumps(payload).encode()]))

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        return generate_task_draft(connection, {"today": "2026-12-27"}, "Buy groceries", client)


def test_openai_draft_request_and_refusal() -> None:
    connection = Connection("openai", "sk-secret", model="gpt-6-luna")
    seen: list[httpx.Request] = []

    def message(part: dict) -> dict:
        return {
            "status": "completed",
            "output": [{"type": "reasoning"}, {"type": "message", "content": [part]}],
        }

    text = message({"type": "output_text", "text": json.dumps(GENERATED)})
    assert draft_with(connection, 200, text, seen).title == "Buy groceries"
    body = json.loads(seen[0].content)
    assert str(seen[0].url) == "https://api.openai.com/v1/responses"
    assert seen[0].headers["authorization"] == "Bearer sk-secret"
    assert body["text"]["format"]["strict"] is True
    assert body["store"] is False

    with pytest.raises(AIServiceError) as refused:
        draft_with(connection, 200, message({"type": "refusal", "refusal": "No"}), seen)
    assert refused.value.status_code == 422
    with pytest.raises(AIServiceError):
        draft_with(connection, 200, {"status": "incomplete", "output": []}, seen)


def test_claude_draft_request_and_stop_reasons() -> None:
    seen: list[httpx.Request] = []
    done = {
        "stop_reason": "end_turn",
        "content": [
            {"type": "thinking", "thinking": ""},
            {"type": "text", "text": json.dumps(GENERATED)},
        ],
    }
    connection = Connection("anthropic", "sk-ant-secret", model="claude-opus-5-6")
    assert draft_with(connection, 200, done, seen).title == "Buy groceries"
    body = json.loads(seen[0].content)
    assert seen[0].headers["x-api-key"] == "sk-ant-secret"
    assert seen[0].headers["anthropic-beta"] == "server-side-fallback-2026-07-01"
    assert body["fallbacks"] == "default"
    schema = body["output_config"]["format"]["schema"]
    # Claude answers 400 to these limits.
    assert not {"minimum", "maximum", "maxItems"} & {
        key for field in schema["properties"].values() for key in field
    }

    draft_with(Connection("anthropic", "k", model="claude-haiku-5-5"), 200, done, seen)
    assert "fallbacks" not in json.loads(seen[1].content)
    for reason, status in (
        ("refusal", 422),
        ("max_tokens", 502),
        ("schema_enforcement_failed", 502),
    ):
        with pytest.raises(AIServiceError) as stopped:
            draft_with(connection, 200, {**done, "stop_reason": reason}, seen)
        assert stopped.value.status_code == status


def test_ollama_draft_request_and_string_errors() -> None:
    connection = Connection("ollama", server="https://ollama.example:8443", model="gemma4:e4b")
    seen: list[httpx.Request] = []
    reply = {"message": {"content": json.dumps(GENERATED)}, "done_reason": "stop"}
    assert draft_with(connection, 200, reply, seen).title == "Buy groceries"
    # The request goes to the checked address; the name is kept for the certificate and proxy.
    assert str(seen[0].url) == "https://93.184.215.14:8443/api/chat"
    assert seen[0].headers["host"] == "ollama.example:8443"
    assert seen[0].extensions["sni_hostname"] == "ollama.example"
    assert "authorization" not in seen[0].headers
    assert json.loads(seen[0].content)["options"]["num_ctx"] >= 16_384

    # The app corrects a date the model copied wrongly.
    wrong = {**GENERATED, "date_words": "on tuesday", "due_date": "2027-01-01"}
    reply = {"message": {"content": json.dumps(wrong)}, "done_reason": "stop"}
    assert str(draft_with(connection, 200, reply, seen).due_date) == "2026-12-29"

    with pytest.raises(AIServiceError, match="not found"):
        draft_with(connection, 404, {"error": "model not found"}, seen)
    invalid = {"message": {"content": json.dumps({**GENERATED, "priority": 9})}}
    with pytest.raises(AIServiceError):
        draft_with(connection, 200, invalid, seen)


@pytest.mark.parametrize(
    ("provider", "payload", "expected"),
    [
        (
            "openai",
            {"data": [{"id": name} for name in ("gpt-6.3-astra", "gpt-4", "gpt-audio", "sora-2")]},
            ["gpt-6.3-astra"],
        ),
        (
            "anthropic",
            {
                "data": [
                    {
                        "id": "claude-opus-5-6",
                        "capabilities": {"structured_outputs": {"supported": True}},
                    },
                    {"id": "claude-old", "capabilities": None},
                ]
            },
            ["claude-opus-5-6"],
        ),
        (
            "ollama",
            {
                "models": [
                    {"name": "big", "size": 9, "capabilities": ["completion"]},
                    {"name": "small", "size": 3, "capabilities": ["completion"]},
                    {"name": "embed", "size": 1, "capabilities": ["embedding"]},
                ]
            },
            ["small", "big"],
        ),
    ],
)
def test_model_lists_keep_only_usable_models(provider, payload, expected) -> None:
    transport = httpx.MockTransport(
        lambda _request: httpx.Response(200, content=iter([json.dumps(payload).encode()]))
    )
    with httpx.Client(transport=transport) as client:
        models = list_models(Connection(provider, "key", "https://ollama.example"), client)
    assert [model.id for model in models] == expected


@pytest.mark.parametrize(
    "addresses",
    [
        ["127.0.0.1"],
        ["10.0.0.5"],
        ["172.17.0.1"],
        ["192.168.1.20"],
        ["100.64.0.1"],
        ["169.254.169.254"],
        ["0.0.0.0"],
        ["224.0.0.1"],
        ["93.184.215.14", "10.0.0.5"],
        [],
    ],
)
def test_ollama_never_contacts_private_addresses(dns, addresses) -> None:
    dns["ollama.example"] = addresses
    seen: list[httpx.Request] = []
    connection = Connection("ollama", "key", "https://ollama.example", "m")
    with pytest.raises(AIServiceError) as refused:
        draft_with(connection, 200, {}, seen)
    assert refused.value.status_code == 422
    assert seen == []


def test_ollama_replies_are_limited_and_redirects_ignored(monkeypatch) -> None:
    connection = Connection("ollama", "key", "https://ollama.example", "m")
    monkeypatch.setattr("app.services.ai.OLLAMA_REPLY_BYTES", 10)
    with pytest.raises(AIServiceError):
        draft_with(connection, 200, {"message": "x" * 50}, [])
    seen: list[httpx.Request] = []
    with pytest.raises(AIServiceError):
        draft_with(connection, 302, {}, seen)
    assert len(seen) == 1


def test_each_user_saves_their_own_ollama_server(
    logged_in_client: Callable[[str], TestClient], monkeypatch
) -> None:
    client = logged_in_client("owner@example.com")
    contacted: list[tuple[str, str]] = []

    def fake_models(connection: Connection) -> list[AIModelRead]:
        contacted.append((connection.server, connection.api_key))
        return [AIModelRead(id="gemma4:e4b", name="gemma4:e4b")]

    monkeypatch.setattr(ai_routes, "list_models", fake_models)
    path = "/api/integrations/ollama"
    for bad in ("http://ollama.example", "https://u:p@ollama.example", "ollama", "file:///x", None):
        assert client.put(path, json={"server": bad}).status_code == 422
    assert client.put(path, json={"server": "https://a.example", "api_key": "é"}).status_code == 422
    assert contacted == []

    saved = client.put(path, json={"server": " https://a.example/ ", "api_key": "short"}).json()
    assert (saved["active"], saved["server"], saved["model"]) == (
        True,
        "https://a.example",
        "gemma4:e4b",
    )
    assert saved["masked_key"] and "short" not in json.dumps(saved)
    client.put(path, json={"server": "https://a.example", "api_key": ""})
    client.put(path, json={"server": "https://b.example", "api_key": ""})
    # A saved key stays with its server and is never sent to another one.
    assert contacted == [
        ("https://a.example", "short"),
        ("https://a.example", "short"),
        ("https://b.example", ""),
    ]
    other = logged_in_client("other@example.com")
    assert other.get(path).json()["server"] is None


def test_switching_and_removing_providers(
    logged_in_client: Callable[[str], TestClient],
) -> None:
    client = logged_in_client("owner@example.com")

    def active() -> list[str]:
        return [
            item["provider"] for item in client.get("/api/integrations").json() if item["active"]
        ]

    save_key(client)
    key = {"api_key": "sk-ant-test-key-with-enough-characters"}
    assert client.put("/api/integrations/anthropic", json=key).status_code == 200
    assert active() == ["anthropic"]
    assert client.post("/api/integrations/openai/activate").status_code == 409
    assert client.post("/api/integrations/gemini/activate").status_code == 200
    assert active() == ["gemini"]
    client.delete("/api/integrations/gemini")
    assert active() == ["anthropic"]
    client.delete("/api/integrations/anthropic")
    assert active() == []
    assert client.put("/api/integrations/unknown", json=key).status_code == 422
