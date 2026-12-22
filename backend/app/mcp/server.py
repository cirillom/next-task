from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime
from typing import Any, Literal, TypeVar

from fastapi import HTTPException
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions, RevocationOptions
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.shared.auth import ProtectedResourceMetadata
from mcp.types import ToolAnnotations
from pydantic import AnyHttpUrl
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.auth.permissions import Permission
from app.config import Settings
from app.database import SessionLocal
from app.mcp.oauth_provider import CONSENT_PATH, NextTaskOAuthProvider
from app.mcp.oauth_store import OAuthStore
from app.models import User
from app.routes import drafts as draft_routes
from app.routes import pomodoro as pomodoro_routes
from app.routes import tags as tag_routes
from app.routes import tasks as task_routes
from app.schemas import BlockCreate, BlockReblock, TagCreate, TagUpdate, TaskCreate, TaskUpdate

T = TypeVar("T")

_MCP_INSTRUCTIONS = """
Next Task MCP server for reading and managing score-ranked tasks, drafts, tags, and Pomodoro
sessions in the user's self-hosted Next Task account.

## Workflow
- Call `list_tags` and `list_tasks` before creating or updating tasks so you reuse existing
  tag IDs, parent task IDs, and avoid duplicates.
- Tasks are score-ranked (`ranking_score` desc). Use `list_tasks(actionable=True)` to see what
  the user should work on next (unfinished, unblocked leaf tasks).
- Drafts (`list_drafts` / `create_draft`) have `priority=0` and are for quick capture before
  triage.
- Permanent `delete_task` and `delete_tag` are disabled on MCP for safety; use `abandon_task`
  (reversible via `restore_task`) instead.
""".strip()

_READ_ANNOTATIONS = ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=False,
)
_WRITE_ANNOTATIONS = ToolAnnotations(
    readOnlyHint=False,
    destructiveHint=False,
    idempotentHint=False,
    openWorldHint=False,
)
_IDEMPOTENT_WRITE_ANNOTATIONS = ToolAnnotations(
    readOnlyHint=False,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=False,
)


def _dump(value: Any) -> Any:
    if value is None:
        return None
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, list):
        return [_dump(item) for item in value]
    return value


