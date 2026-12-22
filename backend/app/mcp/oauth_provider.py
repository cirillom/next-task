from __future__ import annotations

import hmac
import html
import threading
import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urlparse

from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    AuthorizeError,
    OAuthAuthorizationServerProvider,
    RefreshToken,
    RegistrationError,
    TokenError,
    construct_redirect_uri,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from pydantic import AnyUrl
from sqlalchemy import select
from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse, Response

from app.auth.security import hash_token
from app.config import Settings
from app.database import SessionLocal
from app.mcp.oauth_store import OAuthStore
from app.models import PersonalAccessToken

CONSENT_PATH = "/oauth/consent"
_CSRF_COOKIE = "nt_oauth_csrf"
_SECURITY_HEADERS = {
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": (
        "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'"
    ),
    "Cache-Control": "no-store",
    "Pragma": "no-cache",
    "Referrer-Policy": "no-referrer",
}


@dataclass(frozen=True)
class ActivePAT:
    id: int
    user_id: int
    name: str
    permissions: tuple[str, ...]


class NextTaskAuthorizationCode(AuthorizationCode):
    pat_id: int


class NextTaskRefreshToken(RefreshToken):
    pat_id: int
    resource: str | None = None


class _SlidingWindowRateLimiter:
    def __init__(self, max_events: int, window_seconds: float) -> None:
        self.max_events = max_events
        self.window_seconds = window_seconds
        self._events: dict[str, list[float]] = defaultdict(list)
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            recent = [t for t in self._events[key] if t > cutoff]
            if len(recent) >= self.max_events:
                self._events[key] = recent
                return False
            recent.append(now)
            self._events[key] = recent
            return True


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _validate_redirect_uri(uri: str) -> bool:
    parsed = urlparse(uri)
    if parsed.scheme == "https" and parsed.netloc:
        return True
    return parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"}


def _client_ip(request: Request) -> str:
    xff = request.headers.get("x-forwarded-for", "")
    if xff:
        return xff.split(",", 1)[0].strip()
    return request.client.host if request.client else "unknown"


def _verify_pat_raw(raw_token: str) -> ActivePAT | None:
    if not raw_token.startswith("nt_pat_") or len(raw_token) != 50:
        return None
    now = datetime.now(UTC)
    with SessionLocal() as db:
        access = db.scalar(
            select(PersonalAccessToken).where(
                PersonalAccessToken.token_hash == hash_token(raw_token)
            )
        )
        if access is None or _as_utc(access.expires_at) <= now:
            return None
        return ActivePAT(
            id=access.id,
            user_id=access.user_id,
            name=access.name,
            permissions=tuple(access.permissions),
        )


def _get_active_pat_by_id(pat_id: int) -> ActivePAT | None:
    now = datetime.now(UTC)
    with SessionLocal() as db:
        access = db.get(PersonalAccessToken, pat_id)
        if access is None or _as_utc(access.expires_at) <= now:
            return None
        return ActivePAT(
            id=access.id,
            user_id=access.user_id,
            name=access.name,
            permissions=tuple(access.permissions),
        )


