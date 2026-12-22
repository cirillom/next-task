from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path

from mcp.shared.auth import OAuthClientInformationFull


def hash_secret(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class PendingAuthRecord:
    txn_id: str
    csrf_token: str
    client_id: str
    redirect_uri: str
    redirect_uri_provided_explicitly: bool
    code_challenge: str
    state: str | None
    scopes: list[str]
    resource: str | None
    expires_at: float


@dataclass(frozen=True)
class AuthCodeRecord:
    code_hash: str
    client_id: str
    pat_id: int
    scopes: list[str]
    code_challenge: str
    redirect_uri: str
    redirect_uri_provided_explicitly: bool
    resource: str | None
    expires_at: float


@dataclass(frozen=True)
class TokenRecord:
    token_hash: str
    client_id: str
    pat_id: int
    scopes: list[str]
    resource: str | None
    expires_at: int | None


class OAuthStore:
    """SQLite persistence for OAuth 2.1 clients, consent transactions, PKCE codes, and tokens."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self._ensure_schema()

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _ensure_schema(self) -> None:
        conn = self._connect()
        try:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS oauth_clients (
                    client_id TEXT PRIMARY KEY,
                    client_json TEXT NOT NULL,
                    created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS oauth_pending_auth (
                    txn_id TEXT PRIMARY KEY,
                    csrf_token TEXT NOT NULL,
                    client_id TEXT NOT NULL,
                    redirect_uri TEXT NOT NULL,
                    redirect_uri_explicit INTEGER NOT NULL,
                    code_challenge TEXT NOT NULL,
                    state TEXT,
                    scopes_json TEXT NOT NULL,
                    resource TEXT,
                    expires_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS oauth_auth_codes (
                    code_hash TEXT PRIMARY KEY,
                    client_id TEXT NOT NULL,
                    pat_id INTEGER NOT NULL,
                    scopes_json TEXT NOT NULL,
                    code_challenge TEXT NOT NULL,
                    redirect_uri TEXT NOT NULL,
                    redirect_uri_explicit INTEGER NOT NULL,
                    resource TEXT,
                    expires_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS oauth_access_tokens (
                    token_hash TEXT PRIMARY KEY,
                    client_id TEXT NOT NULL,
                    pat_id INTEGER NOT NULL,
                    scopes_json TEXT NOT NULL,
                    resource TEXT,
                    expires_at INTEGER NOT NULL,
                    revoked_at REAL
                );
                CREATE TABLE IF NOT EXISTS oauth_refresh_tokens (
                    token_hash TEXT PRIMARY KEY,
                    client_id TEXT NOT NULL,
                    pat_id INTEGER NOT NULL,
                    scopes_json TEXT NOT NULL,
                    resource TEXT,
                    expires_at INTEGER NOT NULL,
                    revoked_at REAL
                );
                """
            )
            conn.commit()
        finally:
            conn.close()

    def _prune_expired(self, conn: sqlite3.Connection, now: float) -> None:
        conn.execute("DELETE FROM oauth_pending_auth WHERE expires_at <= ?", (now,))
        conn.execute("DELETE FROM oauth_auth_codes WHERE expires_at <= ?", (now,))
        conn.execute(
            "DELETE FROM oauth_access_tokens WHERE expires_at <= ? OR revoked_at IS NOT NULL",
            (int(now),),
        )
        conn.execute(
            "DELETE FROM oauth_refresh_tokens WHERE expires_at <= ? OR revoked_at IS NOT NULL",
            (int(now),),
        )

    def save_client(self, client: OAuthClientInformationFull) -> None:
        assert client.client_id is not None
        now = time.time()
        conn = self._connect()
        try:
            conn.execute(
                """
                INSERT OR REPLACE INTO oauth_clients (client_id, client_json, created_at)
                VALUES (?, ?, ?)
                """,
                (client.client_id, client.model_dump_json(), now),
            )
            conn.commit()
        finally:
            conn.close()

    def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT client_json FROM oauth_clients WHERE client_id = ?",
                (client_id,),
            ).fetchone()
            if row is None:
                return None
            return OAuthClientInformationFull.model_validate_json(str(row["client_json"]))
        finally:
            conn.close()

    def create_pending_auth(
        self,
        *,
        client_id: str,
        redirect_uri: str,
        redirect_uri_provided_explicitly: bool,
        code_challenge: str,
        state: str | None,
        scopes: list[str],
        resource: str | None,
        ttl_seconds: int = 600,
    ) -> PendingAuthRecord:
        now = time.time()
        txn_id = secrets.token_urlsafe(32)
        csrf_token = secrets.token_urlsafe(32)
        expires_at = now + ttl_seconds
        conn = self._connect()
        try:
            self._prune_expired(conn, now)
            conn.execute(
                """
                INSERT INTO oauth_pending_auth (
                    txn_id, csrf_token, client_id, redirect_uri, redirect_uri_explicit,
                    code_challenge, state, scopes_json, resource, expires_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    txn_id,
                    csrf_token,
                    client_id,
                    redirect_uri,
                    int(redirect_uri_provided_explicitly),
                    code_challenge,
                    state,
                    json.dumps(scopes),
                    resource,
                    expires_at,
                ),
            )
            conn.commit()
        finally:
            conn.close()
        return PendingAuthRecord(
            txn_id=txn_id,
            csrf_token=csrf_token,
            client_id=client_id,
            redirect_uri=redirect_uri,
            redirect_uri_provided_explicitly=redirect_uri_provided_explicitly,
            code_challenge=code_challenge,
            state=state,
            scopes=scopes,
            resource=resource,
            expires_at=expires_at,
        )

    def get_pending_auth(self, txn_id: str) -> PendingAuthRecord | None:
        now = time.time()
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM oauth_pending_auth WHERE txn_id = ? AND expires_at > ?",
                (txn_id, now),
            ).fetchone()
            if row is None:
                return None
            return PendingAuthRecord(
                txn_id=str(row["txn_id"]),
                csrf_token=str(row["csrf_token"]),
                client_id=str(row["client_id"]),
                redirect_uri=str(row["redirect_uri"]),
                redirect_uri_provided_explicitly=bool(row["redirect_uri_explicit"]),
                code_challenge=str(row["code_challenge"]),
                state=str(row["state"]) if row["state"] is not None else None,
                scopes=list(json.loads(str(row["scopes_json"]))),
                resource=str(row["resource"]) if row["resource"] is not None else None,
                expires_at=float(row["expires_at"]),
            )
        finally:
            conn.close()

    def delete_pending_auth(self, txn_id: str) -> None:
        conn = self._connect()
        try:
            conn.execute("DELETE FROM oauth_pending_auth WHERE txn_id = ?", (txn_id,))
            conn.commit()
        finally:
            conn.close()

    def create_auth_code(
        self,
        *,
        client_id: str,
        pat_id: int,
        scopes: list[str],
        code_challenge: str,
        redirect_uri: str,
        redirect_uri_provided_explicitly: bool,
        resource: str | None,
        ttl_seconds: int = 300,
    ) -> tuple[str, float]:
        now = time.time()
        raw_code = f"nt_code_{secrets.token_urlsafe(32)}"
        expires_at = now + ttl_seconds
        conn = self._connect()
        try:
            self._prune_expired(conn, now)
            conn.execute(
                """
                INSERT INTO oauth_auth_codes (
                    code_hash, client_id, pat_id, scopes_json, code_challenge,
                    redirect_uri, redirect_uri_explicit, resource, expires_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    hash_secret(raw_code),
                    client_id,
                    pat_id,
                    json.dumps(scopes),
                    code_challenge,
                    redirect_uri,
                    int(redirect_uri_provided_explicitly),
                    resource,
                    expires_at,
                ),
            )
            conn.commit()
        finally:
            conn.close()
        return raw_code, expires_at

    def get_auth_code(self, client_id: str, raw_code: str) -> AuthCodeRecord | None:
        now = time.time()
        conn = self._connect()
        try:
            row = conn.execute(
                """
                SELECT * FROM oauth_auth_codes
                WHERE code_hash = ? AND client_id = ? AND expires_at > ?
                """,
                (hash_secret(raw_code), client_id, now),
            ).fetchone()
            if row is None:
                return None
            return AuthCodeRecord(
                code_hash=str(row["code_hash"]),
                client_id=str(row["client_id"]),
                pat_id=int(row["pat_id"]),
                scopes=list(json.loads(str(row["scopes_json"]))),
                code_challenge=str(row["code_challenge"]),
                redirect_uri=str(row["redirect_uri"]),
                redirect_uri_provided_explicitly=bool(row["redirect_uri_explicit"]),
                resource=str(row["resource"]) if row["resource"] is not None else None,
                expires_at=float(row["expires_at"]),
            )
        finally:
            conn.close()

    def consume_auth_code(self, raw_code: str) -> bool:
        conn = self._connect()
        try:
            cursor = conn.execute(
                "DELETE FROM oauth_auth_codes WHERE code_hash = ?",
                (hash_secret(raw_code),),
            )
            conn.commit()
            return cursor.rowcount > 0
        finally:
            conn.close()

    def create_access_token(
        self,
        *,
        client_id: str,
        pat_id: int,
        scopes: list[str],
        resource: str | None,
        ttl_seconds: int,
    ) -> tuple[str, int]:
        now = time.time()
        raw_token = f"nt_at_{secrets.token_urlsafe(32)}"
        expires_at = int(now) + ttl_seconds
        conn = self._connect()
        try:
            self._prune_expired(conn, now)
            conn.execute(
                """
                INSERT INTO oauth_access_tokens (
                    token_hash, client_id, pat_id, scopes_json, resource, expires_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    hash_secret(raw_token),
                    client_id,
                    pat_id,
                    json.dumps(scopes),
                    resource,
                    expires_at,
                ),
            )
            conn.commit()
        finally:
            conn.close()
        return raw_token, expires_at

    def get_access_token(self, raw_token: str) -> TokenRecord | None:
        now = int(time.time())
        conn = self._connect()
        try:
            row = conn.execute(
                """
                SELECT * FROM oauth_access_tokens
                WHERE token_hash = ? AND revoked_at IS NULL AND expires_at > ?
                """,
                (hash_secret(raw_token), now),
            ).fetchone()
            if row is None:
                return None
            return TokenRecord(
                token_hash=str(row["token_hash"]),
                client_id=str(row["client_id"]),
                pat_id=int(row["pat_id"]),
                scopes=list(json.loads(str(row["scopes_json"]))),
                resource=str(row["resource"]) if row["resource"] is not None else None,
                expires_at=int(row["expires_at"]),
            )
        finally:
            conn.close()

    def revoke_access_token(self, raw_token: str) -> None:
        conn = self._connect()
        try:
            conn.execute(
                "UPDATE oauth_access_tokens SET revoked_at = ? WHERE token_hash = ?",
                (time.time(), hash_secret(raw_token)),
            )
            conn.commit()
        finally:
            conn.close()

    def create_refresh_token(
        self,
        *,
        client_id: str,
        pat_id: int,
        scopes: list[str],
        resource: str | None,
        ttl_seconds: int,
    ) -> tuple[str, int]:
        now = time.time()
        raw_token = f"nt_rt_{secrets.token_urlsafe(32)}"
        expires_at = int(now) + ttl_seconds
        conn = self._connect()
        try:
            self._prune_expired(conn, now)
            conn.execute(
                """
                INSERT INTO oauth_refresh_tokens (
                    token_hash, client_id, pat_id, scopes_json, resource, expires_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    hash_secret(raw_token),
                    client_id,
                    pat_id,
                    json.dumps(scopes),
                    resource,
                    expires_at,
                ),
            )
            conn.commit()
        finally:
            conn.close()
        return raw_token, expires_at

    def get_refresh_token(self, client_id: str, raw_token: str) -> TokenRecord | None:
        now = int(time.time())
        conn = self._connect()
        try:
            row = conn.execute(
                """
                SELECT * FROM oauth_refresh_tokens
                WHERE token_hash = ? AND client_id = ? AND revoked_at IS NULL AND expires_at > ?
                """,
                (hash_secret(raw_token), client_id, now),
            ).fetchone()
            if row is None:
                return None
            return TokenRecord(
                token_hash=str(row["token_hash"]),
                client_id=str(row["client_id"]),
                pat_id=int(row["pat_id"]),
                scopes=list(json.loads(str(row["scopes_json"]))),
                resource=str(row["resource"]) if row["resource"] is not None else None,
                expires_at=int(row["expires_at"]),
            )
        finally:
            conn.close()

    def revoke_refresh_token(self, raw_token: str) -> None:
        conn = self._connect()
        try:
            conn.execute(
                "UPDATE oauth_refresh_tokens SET revoked_at = ? WHERE token_hash = ?",
                (time.time(), hash_secret(raw_token)),
            )
            conn.commit()
        finally:
            conn.close()
