from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.ai_schemas import (
    AIConnectionUpdate,
    AIModelRead,
    AIModelUpdate,
    AISettingsRead,
    ProviderId,
    TextToTaskDraft,
    TextToTaskRequest,
)
from app.auth.security import get_session_user, require_permissions
from app.database import get_db
from app.i18n import error_detail, localized
from app.models import AIConnection, Tag, TagRelationship, Task, User
from app.services.ai import (
    PROVIDER_NAMES,
    AIServiceError,
    Connection,
    clean_server,
    default_model,
    generate_task_draft,
    list_models,
)
from app.services.credentials import CredentialError, decrypt_credential, encrypt_credential
from app.services.tags import ancestor_ids, tag_display_names
from app.services.task_prompt import personal_priority

router = APIRouter(tags=["ai"])


def integration_status(db: Session, user: User, provider: ProviderId) -> AISettingsRead:
    saved = db.get(AIConnection, (user.id, provider))
    return AISettingsRead(
        provider=provider,
        name=PROVIDER_NAMES[provider],
        active=user.ai_provider == provider,
        configured=saved is not None,
        masked_key="••••••••••••" if saved and saved.api_key_encrypted else None,
        model=(saved.model if saved else None) or default_model(provider),
        server=saved.server if saved else None,
    )


def load_connection(db: Session, user: User, provider: ProviderId) -> Connection:
    saved = db.get(AIConnection, (user.id, provider))
    if saved is None:
        raise HTTPException(
            status_code=409,
            detail=localized("api.connectAiProviderFirst", provider=PROVIDER_NAMES[provider]),
        )
    try:
        api_key = decrypt_credential(saved.api_key_encrypted) if saved.api_key_encrypted else ""
    except CredentialError as error:
        raise HTTPException(status_code=503, detail=error_detail(error)) from error
    return Connection(
        provider, api_key, saved.server or "", saved.model or default_model(provider)
    )


def available_models(connection: Connection) -> list[AIModelRead]:
    try:
        return list_models(connection)
    except AIServiceError as error:
        raise HTTPException(status_code=error.status_code, detail=error_detail(error)) from error


@router.get("/api/integrations", response_model=list[AISettingsRead])
def list_ai_settings(
    db: Session = Depends(get_db),
    user: User = Depends(require_permissions("gemini:read")),
) -> list[AISettingsRead]:
    return [integration_status(db, user, provider) for provider in PROVIDER_NAMES]


@router.get("/api/integrations/{provider}", response_model=AISettingsRead)
def get_ai_settings(
    provider: ProviderId,
    db: Session = Depends(get_db),
    user: User = Depends(require_permissions("gemini:read")),
) -> AISettingsRead:
    return integration_status(db, user, provider)


@router.put("/api/integrations/{provider}", response_model=AISettingsRead)
def save_ai_connection(
    provider: ProviderId,
    payload: AIConnectionUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_session_user),
) -> AISettingsRead:
    values: dict[str, str | None] = {"api_key_encrypted": None, "server": None, "model": None}
    if provider == "ollama":
        server = clean_server(payload.server)
        if server is None:
            raise HTTPException(status_code=422, detail=localized("api.ollamaServerMustBePublic"))
        api_key = payload.api_key or ""
        saved = db.get(AIConnection, (user.id, provider))
        # Keep the saved key for the same server only; never send it to a different one.
        if not api_key and saved and saved.server == server:
            api_key = load_connection(db, user, provider).api_key
        models = available_models(Connection(provider, api_key, server))
        if not models:
            raise HTTPException(status_code=409, detail=localized("api.ollamaServerHasNoModels"))
        values.update(server=server, model=models[0].id)
    else:
        api_key = payload.api_key or ""
        if len(api_key) < 20:
            raise HTTPException(status_code=422, detail=localized("api.enterAnApiKey"))
    if api_key:
        try:
            values["api_key_encrypted"] = encrypt_credential(api_key)
        except CredentialError as error:
            raise HTTPException(status_code=503, detail=error_detail(error)) from error
    db.merge(AIConnection(user_id=user.id, provider=provider, **values))
    user.ai_provider = provider
    db.commit()
    return integration_status(db, user, provider)


@router.get("/api/integrations/{provider}/models", response_model=list[AIModelRead])
def get_ai_models(
    provider: ProviderId,
    db: Session = Depends(get_db),
    user: User = Depends(require_permissions("gemini:read")),
) -> list[AIModelRead]:
    return available_models(load_connection(db, user, provider))


@router.put("/api/integrations/{provider}/model", response_model=AISettingsRead)
def save_ai_model(
    provider: ProviderId,
    payload: AIModelUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_session_user),
) -> AISettingsRead:
    available = available_models(load_connection(db, user, provider))
    if payload.model not in {item.id for item in available}:
        raise HTTPException(status_code=422, detail=localized("api.chooseAnAvailableTextModel"))
    db.get(AIConnection, (user.id, provider)).model = payload.model
    db.commit()
    return integration_status(db, user, provider)


