from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.security import require_permissions
from app.database import get_db
from app.i18n import localized
from app.models import Tag, Task, User
from app.pomodoro_models import PomodoroSession, PomodoroSettings
from app.pomodoro_schemas import (
    NextScope,
    PomodoroSessionCreate,
    PomodoroSessionRead,
    PomodoroSessionScopeUpdate,
    PomodoroSessionTaskUpdate,
    PomodoroSettingsRead,
    PomodoroSettingsUpdate,
)

router = APIRouter(prefix="/api/pomodoro", tags=["pomodoro"])

DEFAULT_SETTINGS = PomodoroSettingsRead(
    focus_minutes=25,
    short_break_minutes=5,
    long_break_minutes=15,
    short_breaks_before_long=3,
    alert_mode="notification",
)


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _settings(db: Session, user_id: int) -> PomodoroSettingsRead:
    settings = db.scalar(select(PomodoroSettings).where(PomodoroSettings.user_id == user_id))
    if settings is None:
        return DEFAULT_SETTINGS
    return PomodoroSettingsRead.model_validate(settings, from_attributes=True)


def _duration(settings: PomodoroSettingsRead, phase: str) -> timedelta:
    if phase == "focus":
        minutes = settings.focus_minutes
    elif phase == "short-break":
        minutes = settings.short_break_minutes
    else:
        minutes = settings.long_break_minutes
    return timedelta(minutes=minutes)


def _advance(session: PomodoroSession, settings: PomodoroSettingsRead) -> None:
    if session.phase == "focus":
        if session.short_breaks_taken >= settings.short_breaks_before_long:
            session.phase = "long-break"
        else:
            session.phase = "short-break"
            session.short_breaks_taken += 1
    else:
        if session.phase == "long-break":
            session.short_breaks_taken = 0
        session.phase = "focus"
    session.state = "ready"
    session.ends_at = None


def _reconcile(
    db: Session, session: PomodoroSession, settings: PomodoroSettingsRead, now: datetime
) -> None:
    if session.task_id is not None:
        task = db.get(Task, session.task_id)
        if task is not None and task.abandoned_by_task_id is not None:
            session.task_id = None
            db.commit()
    if session.state != "running" or session.ends_at is None or _utc(session.ends_at) > now:
        return
    if settings.alert_mode == "alarm":
        session.state = "ringing"
    else:
        _advance(session, settings)
    db.commit()
    db.refresh(session)


def _session_read(session: PomodoroSession, now: datetime) -> PomodoroSessionRead:
    values = {
        key: getattr(session, key)
        for key in (
            "tag_id",
            "task_id",
            "phase",
            "state",
            "short_breaks_taken",
            "ends_at",
        )
    }
    scope = (
        NextScope.model_validate_json(session.scope_json)
        if session.scope_json
        else NextScope(include_tag_ids=[session.tag_id] if session.tag_id is not None else [])
    )
    return PomodoroSessionRead.model_validate({**values, "scope": scope, "server_now": now})


def _same_scope(left: NextScope, right: NextScope) -> bool:
    return (
        set(left.include_tag_ids) == set(right.include_tag_ids)
        and set(left.exclude_tag_ids) == set(right.exclude_tag_ids)
        and left.tag_match == right.tag_match
    )


def _get_session(db: Session, user_id: int) -> PomodoroSession | None:
    return db.scalar(select(PomodoroSession).where(PomodoroSession.user_id == user_id))


def _require_session(db: Session, user_id: int) -> PomodoroSession:
    session = _get_session(db, user_id)
    if session is None:
        raise HTTPException(status_code=404, detail=localized("api.noActivePomodoroSession"))
    return session


def _validate_scope(
    db: Session,
    user_id: int,
    tag_id: int | None,
    task_id: int | None,
    scope: NextScope | None = None,
) -> None:
    if tag_id is not None:
        tag = db.scalar(select(Tag).where(Tag.id == tag_id, Tag.user_id == user_id))
        if tag is None:
            raise HTTPException(status_code=422, detail=localized("api.tagMustBelongToTheUser"))
    if scope:
        scoped_tag_ids = set(scope.include_tag_ids + scope.exclude_tag_ids)
        tags = db.scalars(select(Tag).where(Tag.id.in_(scoped_tag_ids))).all()
        if len(tags) != len(scoped_tag_ids) or any(tag.user_id != user_id for tag in tags):
            raise HTTPException(
                status_code=422, detail=localized("api.sessionTagsMustBelongToTheUser")
            )
    if task_id is not None:
        task = db.scalar(select(Task).where(Task.id == task_id, Task.user_id == user_id))
        if task is None:
            raise HTTPException(status_code=422, detail=localized("api.taskMustBelongToTheUser"))
        if task.abandoned_by_task_id is not None:
            raise HTTPException(
                status_code=422, detail=localized("api.abandonedTasksCannotBeSelectedForFocus")
            )


@router.get("/settings", response_model=PomodoroSettingsRead)
def get_pomodoro_settings(
    db: Session = Depends(get_db),
    user: User = Depends(require_permissions("pomodoro:read")),
) -> PomodoroSettingsRead:
    return _settings(db, user.id)


@router.put("/settings", response_model=PomodoroSettingsRead)
def update_pomodoro_settings(
    payload: PomodoroSettingsUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_permissions("pomodoro:write")),
) -> PomodoroSettingsRead:
    settings = db.scalar(select(PomodoroSettings).where(PomodoroSettings.user_id == user.id))
    if settings is None:
        settings = PomodoroSettings(user_id=user.id, **payload.model_dump())
        db.add(settings)
    else:
        for key, value in payload.model_dump().items():
            setattr(settings, key, value)
    db.commit()
    db.refresh(settings)
    return PomodoroSettingsRead.model_validate(settings, from_attributes=True)


