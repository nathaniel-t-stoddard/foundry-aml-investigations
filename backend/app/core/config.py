from __future__ import annotations

from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]
DEV_JWT_SECRET = "dev-only-change-me-0123456789abcdef"  # noqa: S105 - documented local-only default


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    environment: Literal["local", "test", "demo", "production"] = "local"
    database_url: str = "postgresql+asyncpg://aml:aml@localhost:5402/aml"

    # auth: "demo" issues persona tokens without a password (portfolio demo); "oidc" is the
    # production seam (validate tokens from the enterprise IdP) and is intentionally not wired here.
    auth_mode: Literal["demo", "oidc"] = "demo"
    jwt_secret: SecretStr = SecretStr(DEV_JWT_SECRET)
    jwt_ttl_minutes: int = 240
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3102"])

    clock: Literal["demo", "system"] = "demo"
    business_date: date | None = None

    ontology_path: Path = REPO_ROOT / "foundry/ontology/ontology.yaml"
    dataset_root: Path = REPO_ROOT / "data/foundry"

    # LLM: replay (default, no network, $0), live (real API calls), record (live + save fixtures)
    llm_mode: Literal["replay", "live", "record"] = "replay"
    llm_model: str = "claude-opus-5-5"
    llm_effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    llm_max_tokens: int = 16000
    llm_fixtures_dir: Path = REPO_ROOT / "backend/fixtures/llm"
    sar_draft_max_evidence: int = 60  # evidence items sent to the drafting model per case

    rate_limit_per_minute: int = 600  # per client IP; one screen of the web app makes about 8 calls
    otel_exporter_otlp_endpoint: str | None = None
    log_level: str = "INFO"

    @model_validator(mode="after")
    def _check_secrets(self) -> Settings:
        secret = self.jwt_secret.get_secret_value()
        if len(secret) < 32:
            raise ValueError("JWT_SECRET must be at least 32 characters")
        if self.environment == "production" and secret == DEV_JWT_SECRET:
            raise ValueError("JWT_SECRET must be set to a private value in production")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
