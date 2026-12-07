"""The embedded widget uses existing API handlers with PAT-only access."""

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware

from app.i18n import Language, catalog, localized
from app.routes import auth, pomodoro, tags, tasks
from app.schemas import UserRead


def require_token(request: Request) -> None:
    if not request.headers.get("authorization"):
        raise HTTPException(status_code=401, detail=localized("api.notAuthenticated"))


app = FastAPI(docs_url=None, openapi_url=None)
# PhoneBox Custom HTML has an opaque origin; cookies are never accepted by this API.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["null"],
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
    allow_credentials=False,
)
api = APIRouter(dependencies=[Depends(require_token)])
api.add_api_route("/me", auth.me, methods=["GET"], response_model=UserRead)
api.add_api_route("/tasks", tasks.list_tasks, methods=["GET"])
api.add_api_route("/tasks/{task_id}", tasks.get_task, methods=["GET"])
api.add_api_route("/tasks/{task_id}/finish", tasks.finish_task, methods=["POST"])
api.add_api_route("/tags", tags.list_tags, methods=["GET"])
api.add_api_route("/settings", pomodoro.get_pomodoro_settings, methods=["GET"])
api.add_api_route("/session", pomodoro.get_pomodoro_session, methods=["GET"])
api.add_api_route("/session", pomodoro.create_pomodoro_session, methods=["POST"], status_code=201)
api.add_api_route("/session", pomodoro.delete_pomodoro_session, methods=["DELETE"], status_code=204)
api.add_api_route("/session/scope", pomodoro.update_pomodoro_session_scope, methods=["PUT"])
api.add_api_route("/session/task", pomodoro.update_pomodoro_session_task, methods=["PUT"])
api.add_api_route("/session/start", pomodoro.start_pomodoro_period, methods=["POST"])
api.add_api_route("/session/skip", pomodoro.skip_pomodoro_period, methods=["POST"])
api.add_api_route("/session/dismiss", pomodoro.dismiss_pomodoro_alarm, methods=["POST"])
app.include_router(api)


@app.get("/copy/{language}")
def widget_copy(language: Language) -> dict[str, str]:
    return {
        key.removeprefix("widget."): value
        for key, value in catalog(language).items()
        if key.startswith("widget.")
    }
