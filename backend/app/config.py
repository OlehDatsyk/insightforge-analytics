"""Settings, read once from environment variables (and an optional .env file)."""

import secrets
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    app_env: Literal["development", "production", "test"] = "development"
    app_url: str = ""
    render_external_url: str = ""
    port: int = 8000

    database_url: str = ""
    database_pool_size: int = Field(5, ge=1, le=50)
    data_dir: Path = ROOT / "data"
    storage_backend: Literal["local", "database"] = "local"
    encryption_key: str = ""

    allow_registration: bool = True
    demo_mode: bool = False
    session_days: int = Field(14, ge=1, le=90)
    client_ip_header: str = ""
    rate_limits_enabled: bool = True

    max_upload_mb: int = Field(25, ge=1, le=500)
    max_rows: int = Field(500_000, ge=100, le=5_000_000)
    max_columns: int = Field(200, ge=2, le=1000)
    max_workspace_mb: int = Field(500, ge=10)
    max_datasets: int = Field(100, ge=1)

    worker_mode: Literal["embedded", "external"] = "embedded"
    job_timeout_seconds: int = Field(300, ge=10)
    job_memory_mb: int = Field(1500, ge=200)
    analysis_concurrency: int = Field(4, ge=1, le=32)

    ai_timeout_seconds: int = Field(60, ge=5, le=300)

    @model_validator(mode="after")
    def finish(self) -> "Settings":
        self.data_dir = self.data_dir.resolve()
        if not self.app_url:
            self.app_url = self.render_external_url or f"http://localhost:{self.port}"
        self.app_url = self.app_url.rstrip("/")
        if not self.database_url:
            if self.production:
                raise ValueError("DATABASE_URL is required in production")
            self.database_url = f"sqlite:///{(self.data_dir / 'insightforge.db').as_posix()}"
        # Hosting providers hand out postgres:// URLs; SQLAlchemy needs the driver name.
        for prefix in ("postgres://", "postgresql://"):
            if self.database_url.startswith(prefix):
                self.database_url = "postgresql+psycopg://" + self.database_url[len(prefix) :]
        if not self.encryption_key:
            if self.production:
                raise ValueError("ENCRYPTION_KEY is required in production")
            self.encryption_key = self._local_key()
        if self.production and len(self.encryption_key) < 32:
            raise ValueError("ENCRYPTION_KEY must have at least 32 characters")
        return self

    def _local_key(self) -> str:
        """Development only: keep one generated key next to the local database."""
        path = self.data_dir / "encryption.key"
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(secrets.token_urlsafe(48), encoding="ascii")
        return path.read_text(encoding="ascii").strip()

    @property
    def production(self) -> bool:
        return self.app_env == "production"

    @property
    def secure_cookies(self) -> bool:
        return self.app_url.startswith("https://")

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    return Settings()
