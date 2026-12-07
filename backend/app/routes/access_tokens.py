import secrets
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.security import get_session_user, hash_token
from app.database import get_db
from app.i18n import localized
from app.models import PersonalAccessToken, User
from app.routes.auth import require_current_password
from app.schemas import (
    PersonalAccessTokenCreate,
    PersonalAccessTokenCreated,
    PersonalAccessTokenRead,
)

router = APIRouter(prefix="/api/access-tokens", tags=["personal access tokens"])


@router.get("", response_model=list[PersonalAccessTokenRead])
def list_tokens(
    db: Session = Depends(get_db), user: User = Depends(get_session_user)
) -> list[PersonalAccessToken]:
    return list(
        db.scalars(
            select(PersonalAccessToken)
            .where(PersonalAccessToken.user_id == user.id)
            .order_by(PersonalAccessToken.id.desc())
        ).all()
    )


@router.post("", response_model=PersonalAccessTokenCreated, status_code=201)
def create_token(
    payload: PersonalAccessTokenCreate,
    response: Response,
    db: Session = Depends(get_db),
    user: User = Depends(get_session_user),
) -> PersonalAccessTokenCreated:
    now = datetime.now(UTC)
    require_current_password(
        db,
        user,
        payload.current_password,
        f"access-token:{user.id}",
        now,
        localized("api.couldNotCreateAccessToken"),
    )
    token = "nt_pat_" + secrets.token_urlsafe(32)
    access = PersonalAccessToken(
        user_id=user.id,
        name=payload.name,
        token_hash=hash_token(token),
        permissions=payload.permissions,
        expires_at=now + timedelta(days=90),
    )
    db.add(access)
    db.commit()
    response.headers["Cache-Control"] = "no-store"
    return PersonalAccessTokenCreated(
        **PersonalAccessTokenRead.model_validate(access).model_dump(), token=token
    )


@router.delete("/{token_id}", status_code=204)
def revoke_token(
    token_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_session_user),
) -> None:
    access = db.scalar(
        select(PersonalAccessToken).where(
            PersonalAccessToken.id == token_id, PersonalAccessToken.user_id == user.id
        )
    )
    if access is None:
        raise HTTPException(status_code=404, detail=localized("api.notFound"))
    db.delete(access)
    db.commit()