@router.get("/session", response_model=PomodoroSessionRead | None)
def get_pomodoro_session(
    db: Session = Depends(get_db),
    user: User = Depends(require_permissions("pomodoro:read")),
) -> PomodoroSessionRead | None:
    session = _get_session(db, user.id)
    if session is None:
        return None
    now = datetime.now(UTC)
    _reconcile(db, session, _settings(db, user.id), now)
    return _session_read(session, now)


@router.post("/session", response_model=PomodoroSessionRead, status_code=status.HTTP_201_CREATED)
def create_pomodoro_session(
    payload: PomodoroSessionCreate,
    response: Response,
    db: Session = Depends(get_db),
    user: User = Depends(require_permissions("pomodoro:write")),
) -> PomodoroSessionRead:
    existing = _get_session(db, user.id)
    now = datetime.now(UTC)
    if existing is not None:
        _reconcile(db, existing, _settings(db, user.id), now)
        response.status_code = status.HTTP_200_OK
        return _session_read(existing, now)

    _validate_scope(db, user.id, payload.tag_id, payload.task_id, payload.scope)
    session = PomodoroSession(
        user_id=user.id,
        **payload.model_dump(exclude={"scope"}),
        scope_json=payload.scope.model_dump_json() if payload.scope else None,
    )
    db.add(session)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = _require_session(db, user.id)
        response.status_code = status.HTTP_200_OK
        return _session_read(existing, datetime.now(UTC))
    db.refresh(session)
    return _session_read(session, now)


@router.put("/session/task", response_model=PomodoroSessionRead)
def update_pomodoro_session_task(
    payload: PomodoroSessionTaskUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_permissions("pomodoro:write")),
) -> PomodoroSessionRead:
    session = _require_session(db, user.id)
    _validate_scope(
        db,
        user.id,
        session.tag_id,
        payload.task_id,
        _session_read(session, datetime.now(UTC)).scope,
    )
    session.task_id = payload.task_id
    db.commit()
    db.refresh(session)
    return _session_read(session, datetime.now(UTC))


@router.put("/session/scope", response_model=PomodoroSessionRead)
def update_pomodoro_session_scope(
    payload: PomodoroSessionScopeUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_permissions("pomodoro:write")),
) -> PomodoroSessionRead:
    session = _require_session(db, user.id)
    if not _same_scope(_session_read(session, datetime.now(UTC)).scope, payload.expected_scope):
        raise HTTPException(
            status_code=409, detail=localized("api.sessionScopeChangedOnAnotherDevice")
        )
    _validate_scope(db, user.id, None, None, payload.scope)
    previous_scope_json = session.scope_json
    scope_condition = (
        PomodoroSession.scope_json.is_(None)
        if previous_scope_json is None
        else PomodoroSession.scope_json == previous_scope_json
    )
    result = db.execute(
        update(PomodoroSession)
        .where(PomodoroSession.user_id == user.id, scope_condition)
        .values(scope_json=payload.scope.model_dump_json())
    )
    if result.rowcount != 1:
        db.rollback()
        raise HTTPException(
            status_code=409, detail=localized("api.sessionScopeChangedOnAnotherDevice")
        )
    db.commit()
    db.refresh(session)
    return _session_read(session, datetime.now(UTC))


@router.post("/session/start", response_model=PomodoroSessionRead)
def start_pomodoro_period(
    db: Session = Depends(get_db),
    user: User = Depends(require_permissions("pomodoro:write")),
) -> PomodoroSessionRead:
    session = _require_session(db, user.id)
    settings = _settings(db, user.id)
    now = datetime.now(UTC)
    _reconcile(db, session, settings, now)
    if session.state != "ready":
        return _session_read(session, now)
    session.state = "running"
    session.ends_at = now + _duration(settings, session.phase)
    db.commit()
    db.refresh(session)
    return _session_read(session, now)


@router.post("/session/skip", response_model=PomodoroSessionRead)
def skip_pomodoro_period(
    db: Session = Depends(get_db),
    user: User = Depends(require_permissions("pomodoro:write")),
) -> PomodoroSessionRead:
    session = _require_session(db, user.id)
    if session.state == "ringing":
        raise HTTPException(
            status_code=409, detail=localized("api.dismissTheAlarmBeforeContinuing")
        )
    _advance(session, _settings(db, user.id))
    db.commit()
    db.refresh(session)
    return _session_read(session, datetime.now(UTC))


@router.post("/session/dismiss", response_model=PomodoroSessionRead)
def dismiss_pomodoro_alarm(
    db: Session = Depends(get_db),
    user: User = Depends(require_permissions("pomodoro:write")),
) -> PomodoroSessionRead:
    session = _require_session(db, user.id)
    if session.state == "ringing":
        _advance(session, _settings(db, user.id))
        db.commit()
        db.refresh(session)
    return _session_read(session, datetime.now(UTC))


@router.delete("/session", status_code=status.HTTP_204_NO_CONTENT)
def delete_pomodoro_session(
    db: Session = Depends(get_db),
    user: User = Depends(require_permissions("pomodoro:write")),
) -> Response:
    session = _get_session(db, user.id)
    if session is not None:
        db.delete(session)
        db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