@router.post("/api/integrations/{provider}/activate", response_model=AISettingsRead)
def activate_ai_provider(
    provider: ProviderId,
    db: Session = Depends(get_db),
    user: User = Depends(get_session_user),
) -> AISettingsRead:
    load_connection(db, user, provider)
    user.ai_provider = provider
    db.commit()
    return integration_status(db, user, provider)


@router.delete("/api/integrations/{provider}", response_model=AISettingsRead)
def delete_ai_connection(
    provider: ProviderId,
    db: Session = Depends(get_db),
    user: User = Depends(get_session_user),
) -> AISettingsRead:
    db.execute(
        delete(AIConnection).where(
            AIConnection.user_id == user.id, AIConnection.provider == provider
        )
    )
    if user.ai_provider == provider:
        user.ai_provider = db.scalar(
            select(AIConnection.provider)
            .where(AIConnection.user_id == user.id)
            .order_by(AIConnection.provider)
        )
    db.commit()
    return integration_status(db, user, provider)


def _normalize_tag(value: str) -> str:
    return value.strip().removeprefix("#").strip().lower()


@router.post(
    "/api/task-drafts/from-text",
    response_model=TextToTaskDraft,
)
def text_to_task(
    payload: TextToTaskRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_permissions("gemini:write", "tasks:read", "tags:read")),
) -> TextToTaskDraft:
    if user.ai_provider is None:
        raise HTTPException(
            status_code=409, detail=localized("api.connectAnAiProviderBeforeTextToTask")
        )
    connection = load_connection(db, user, user.ai_provider)
    tags = list(
        db.scalars(select(Tag).where(Tag.user_id == user.id).order_by(Tag.name, Tag.id)).all()
    )
    tasks = [
        task
        for task in db.scalars(
            select(Task)
            .where(
                Task.user_id == user.id,
                Task.priority > 0,
                Task.finished_at.is_(None),
            )
            .order_by(Task.created_at.desc(), Task.id.desc())
        )
        .unique()
        .all()
        if task.abandoned_by_task_id is None
    ]
    display_names = tag_display_names(db, user.id)
    tag_ids = {item.id for item in tags}
    parents_by_child: dict[int, list[str]] = {}
    if tag_ids:
        for child_id, parent_id in db.execute(
            select(TagRelationship.child_tag_id, TagRelationship.parent_tag_id).where(
                TagRelationship.child_tag_id.in_(tag_ids),
                TagRelationship.parent_tag_id.in_(tag_ids),
            )
        ):
            parents_by_child.setdefault(child_id, []).append(display_names[parent_id])
    context = {
        "today": date.today().isoformat(),
        "existing_tags": [display_names[item.id] for item in tags],
        "tag_parents": {
            display_names[item.id]: sorted(parents_by_child[item.id])
            for item in tags
            if item.id in parents_by_child
        },
        "existing_tasks": [{"id": item.id, "title": item.title} for item in tasks],
    }
    try:
        generated = generate_task_draft(connection, context, payload.text)
    except AIServiceError as error:
        raise HTTPException(status_code=error.status_code, detail=error_detail(error)) from error

    tags_by_name: dict[str, list[Tag]] = {}
    for tag in tags:
        tags_by_name.setdefault(tag.name.casefold(), []).append(tag)
    tags_by_display = {display_names[item.id].casefold(): item for item in tags}
    existing_tag_ids: list[int] = []
    new_tag_names: list[str] = []
    seen_names: set[str] = set()
    for suggested in generated.tag_names:
        name = _normalize_tag(suggested)
        if not name or name.casefold() in seen_names:
            continue
        seen_names.add(name.casefold())
        existing = tags_by_display.get(name.casefold())
        if existing is None and len(tags_by_name.get(name.casefold(), [])) == 1:
            existing = tags_by_name[name.casefold()][0]
        if existing:
            if existing.id not in existing_tag_ids:
                existing_tag_ids.append(existing.id)
        elif name.casefold() not in tags_by_name:
            new_tag_names.append(name[:120])

    priorities = list(
        db.scalars(select(Task.priority).where(Task.user_id == user.id, Task.priority > 0))
    )
    ancestors = ancestor_ids(db, existing_tag_ids)
    existing_tag_ids = [tag_id for tag_id in existing_tag_ids if tag_id not in ancestors]
    valid_parent_ids = {item.id for item in tasks}
    parent_task_id = (
        generated.parent_task_id if generated.parent_task_id in valid_parent_ids else None
    )

    return TextToTaskDraft(
        title=generated.title.strip(),
        description=generated.description.strip() if generated.description else None,
        priority=personal_priority(generated.priority, priorities),
        due_date=generated.due_date,
        parent_task_id=parent_task_id,
        existing_tag_ids=existing_tag_ids,
        new_tag_names=new_tag_names,
        model=connection.model,
    )
