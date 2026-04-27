"""Application settings loaded from environment variables.

Pydantic validates every variable at startup so the app fails fast when
something is missing or malformed, rather than surfacing obscure errors
at request time.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ── Application ────────────────────────────────────────────────
    environment: Literal["development", "test", "staging", "production"] = "development"
    app_name: str = "Clinical Docs"
    api_v1_prefix: str = "/api/v1"
    host: str = "0.0.0.0"
    port: int = 8000
    log_level: str = "INFO"

    # ── Database ───────────────────────────────────────────────────
    database_url: str = Field(
        default="postgresql+asyncpg://postgres:postgres@localhost:5432/clinical_docs"
    )
    database_url_sync: str = Field(
        default="postgresql+psycopg2://postgres:postgres@localhost:5432/clinical_docs"
    )
    db_echo: bool = False
    db_pool_size: int = 10
    db_max_overflow: int = 20

    # ── JWT ────────────────────────────────────────────────────────
    jwt_secret: SecretStr
    jwt_algorithm: str = "HS256"
    jwt_expires_minutes: int = 60

    # ── OTP ────────────────────────────────────────────────────────
    otp_length: int = Field(default=8, ge=6, le=32)
    otp_expires_minutes: int = Field(default=15, ge=1)
    max_login_attempts: int = Field(default=5, ge=1)
    login_lockout_minutes: int = Field(default=15, ge=1)

    # ── Mail ───────────────────────────────────────────────────────
    mail_host: str = "localhost"
    mail_port: int = 1025
    mail_use_tls: bool = False
    mail_username: str = ""
    mail_password: SecretStr = SecretStr("")
    mail_from_name: str = "Clinical Docs"
    mail_from_address: str = "no-reply@clinicaldocs.local"

    # ── Storage ────────────────────────────────────────────────────
    storage_driver: Literal["local", "s3"] = "local"
    storage_local_path: str = "./storage/documents"
    signed_url_expires_minutes: int = Field(default=5, ge=1)

    aws_region: str = ""
    aws_access_key_id: str = ""
    aws_secret_access_key: SecretStr = SecretStr("")
    aws_s3_bucket: str = ""

    # ── Throttling ─────────────────────────────────────────────────
    rate_limit_default: str = "60/minute"
    rate_limit_auth_request: str = "5/minute"
    rate_limit_auth_login: str = "10/minute"

    # ── CORS ───────────────────────────────────────────────────────
    cors_origins: str = "http://localhost:5173"

    # ── Validators ────────────────────────────────────────────────
    @field_validator("jwt_secret")
    @classmethod
    def _validate_jwt_secret(cls, v: SecretStr) -> SecretStr:
        if len(v.get_secret_value()) < 32:
            msg = "JWT_SECRET must be at least 32 characters long."
            raise ValueError(msg)
        return v

    # ── Convenience ───────────────────────────────────────────────
    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def storage_local_path_resolved(self) -> Path:
        return Path(self.storage_local_path).resolve()

    @property
    def is_production(self) -> bool:
        return self.environment == "production"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached Settings instance.

    lru_cache guarantees the .env file is parsed only once. FastAPI's DI
    system will inject the same instance everywhere via `Depends(get_settings)`.
    """
    return Settings()  # type: ignore[call-arg]