def _render_consent_html(
    *,
    txn_id: str,
    csrf_token: str,
    client_name: str,
    redirect_uri: str,
    scopes: list[str],
    error: str | None = None,
) -> str:
    esc_name = html.escape(client_name)
    esc_redirect = html.escape(redirect_uri)
    esc_scopes = html.escape(", ".join(scopes) if scopes else "tasks")
    esc_txn = html.escape(txn_id)
    esc_csrf = html.escape(csrf_token)
    error_block = f'<div class="error">{html.escape(error)}</div>' if error else ""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Authorize Next Task MCP Access</title>
  <style>
    body {{
      font-family: system-ui, -apple-system, sans-serif;
      background: #0f172a; color: #e2e8f0;
      display: flex; align-items: center; justify-content: center;
      min-height: 100vh; margin: 0; padding: 1rem;
    }}
    .card {{
      background: #1e293b; border: 1px solid #334155; border-radius: 12px;
      max-width: 460px; width: 100%; padding: 1.75rem;
      box-shadow: 0 10px 30px rgba(0,0,0,0.4);
    }}
    h1 {{ font-size: 1.25rem; margin: 0 0 0.5rem; color: #f8fafc; }}
    p {{ font-size: 0.9rem; color: #94a3b8; line-height: 1.45; }}
    .meta {{
      background: #0f172a; border: 1px solid #334155; border-radius: 8px;
      padding: 0.75rem 1rem; margin: 1rem 0; font-size: 0.85rem;
    }}
    .meta div {{ margin: 0.25rem 0; word-break: break-all; }}
    .meta strong {{ color: #cbd5e1; }}
    label {{ display: block; font-size: 0.85rem; margin-bottom: 0.35rem; color: #cbd5e1; }}
    input[type="password"] {{
      width: 100%; box-sizing: border-box; padding: 0.65rem 0.75rem;
      border-radius: 8px; border: 1px solid #475569;
      background: #0f172a; color: #f8fafc; font-size: 0.95rem;
    }}
    .error {{
      background: #450a0a; border: 1px solid #dc2626; color: #fecaca;
      border-radius: 8px; padding: 0.65rem 0.85rem; margin-bottom: 1rem; font-size: 0.85rem;
    }}
    .actions {{ display: flex; gap: 0.75rem; margin-top: 1.25rem; }}
    button {{
      flex: 1; padding: 0.65rem 1rem; border-radius: 8px; border: none;
      font-size: 0.95rem; font-weight: 600; cursor: pointer;
    }}
    .approve {{ background: #2563eb; color: #ffffff; }}
    .approve:hover {{ background: #1d4ed8; }}
    .deny {{ background: #334155; color: #e2e8f0; }}
    .deny:hover {{ background: #475569; }}
  </style>
</head>
<body>
  <div class="card">
    <h1>Authorize Next Task (MCP)</h1>
    <p>An AI client is requesting access to your Next Task account.
       Enter a Personal Access Token (created in Next Task Settings) to grant its exact
       scoped permissions.</p>
    <div class="meta">
      <div><strong>Client:</strong> {esc_name}</div>
      <div><strong>Redirect URI:</strong> {esc_redirect}</div>
      <div><strong>Scopes:</strong> {esc_scopes}</div>
    </div>
    {error_block}
    <form method="post" action="{CONSENT_PATH}">
      <input type="hidden" name="txn" value="{esc_txn}">
      <input type="hidden" name="csrf_token" value="{esc_csrf}">
      <label for="pat">Next Task Personal Access Token (<code>nt_pat_...</code>)</label>
      <input id="pat" name="pat" type="password" autocomplete="off"
             placeholder="nt_pat_..." autofocus>
      <div class="actions">
        <button type="submit" name="action" value="deny" class="deny">Deny</button>
        <button type="submit" name="action" value="approve" class="approve">Approve</button>
      </div>
    </form>
  </div>
</body>
</html>"""


class NextTaskOAuthProvider(
    OAuthAuthorizationServerProvider[NextTaskAuthorizationCode, NextTaskRefreshToken, AccessToken]
):
    """Self-contained OAuth 2.1 Authorization Server backed by Next Task PATs + OAuthStore."""

    def __init__(self, *, settings: Settings, oauth_store: OAuthStore) -> None:
        self.settings = settings
        self.oauth_store = oauth_store
        self._consent_limiter = _SlidingWindowRateLimiter(max_events=5, window_seconds=60.0)
        self._register_limiter = _SlidingWindowRateLimiter(max_events=20, window_seconds=300.0)

    def _pat_to_access_token(
        self,
        *,
        raw_token: str,
        client_id: str,
        scopes: list[str],
        expires_at: int | None,
        resource: str | None,
        pat: ActivePAT,
        auth_type: str,
    ) -> AccessToken:
        return AccessToken(
            token=raw_token,
            client_id=client_id,
            scopes=scopes,
            expires_at=expires_at,
            resource=resource or self.settings.mcp_resource_url,
            subject=str(pat.user_id),
            claims={
                "auth_type": auth_type,
                "user_id": pat.user_id,
                "pat_id": pat.id,
                "pat_name": pat.name,
                "permissions": list(pat.permissions),
            },
        )

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        return self.oauth_store.get_client(client_id)

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        if not self._register_limiter.allow("global_dcr"):
            raise RegistrationError(
                error="invalid_client_metadata",
                error_description="Too many client registration requests; try again later.",
            )
        if not client_info.redirect_uris:
            raise RegistrationError(
                error="invalid_redirect_uri",
                error_description="At least one redirect_uri is required.",
            )
        for uri in client_info.redirect_uris:
            if not _validate_redirect_uri(str(uri)):
                raise RegistrationError(
                    error="invalid_redirect_uri",
                    error_description=(
                        f"Redirect URI '{uri}' must use https:// or http://localhost."
                    ),
                )
        self.oauth_store.save_client(client_info)

    async def authorize(
        self, client: OAuthClientInformationFull, params: AuthorizationParams
    ) -> str:
        if client.client_id is None:
            raise AuthorizeError(error="invalid_request", error_description="Missing client_id")
        if not _validate_redirect_uri(str(params.redirect_uri)):
            raise AuthorizeError(
                error="invalid_request", error_description="Invalid redirect_uri scheme."
            )
        pending = self.oauth_store.create_pending_auth(
            client_id=client.client_id,
            redirect_uri=str(params.redirect_uri),
            redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly,
            code_challenge=params.code_challenge,
            state=params.state,
            scopes=list(params.scopes or []),
            resource=params.resource,
        )
        return f"{self.settings.resolved_mcp_public_url}{CONSENT_PATH}?txn={pending.txn_id}"

    async def load_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: str
    ) -> NextTaskAuthorizationCode | None:
        if client.client_id is None:
            return None
        rec = self.oauth_store.get_auth_code(client.client_id, authorization_code)
        if rec is None:
            return None
        return NextTaskAuthorizationCode(
            code=authorization_code,
            scopes=rec.scopes,
            expires_at=rec.expires_at,
            client_id=rec.client_id,
            code_challenge=rec.code_challenge,
            redirect_uri=AnyUrl(rec.redirect_uri),
            redirect_uri_provided_explicitly=rec.redirect_uri_provided_explicitly,
            resource=rec.resource,
            subject=f"pat:{rec.pat_id}",
            pat_id=rec.pat_id,
        )

    async def exchange_authorization_code(
        self,
        client: OAuthClientInformationFull,
        authorization_code: NextTaskAuthorizationCode,
    ) -> OAuthToken:
        if client.client_id is None:
            raise TokenError(error="invalid_client", error_description="Missing client_id")
        if not self.oauth_store.consume_auth_code(authorization_code.code):
            raise TokenError(
                error="invalid_grant",
                error_description="Authorization code was already used or expired.",
            )
        pat = _get_active_pat_by_id(authorization_code.pat_id)
        if pat is None:
            raise TokenError(
                error="invalid_grant",
                error_description="Backing Personal Access Token was revoked or expired.",
            )
        resource = authorization_code.resource or self.settings.mcp_resource_url
        access_token, _ = self.oauth_store.create_access_token(
            client_id=client.client_id,
            pat_id=pat.id,
            scopes=authorization_code.scopes,
            resource=resource,
            ttl_seconds=self.settings.oauth_access_token_ttl_seconds,
        )
        refresh_token, _ = self.oauth_store.create_refresh_token(
            client_id=client.client_id,
            pat_id=pat.id,
            scopes=authorization_code.scopes,
            resource=resource,
            ttl_seconds=self.settings.oauth_refresh_token_ttl_seconds,
        )
        return OAuthToken(
            access_token=access_token,
            token_type="Bearer",
            expires_in=self.settings.oauth_access_token_ttl_seconds,
            scope=" ".join(authorization_code.scopes) if authorization_code.scopes else None,
            refresh_token=refresh_token,
        )

    async def load_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: str
    ) -> NextTaskRefreshToken | None:
        if client.client_id is None:
            return None
        rec = self.oauth_store.get_refresh_token(client.client_id, refresh_token)
        if rec is None:
            return None
        return NextTaskRefreshToken(
            token=refresh_token,
            client_id=rec.client_id,
            scopes=rec.scopes,
            expires_at=rec.expires_at,
            subject=f"pat:{rec.pat_id}",
            pat_id=rec.pat_id,
            resource=rec.resource,
        )

    async def exchange_refresh_token(
        self,
        client: OAuthClientInformationFull,
        refresh_token: NextTaskRefreshToken,
        scopes: list[str],
    ) -> OAuthToken:
        if client.client_id is None:
            raise TokenError(error="invalid_client", error_description="Missing client_id")
        self.oauth_store.revoke_refresh_token(refresh_token.token)
        pat = _get_active_pat_by_id(refresh_token.pat_id)
        if pat is None:
            raise TokenError(
                error="invalid_grant",
                error_description="Backing Personal Access Token was revoked or expired.",
            )
        final_scopes = scopes if scopes else refresh_token.scopes
        resource = refresh_token.resource or self.settings.mcp_resource_url
        new_access, _ = self.oauth_store.create_access_token(
            client_id=client.client_id,
            pat_id=pat.id,
            scopes=final_scopes,
            resource=resource,
            ttl_seconds=self.settings.oauth_access_token_ttl_seconds,
        )
        new_refresh, _ = self.oauth_store.create_refresh_token(
            client_id=client.client_id,
            pat_id=pat.id,
            scopes=final_scopes,
            resource=resource,
            ttl_seconds=self.settings.oauth_refresh_token_ttl_seconds,
        )
        return OAuthToken(
            access_token=new_access,
            token_type="Bearer",
            expires_in=self.settings.oauth_access_token_ttl_seconds,
            scope=" ".join(final_scopes) if final_scopes else None,
            refresh_token=new_refresh,
        )

    async def load_access_token(self, token: str) -> AccessToken | None:
        if not token:
            return None
        if token.startswith("nt_at_"):
            rec = self.oauth_store.get_access_token(token)
            if rec is None:
                return None
            pat = _get_active_pat_by_id(rec.pat_id)
            if pat is None:
                return None
            return self._pat_to_access_token(
                raw_token=token,
                client_id=rec.client_id,
                scopes=rec.scopes,
                expires_at=rec.expires_at,
                resource=rec.resource,
                pat=pat,
                auth_type="oauth",
            )
        if self.settings.mcp_allow_static_pat and token.startswith("nt_pat_"):
            pat = _verify_pat_raw(token)
            if pat is None:
                return None
            return self._pat_to_access_token(
                raw_token=token,
                client_id=f"pat:{pat.id}",
                scopes=["tasks"],
                expires_at=None,
                resource=self.settings.mcp_resource_url,
                pat=pat,
                auth_type="pat",
            )
        return None

    async def revoke_token(self, token: AccessToken | NextTaskRefreshToken) -> None:
        if isinstance(token, NextTaskRefreshToken):
            self.oauth_store.revoke_refresh_token(token.token)
        else:
            self.oauth_store.revoke_access_token(token.token)

    async def handle_consent_get(self, request: Request) -> Response:
        txn_id = request.query_params.get("txn", "").strip()
        pending = self.oauth_store.get_pending_auth(txn_id) if txn_id else None
        if pending is None:
            return HTMLResponse(
                "<h1>Authorization request expired or invalid.</h1>",
                status_code=400,
                headers=_SECURITY_HEADERS,
            )
        client = self.oauth_store.get_client(pending.client_id)
        client_name = client.client_name if client and client.client_name else pending.client_id
        body = _render_consent_html(
            txn_id=pending.txn_id,
            csrf_token=pending.csrf_token,
            client_name=client_name,
            redirect_uri=pending.redirect_uri,
            scopes=pending.scopes,
        )
        resp = HTMLResponse(body, status_code=200, headers=_SECURITY_HEADERS)
        resp.set_cookie(
            key=_CSRF_COOKIE,
            value=pending.csrf_token,
            max_age=600,
            httponly=True,
            secure=self.settings.resolved_mcp_public_url.startswith("https://"),
            samesite="lax",
            path=CONSENT_PATH,
        )
        return resp

    async def handle_consent_post(self, request: Request) -> Response:
        form = await request.form()
        txn_id = str(form.get("txn", "")).strip()
        csrf_form = str(form.get("csrf_token", "")).strip()
        action = str(form.get("action", "")).strip().lower()
        raw_pat = str(form.get("pat", "")).strip()
        csrf_cookie = request.cookies.get(_CSRF_COOKIE, "")

        pending = self.oauth_store.get_pending_auth(txn_id) if txn_id else None
        if pending is None:
            return HTMLResponse(
                "<h1>Authorization request expired or invalid.</h1>",
                status_code=400,
                headers=_SECURITY_HEADERS,
            )

        if (
            not csrf_form
            or not csrf_cookie
            or not hmac.compare_digest(csrf_form, pending.csrf_token)
            or not hmac.compare_digest(csrf_cookie, pending.csrf_token)
        ):
            return HTMLResponse(
                "<h1>Invalid CSRF token. Please restart the login flow.</h1>",
                status_code=403,
                headers=_SECURITY_HEADERS,
            )

        if action != "approve":
            self.oauth_store.delete_pending_auth(pending.txn_id)
            redirect = construct_redirect_uri(
                pending.redirect_uri,
                error="access_denied",
                error_description="User denied authorization",
                state=pending.state,
            )
            return RedirectResponse(url=redirect, status_code=302, headers=_SECURITY_HEADERS)

        client = self.oauth_store.get_client(pending.client_id)
        client_name = client.client_name if client and client.client_name else pending.client_id

        ip = _client_ip(request)
        if not self._consent_limiter.allow(ip):
            body = _render_consent_html(
                txn_id=pending.txn_id,
                csrf_token=pending.csrf_token,
                client_name=client_name,
                redirect_uri=pending.redirect_uri,
                scopes=pending.scopes,
                error="Too many attempts. Please wait a minute and try again.",
            )
            return HTMLResponse(body, status_code=429, headers=_SECURITY_HEADERS)

        pat = _verify_pat_raw(raw_pat)
        if pat is None:
            body = _render_consent_html(
                txn_id=pending.txn_id,
                csrf_token=pending.csrf_token,
                client_name=client_name,
                redirect_uri=pending.redirect_uri,
                scopes=pending.scopes,
                error="Invalid, expired, or revoked Next Task Personal Access Token.",
            )
            return HTMLResponse(body, status_code=401, headers=_SECURITY_HEADERS)

        self.oauth_store.delete_pending_auth(pending.txn_id)
        raw_code, _ = self.oauth_store.create_auth_code(
            client_id=pending.client_id,
            pat_id=pat.id,
            scopes=pending.scopes,
            code_challenge=pending.code_challenge,
            redirect_uri=pending.redirect_uri,
            redirect_uri_provided_explicitly=pending.redirect_uri_provided_explicitly,
            resource=pending.resource,
        )
        redirect = construct_redirect_uri(
            pending.redirect_uri,
            code=raw_code,
            state=pending.state,
        )
        resp = RedirectResponse(url=redirect, status_code=302, headers=_SECURITY_HEADERS)
        resp.delete_cookie(_CSRF_COOKIE, path=CONSENT_PATH)
        return resp
