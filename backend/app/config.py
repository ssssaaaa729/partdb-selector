from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Runtime configuration. Secrets are read from environment variables or .env."""

    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
        case_sensitive=False,
    )

    site_name: str = Field(default="元器件选型台", alias="SELECTOR_SITE_NAME")

    # Part-DB read-only upstream
    partdb_base_url: str = Field(default="https://microelec-lab.duckdns.org", alias="PARTDB_BASE_URL")
    partdb_public_url: str | None = Field(default=None, alias="PARTDB_PUBLIC_URL")
    partdb_readonly_token: SecretStr | None = Field(default=None, alias="PARTDB_READONLY_TOKEN")
    partdb_token_file: str | None = Field(default=None, alias="PARTDB_TOKEN_FILE")
    request_timeout_seconds: float = Field(default=12.0, alias="SELECTOR_REQUEST_TIMEOUT")
    request_retries: int = Field(default=2, ge=0, le=5, alias="SELECTOR_REQUEST_RETRIES")
    upstream_concurrency: int = Field(default=8, ge=1, le=32, alias="SELECTOR_UPSTREAM_CONCURRENCY")

    # Fail closed: an env flag alone never installs a safe writer. See stock-movements.md.
    stock_write_enabled: bool = Field(default=False, alias="SELECTOR_STOCK_WRITE_ENABLED")
    stock_journal_path: str | None = Field(default=None, alias="SELECTOR_STOCK_JOURNAL_PATH")
    # Only same-host workers sharing one local observation database are supported.
    stock_observation_topology: Literal["single_host"] = Field(default="single_host", alias="SELECTOR_STOCK_OBSERVATION_TOPOLOGY")
    stock_observation_path: str | None = Field(default=None, alias="SELECTOR_STOCK_OBSERVATION_PATH")
    stock_public_origin: str | None = Field(default=None, alias="SELECTOR_STOCK_PUBLIC_ORIGIN")

    # Caching and result sizes
    cache_ttl_seconds: int = Field(default=300, ge=1, le=3600, alias="SELECTOR_CACHE_TTL_SECONDS")
    page_size_default: int = Field(default=12, ge=1, le=50, alias="SELECTOR_PAGE_SIZE_DEFAULT")
    page_size_max: int = Field(default=50, ge=1, le=100, alias="SELECTOR_PAGE_SIZE_MAX")

    # Development/demo switch. Never enable this in the deployed lab service.
    demo_mode: bool = Field(default=False, alias="SELECTOR_DEMO_MODE")

    # Access control for the selector site itself
    auth_mode: Literal["basic", "proxy"] = Field(default="basic", alias="SELECTOR_AUTH_MODE")
    basic_auth_user: str | None = Field(default=None, alias="SELECTOR_BASIC_USER")
    basic_auth_password: SecretStr | None = Field(default=None, alias="SELECTOR_BASIC_PASSWORD")

    enable_docs: bool = Field(default=False, alias="SELECTOR_ENABLE_DOCS")
    log_level: str = Field(default="INFO", alias="SELECTOR_LOG_LEVEL")

    @property
    def public_base_url(self) -> str:
        return (self.partdb_public_url or self.partdb_base_url).rstrip("/")

    def read_token(self) -> str | None:
        if self.partdb_readonly_token and self.partdb_readonly_token.get_secret_value().strip():
            return self.partdb_readonly_token.get_secret_value().strip()
        if self.partdb_token_file:
            token_path = Path(self.partdb_token_file)
            if token_path.is_file():
                value = token_path.read_text(encoding="utf-8").strip()
                return value or None
        return None

    def validate_runtime(self) -> None:
        if not self.demo_mode:
            if not self.partdb_base_url:
                raise RuntimeError("PARTDB_BASE_URL 未配置")
            if not self.read_token():
                raise RuntimeError(
                    "缺少 Part-DB 只读令牌：请设置 PARTDB_READONLY_TOKEN 或 PARTDB_TOKEN_FILE"
                )
        if self.auth_mode == "basic":
            if not self.basic_auth_user or not self.basic_auth_password:
                raise RuntimeError(
                    "SELECTOR_AUTH_MODE=basic 时必须配置 SELECTOR_BASIC_USER 与 SELECTOR_BASIC_PASSWORD"
                )