def create_mcp_server(
    *,
    settings: Settings,
    oauth_store: OAuthStore,
) -> tuple[FastMCP, NextTaskOAuthProvider]:
    provider = NextTaskOAuthProvider(settings=settings, oauth_store=oauth_store)

    issuer_url = AnyHttpUrl(settings.resolved_mcp_public_url)
    resource_url = AnyHttpUrl(settings.mcp_resource_url)
    docs_url = AnyHttpUrl(f"{settings.resolved_mcp_public_url}/api/docs")

    auth_settings = AuthSettings(
        issuer_url=issuer_url,
        resource_server_url=resource_url,
        service_documentation_url=docs_url,
        client_registration_options=ClientRegistrationOptions(
            enabled=True,
            valid_scopes=["tasks"],
            default_scopes=["tasks"],
        ),
        revocation_options=RevocationOptions(enabled=True),
        required_scopes=None,
        validate_token_resource=True,
    )

    transport_security = TransportSecuritySettings(enable_dns_rebinding_protection=False)

    mcp = FastMCP(
        name="Next Task",
        instructions=_MCP_INSTRUCTIONS,
        auth_server_provider=provider,
        auth=auth_settings,
        streamable_http_path="/mcp",
        stateless_http=True,
        json_response=True,
        transport_security=transport_security,
    )

    @mcp.custom_route(CONSENT_PATH, methods=["GET"])
    async def oauth_consent_get(request: Request) -> Response:
        return await provider.handle_consent_get(request)

    @mcp.custom_route(CONSENT_PATH, methods=["POST"])
    async def oauth_consent_post(request: Request) -> Response:
        return await provider.handle_consent_post(request)

    prm_metadata = ProtectedResourceMetadata(
        resource=resource_url,
        authorization_servers=[issuer_url],
        scopes_supported=["tasks"],
        resource_name="Next Task",
        resource_documentation=docs_url,
    )
    prm_cors_headers = {
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Methods": "GET, OPTIONS",
        "Access-Control-Allow-Headers": "*",
    }

    @mcp.custom_route("/.well-known/oauth-protected-resource", methods=["GET", "OPTIONS"])
    async def prm_root_alias(request: Request) -> Response:
        if request.method == "OPTIONS":
            return Response(status_code=204, headers=prm_cors_headers)
        return JSONResponse(
            prm_metadata.model_dump(mode="json", exclude_none=True),
            headers=prm_cors_headers,
        )

    def _run_db(
        *required_permissions: Permission,
        write: bool = False,
        action: Callable[[Session, User], T],
    ) -> T:
        token = get_access_token()
        if token is None or not token.claims:
            raise ValueError("Authentication required.")
        if write and settings.mcp_read_only:
            raise ValueError(
                "MCP server is currently in read-only mode (NEXT_TASK_MCP_READ_ONLY=true)."
            )
        granted = set(token.claims.get("permissions", []))
        missing = [p for p in required_permissions if p not in granted]
        if missing:
            raise ValueError(
                f"Token lacks required permission(s): {', '.join(missing)}."
            )
        user_id = int(token.claims["user_id"])
        with SessionLocal() as db:
            user = db.get(User, user_id)
            if user is None:
                raise ValueError("Authenticated user no longer exists.")
            try:
                return action(db, user)
            except HTTPException as exc:
                db.rollback()
                raise ValueError(str(exc.detail)) from exc
            except IntegrityError as exc:
                db.rollback()
                raise ValueError("Database constraint conflict.") from exc

    # ==================== TASK TOOLS ====================

    @mcp.tool(annotations=_READ_ANNOTATIONS)
    def list_tasks(
        finished: bool | None = False,
        abandoned: Literal["exclude", "only", "include"] = "exclude",
        tag_id: int | None = None,
        include_tag_ids: list[int] | None = None,
        exclude_tag_ids: list[int] | None = None,
        tag_match: Literal["all", "any"] = "all",
        blocked: bool | None = None,
        actionable: bool = False,
        search: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """List score-ranked tasks (highest `ranking_score` first).

        Use `actionable=True` to list unfinished, unblocked leaf tasks ready to work on.
        """
        capped = max(1, min(limit, 200))
        return _run_db(
            "tasks:read",
            action=lambda db, user: _dump(
                task_routes.list_tasks(
                    finished=finished,
                    abandoned=abandoned,
                    tag_id=tag_id,
                    include_tag_id=include_tag_ids,
                    exclude_tag_id=exclude_tag_ids,
                    tag_match=tag_match,
                    blocked=blocked,
                    actionable=actionable,
                    mine=False,
                    search=search,
                    db=db,
                    user=user,
                )[:capped]
            ),
        )

    @mcp.tool(annotations=_READ_ANNOTATIONS)
    def get_task(task_id: int) -> dict[str, Any]:
        """Get full details for a single task by numeric `task_id`."""
        return _run_db(
            "tasks:read",
            action=lambda db, user: _dump(task_routes.get_task(task_id=task_id, db=db, user=user)),
        )

    @mcp.tool(annotations=_READ_ANNOTATIONS)
    def list_drafts() -> list[dict[str, Any]]:
        """List unprioritized draft tasks (`priority=0`) waiting for triage."""
        return _run_db(
            "tasks:read",
            action=lambda db, user: _dump(draft_routes.list_drafts(db=db, user=user)),
        )

    @mcp.tool(annotations=_WRITE_ANNOTATIONS)
    def create_task(
        title: str,
        description: str | None = None,
        priority: int = 1,
        due_date: date | None = None,
        parent_task_id: int | None = None,
        tag_ids: list[int] | None = None,
    ) -> dict[str, Any]:
        """Create a prioritized task (`priority >= 1`). Look up `tag_ids` via `list_tags` first."""
        payload = TaskCreate(
            title=title,
            description=description,
            priority=priority,
            due_date=due_date,
            parent_task_id=parent_task_id,
            tag_ids=tag_ids or [],
        )
        return _run_db(
            "tasks:write",
            write=True,
            action=lambda db, user: _dump(
                task_routes.create_task(payload=payload, db=db, user=user)
            ),
        )

    @mcp.tool(annotations=_WRITE_ANNOTATIONS)
    def create_draft(
        title: str,
        description: str | None = None,
        due_date: date | None = None,
        parent_task_id: int | None = None,
        tag_ids: list[int] | None = None,
    ) -> dict[str, Any]:
        """Capture a quick draft task (`priority=0`) for later triage."""
        payload = draft_routes.DraftCreate(
            title=title,
            description=description,
            due_date=due_date,
            parent_task_id=parent_task_id,
            tag_ids=tag_ids,
        )
        return _run_db(
            "tasks:write",
            write=True,
            action=lambda db, user: _dump(
                draft_routes.create_draft(payload=payload, db=db, user=user)
            ),
        )

    @mcp.tool(annotations=_WRITE_ANNOTATIONS)
    def update_task(
        task_id: int,
        title: str | None = None,
        description: str | None = None,
        priority: int | None = None,
        due_date: date | None = None,
        parent_task_id: int | None = None,
        tag_ids: list[int] | None = None,
    ) -> dict[str, Any]:
        """Partially update an existing task. Only provided fields are modified."""
        data: dict[str, Any] = {}
        if title is not None:
            data["title"] = title
        if description is not None:
            data["description"] = description
        if priority is not None:
            data["priority"] = priority
        if due_date is not None:
            data["due_date"] = due_date
        if parent_task_id is not None:
            data["parent_task_id"] = parent_task_id
        if tag_ids is not None:
            data["tag_ids"] = tag_ids
        payload = TaskUpdate.model_validate(data)
        return _run_db(
            "tasks:write",
            write=True,
            action=lambda db, user: _dump(
                task_routes.update_task(task_id=task_id, payload=payload, db=db, user=user)
            ),
        )

    @mcp.tool(annotations=_IDEMPOTENT_WRITE_ANNOTATIONS)
    def finish_task(task_id: int) -> dict[str, Any]:
        """Mark a task (and its unfinished subtasks) as finished."""
        return _run_db(
            "tasks:write",
            write=True,
            action=lambda db, user: _dump(
                task_routes.finish_task(task_id=task_id, db=db, user=user)
            ),
        )

    @mcp.tool(annotations=_IDEMPOTENT_WRITE_ANNOTATIONS)
    def reopen_task(task_id: int) -> dict[str, Any]:
        """Reopen a finished task (and any finished ancestor tasks)."""
        return _run_db(
            "tasks:write",
            write=True,
            action=lambda db, user: _dump(
                task_routes.reopen_task(task_id=task_id, db=db, user=user)
            ),
        )

    @mcp.tool(annotations=_IDEMPOTENT_WRITE_ANNOTATIONS)
    def abandon_task(task_id: int) -> dict[str, Any]:
        """Abandon an unfinished task (reversible via `restore_task`)."""
        return _run_db(
            "tasks:write",
            write=True,
            action=lambda db, user: _dump(
                task_routes.abandon_task(task_id=task_id, db=db, user=user)
            ),
        )

    @mcp.tool(annotations=_IDEMPOTENT_WRITE_ANNOTATIONS)
    def restore_task(task_id: int) -> dict[str, Any]:
        """Restore a previously abandoned task."""
        return _run_db(
            "tasks:write",
            write=True,
            action=lambda db, user: _dump(
                task_routes.restore_task(task_id=task_id, db=db, user=user)
            ),
        )

    @mcp.tool(annotations=_WRITE_ANNOTATIONS)
    def block_task(
        task_id: int,
        reason: str | None = None,
        blocking_task_id: int | None = None,
        unblocked_at: datetime | None = None,
    ) -> dict[str, Any]:
        """Block a task with either a manual `reason` (optional future `unblocked_at`) or a
        `blocking_task_id` dependency.
        """
        payload = BlockCreate(
            reason=reason,
            blocking_task_id=blocking_task_id,
            unblocked_at=unblocked_at,
        )
        return _run_db(
            "tasks:write",
            write=True,
            action=lambda db, user: _dump(
                task_routes.block_task(task_id=task_id, payload=payload, db=db, user=user)
            ),
        )

    @mcp.tool(annotations=_IDEMPOTENT_WRITE_ANNOTATIONS)
    def unblock_task(task_id: int, block_id: int | None = None) -> dict[str, Any]:
        """Unblock a task. Pass `block_id` if the task has multiple active blockers."""

        def _op(db: Session, user: User) -> dict[str, Any]:
            if block_id is not None:
                return _dump(
                    task_routes.unblock_one(
                        task_id=task_id, block_id=block_id, db=db, user=user
                    )
                )
            return _dump(task_routes.unblock_task(task_id=task_id, db=db, user=user))

        return _run_db("tasks:write", write=True, action=_op)

    @mcp.tool(annotations=_WRITE_ANNOTATIONS)
    def reblock_task(task_id: int, unblocked_at: datetime | None = None) -> dict[str, Any]:
        """Re-apply the most recent manual block on a task (optional future `unblocked_at`)."""
        payload = BlockReblock(unblocked_at=unblocked_at)
        return _run_db(
            "tasks:write",
            write=True,
            action=lambda db, user: _dump(
                task_routes.reblock_task(task_id=task_id, payload=payload, db=db, user=user)
            ),
        )

    # ==================== TAG TOOLS ====================

    @mcp.tool(annotations=_READ_ANNOTATIONS)
    def list_tags() -> list[dict[str, Any]]:
        """List all tags with IDs, display names, hierarchy parents, and score values."""
        return _run_db(
            "tags:read",
            action=lambda db, user: _dump(tag_routes.list_tags(db=db, user=user)),
        )

    @mcp.tool(annotations=_WRITE_ANNOTATIONS)
    def create_tag(
        name: str,
        description: str | None = None,
        color: str | None = None,
        score_value: float = 0.0,
        parent_tag_id: int | None = None,
    ) -> dict[str, Any]:
        """Create a new tag (optionally nested under `parent_tag_id`)."""
        payload = TagCreate(
            name=name,
            description=description,
            color=color,
            score_value=score_value,
            parent_tag_id=parent_tag_id,
        )
        return _run_db(
            "tags:write",
            write=True,
            action=lambda db, user: _dump(
                tag_routes.create_tag(payload=payload, db=db, user=user)
            ),
        )

    @mcp.tool(annotations=_WRITE_ANNOTATIONS)
    def update_tag(
        tag_id: int,
        name: str | None = None,
        description: str | None = None,
        color: str | None = None,
        score_value: float | None = None,
    ) -> dict[str, Any]:
        """Partially update an existing tag."""
        data: dict[str, Any] = {}
        if name is not None:
            data["name"] = name
        if description is not None:
            data["description"] = description
        if color is not None:
            data["color"] = color
        if score_value is not None:
            data["score_value"] = score_value
        payload = TagUpdate.model_validate(data)
        return _run_db(
            "tags:write",
            write=True,
            action=lambda db, user: _dump(
                tag_routes.update_tag(tag_id=tag_id, payload=payload, db=db, user=user)
            ),
        )

    # ==================== POMODORO TOOLS ====================

    @mcp.tool(annotations=_READ_ANNOTATIONS)
    def get_pomodoro_session() -> dict[str, Any] | None:
        """Get the active Pomodoro session state (or null if none is active)."""
        return _run_db(
            "pomodoro:read",
            action=lambda db, user: _dump(
                pomodoro_routes.get_pomodoro_session(db=db, user=user)
            ),
        )

    @mcp.tool(annotations=_IDEMPOTENT_WRITE_ANNOTATIONS)
    def start_pomodoro() -> dict[str, Any]:
        """Start the current ready Pomodoro period."""
        return _run_db(
            "pomodoro:write",
            write=True,
            action=lambda db, user: _dump(
                pomodoro_routes.start_pomodoro_period(db=db, user=user)
            ),
        )

    @mcp.tool(annotations=_WRITE_ANNOTATIONS)
    def skip_pomodoro() -> dict[str, Any]:
        """Skip to the next Pomodoro phase."""
        return _run_db(
            "pomodoro:write",
            write=True,
            action=lambda db, user: _dump(
                pomodoro_routes.skip_pomodoro_period(db=db, user=user)
            ),
        )

    @mcp.tool(annotations=_IDEMPOTENT_WRITE_ANNOTATIONS)
    def dismiss_pomodoro() -> dict[str, Any]:
        """Dismiss a ringing Pomodoro alarm and advance to the next phase."""
        return _run_db(
            "pomodoro:write",
            write=True,
            action=lambda db, user: _dump(
                pomodoro_routes.dismiss_pomodoro_alarm(db=db, user=user)
            ),
        )

    return mcp, provider
