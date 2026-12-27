from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="NEXT_TASK_", env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./data/next-task.sqlite3"
    frontend_dir: Path = Path("frontend/dist")
    session_cookie_name: str = "next_task_session"
    session_ttl_days: int = 30
    cookie_secure: bool = False
    credential_secret: SecretStr = SecretStr("")
    gemini_model: str = "gemini-3.1-flash-lite"
    ollama_servers: str = ""
    public_app_url: str = ""
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_security: Literal["starttls", "ssl"] = "starttls"
    smtp_username: str = ""
    smtp_password: SecretStr = SecretStr("")
    smtp_from_email: str = ""
    vapid_private_key: SecretStr = SecretStr("")
    vapid_subject: str = ""
    notifier_interval_seconds: int = 60

    mcp_enabled: bool = True
    mcp_public_url: str = ""
    mcp_read_only: bool = False
    mcp_allow_static_pat: bool = True
    mcp_oauth_db_path: Path | None = None
    oauth_access_token_ttl_seconds: int = 3600
    oauth_refresh_token_ttl_seconds: int = 2592000

    @property
    def ollama_server_list(self) -> list[str]:
        return [url.strip().rstrip("/") for url in self.ollama_servers.split(",") if url.strip()]

    @property
    def resolved_mcp_public_url(self) -> str:
        raw = (self.mcp_public_url or self.public_app_url or "http://localhost:8000").strip()
        return raw.rstrip("/")

    @property
    def mcp_resource_url(self) -> str:
        return f"{self.resolved_mcp_public_url}/mcp"

    @property
    def resolved_mcp_oauth_db_path(self) -> Path:
        if self.mcp_oauth_db_path is not None:
            return self.mcp_oauth_db_path
        if self.database_url.startswith("sqlite:///"):
            raw = self.database_url.removeprefix("sqlite:///")
            if raw and raw != ":memory:":
                return Path(raw).parent / "mcp-oauth.sqlite3"
        return Path("./data/mcp-oauth.sqlite3")


@lru_cache
def get_settings() -> Settings:
    return Settings()
