import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.auth.permissions import Permission
from app.auth.rate_limit import account_key, clear_attempts, password_change_key
from app.config import get_settings
from app.database import get_db
from app.i18n import localized
from app.models import (
    EmailVerification,
    PasswordReset,
    PersonalAccessToken,
    PushSubscription,
    User,
    UserSession,
)

password_hasher = PasswordHasher()
bearer_scheme = HTTPBearer(auto_error=False, scheme_name="PersonalAccessToken")


def normalize_email(email: str) -> str:
    return email.strip().lower()


def hash_password(password: str) -> str:
    return password_hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return password_hasher.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def replace_password(
    db: Session, user: User, password: str, keep_session: str | None = None
) -> None:
    """Change only the password and invalidate old sessions and recovery links; caller commits."""
    user.password_hash = hash_password(password)
    sessions = delete(UserSession).where(UserSession.user_id == user.id)
    if keep_session is not None:
        sessions = sessions.where(UserSession.token_hash != keep_session)
    db.execute(sessions)
    db.execute(delete(PersonalAccessToken).where(PersonalAccessToken.user_id == user.id))
    db.execute(delete(PasswordReset).where(PasswordReset.user_id == user.id))
    db.execute(delete(EmailVerification).where(EmailVerification.user_id == user.id))
    if keep_session is None:
        db.execute(delete(PushSubscription).where(PushSubscription.user_id == user.id))
    clear_attempts(db, account_key(user.id))
    clear_attempts(db, password_change_key(user.id))


def create_session(db: Session, user: User) -> tuple[str, datetime]:
    expires_at = datetime.now(UTC) + timedelta(days=get_settings().session_ttl_days)
    token = secrets.token_urlsafe(32)
    db.execute(delete(UserSession).where(UserSession.expires_at < datetime.now(UTC)))
    db.add(UserSession(token_hash=hash_token(token), user_id=user.id, expires_at=expires_at))
    db.commit()
    return token, expires_at


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def current_session(request: Request, db: Session) -> UserSession | None:
    token = request.cookies.get(get_settings().session_cookie_name)
    if not token:
        return None
    session = db.scalar(select(UserSession).where(UserSession.token_hash == hash_token(token)))
    if session is None:
        return None
    if _as_utc(session.expires_at) <= datetime.now(UTC):
        db.delete(session)
        db.commit()
        return None
    return session


def get_session_user(request: Request, db: Session = Depends(get_db)) -> User:
    if "authorization" in request.headers:
        raise HTTPException(status_code=403, detail=localized("api.browserSessionRequired"))
    session = current_session(request, db)
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail=localized("api.notAuthenticated")
        )
    return session.user


def require_permissions(*permissions: Permission):
    def authorized_user(
        request: Request,
        db: Session = Depends(get_db),
        bearer: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    ) -> User:
        if "authorization" not in request.headers:
            return get_session_user(request, db)
        token = bearer.credentials if bearer else ""
        access = None
        if token.startswith("nt_pat_") and len(token) == 50:
            access = db.scalar(
                select(PersonalAccessToken).where(
                    PersonalAccessToken.token_hash == hash_token(token)
                )
            )
        if access is None or _as_utc(access.expires_at) <= datetime.now(UTC):
            raise HTTPException(
                status_code=401, detail=localized("api.notAuthenticated"),
                headers={"WWW-Authenticate": "Bearer"},
            )
        if not set(permissions).issubset(access.permissions):
            raise HTTPException(
                status_code=403,
                detail=localized("api.tokenPermissionRequired", permissions=", ".join(permissions)),
            )
        return access.user

    return authorized_user
