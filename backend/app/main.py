import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from html import escape

from fastapi import FastAPI, HTTPException, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from starlette.routing import Route

from app.config import get_settings
from app.i18n import LocalizedText, localized, parameters
from app.mcp.oauth_provider import CONSENT_PATH
from app.mcp.oauth_store import OAuthStore
from app.mcp.server import create_mcp_server
from app.phonebox import app as phonebox_api
from app.routes import (
    access_tokens,
    auth,
    drafts,
    gemini,
    invitations,
    notifications,
    password_recovery,
    pomodoro,
    references,
    settings,
    tags,
    tasks,
)

_MCP_PATHS = (
    "/.well-known/oauth-authorization-server",
    "/.well-known/oauth-protected-resource",
    "/.well-known/oauth-protected-resource/mcp",
    "/authorize",
    CONSENT_PATH,
    "/token",
    "/register",
    "/revoke",
    "/mcp",
)

class _McpDispatcher:
    def __init__(self) -> None:
        self.asgi_app = None

    async def __call__(self, scope, receive, send) -> None:
        assert self.asgi_app is not None
        await self.asgi_app(scope, receive, send)


_app_settings = get_settings()
_mcp_dispatch = _McpDispatcher()


@asynccontextmanager
async def _lifespan(_application: FastAPI) -> AsyncIterator[None]:
    current_settings = get_settings()
    if current_settings.mcp_enabled:
        oauth_store = OAuthStore(current_settings.resolved_mcp_oauth_db_path)
        mcp_server, _ = create_mcp_server(
            settings=current_settings,
            oauth_store=oauth_store,
        )
        _mcp_dispatch.asgi_app = mcp_server.streamable_http_app()
        async with mcp_server.session_manager.run():
            yield
    else:
        yield


app = FastAPI(
    title="Next Task",
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
    lifespan=_lifespan,
)


@app.exception_handler(HTTPException)
async def localized_http_error(_request: Request, error: HTTPException) -> JSONResponse:
    detail = error.detail
    return JSONResponse(
        status_code=error.status_code,
        headers=error.headers,
        content={
            "detail": str(detail),
            "code": detail.key if isinstance(detail, LocalizedText) else "api.httpError",
            "params": parameters(detail.values)
            if isinstance(detail, LocalizedText)
            else {"status": error.status_code},
        },
    )


@app.exception_handler(RequestValidationError)
async def localized_validation_error(request: Request, error: RequestValidationError):
    response = await request_validation_exception_handler(request, error)
    body = json.loads(response.body)
    for original, rendered in zip(error.errors(), body["detail"], strict=True):
        cause = original.get("ctx", {}).get("error")
        text = cause.args[0] if isinstance(cause, Exception) and cause.args else None
        code, values = "validation.invalidValue", {}
        if isinstance(text, LocalizedText):
            code, values = text.key, parameters(text.values)
        elif original["type"] == "missing":
            code = "validation.required"
        elif original["type"] in ("string_too_short", "string_too_long"):
            minimum = original["type"] == "string_too_short"
            code = "validation.minLength" if minimum else "validation.maxLength"
            values = {"count": original["ctx"]["min_length" if minimum else "max_length"]}
        elif original["type"] in ("literal_error", "enum"):
            code = "validation.invalidChoice"
        rendered.update(code=code, params=values)
        rendered.pop("input", None)
        rendered.pop("ctx", None)
    return JSONResponse(status_code=422, content=body)


app.include_router(auth.router)
app.include_router(access_tokens.router)
app.include_router(invitations.router)
app.include_router(password_recovery.router)
app.include_router(gemini.router)
app.include_router(pomodoro.router)
app.include_router(notifications.router)
app.include_router(references.router)
app.include_router(settings.router)
app.include_router(tags.router)
app.include_router(tasks.router)
app.include_router(drafts.router)
phonebox_api.add_exception_handler(HTTPException, localized_http_error)
phonebox_api.add_exception_handler(RequestValidationError, localized_validation_error)
app.mount("/api/phonebox", phonebox_api)


@app.get("/phonebox", include_in_schema=False)
@app.get("/phonebox/", include_in_schema=False)
@app.get("/phonebox/embed", include_in_schema=False)
def phonebox(request: Request) -> HTMLResponse:
    template = get_settings().frontend_dir / "phonebox.html"
    if not template.is_file():
        raise HTTPException(status_code=404, detail=localized("api.frontendHasNotBeenBuilt"))
    base = get_settings().public_app_url.rstrip("/") or str(request.base_url).rstrip("/")
    return HTMLResponse(
        template.read_text("utf-8").replace("__WIDGET_BASE__", escape(base, quote=True)),
        headers={"Cache-Control": "no-store"},
    )


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


if _app_settings.mcp_enabled:
    for _mcp_path in _MCP_PATHS:
        app.router.routes.append(
            Route(
                _mcp_path,
                endpoint=_mcp_dispatch,
                methods=["GET", "POST", "DELETE", "OPTIONS"],
                include_in_schema=False,
            )
        )


@app.get("/{requested_path:path}", include_in_schema=False)
def frontend(requested_path: str) -> FileResponse:
    if requested_path.startswith("api/"):
        raise HTTPException(status_code=404, detail=localized("api.notFound"))
    frontend_dir = get_settings().frontend_dir.resolve()
    requested_file = (frontend_dir / requested_path).resolve()
    if requested_file.is_relative_to(frontend_dir) and requested_file.is_file():
        return FileResponse(requested_file)
    index = frontend_dir / "index.html"
    if index.is_file():
        return FileResponse(index)
    raise HTTPException(status_code=404, detail=localized("api.frontendHasNotBeenBuilt"))
