from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_ignore_empty=True)

    environment: Literal["development", "production"] = "production"
    log_level: str = "INFO"

    database_url: str
    redis_url: str = "redis://redis:6379/0"

    # 32 випадкові байти у hex: шифрування доказів, TOTP-секретів і ключа ШІ.
    master_key: str
    # Одноразовий код для створення першого адміністратора.
    setup_token: str
    session_hours: int = 12
    cookie_secure: bool = False
    allowed_origins: str = "http://localhost:3000"

    bitcoin_network: Literal["main", "test", "signet", "regtest"] = "main"
    chain_backend: Literal["auto", "core", "esplora"] = "auto"
    bitcoin_rpc_url: str | None = None
    bitcoin_rpc_user: str | None = None
    bitcoin_rpc_password: str | None = None
    bitcoin_rpc_timeout: float = 30
    bitcoin_rpc_scan_timeout: float = 1800
    esplora_url: str | None = None
    esplora_timeout: float = 20
    max_history_txs: int = Field(default=500, ge=25, le=5000)

    data_dir: Path = Path("/data")
    inbox_dir: Path = Path("/evidence-inbox")
    max_upload_mb: int = Field(default=256, ge=1, le=2048)

    ai_provider: Literal["anthropic", "openai"] | None = None
    ai_api_key: str | None = None
    ai_model: str | None = None
    ai_base_url: str | None = None
    ai_max_tokens: int = 4096

    tx_require_second_approver: bool = False
    tx_broadcast_enabled: bool = True
    monitor_interval_seconds: int = Field(default=600, ge=30)

    @field_validator("master_key")
    @classmethod
    def _check_master(cls, v: str) -> str:
        try:
            raw = bytes.fromhex(v)
        except ValueError as exc:
            raise ValueError("MASTER_KEY має бути рядком hex") from exc
        if len(raw) != 32:
            raise ValueError("MASTER_KEY має містити рівно 32 байти (64 символи hex)")
        return v

    @field_validator("setup_token")
    @classmethod
    def _check_setup(cls, v: str) -> str:
        if len(v) < 16:
            raise ValueError("SETUP_TOKEN має містити щонайменше 16 символів")
        return v

    @property
    def origins(self) -> set[str]:
        return {o.strip().rstrip("/") for o in self.allowed_origins.split(",") if o.strip()}

    @property
    def evidence_dir(self) -> Path:
        return self.data_dir / "evidence"


@lru_cache
def get_settings() -> Settings:
    return Settings()
