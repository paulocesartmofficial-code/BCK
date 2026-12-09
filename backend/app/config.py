"""Configuração lida exclusivamente de variáveis de ambiente (.env no servidor).

Nenhum segredo tem valor padrão utilizável em produção: a aplicação recusa iniciar
em produção com JWT_SECRET fraco.
"""
from decimal import Decimal
from functools import lru_cache
from zoneinfo import ZoneInfo

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: str = Field("production", alias="BCK_ENV")  # production | development | test
    database_url: str = Field(..., alias="DATABASE_URL")
    jwt_secret: str = Field(..., alias="JWT_SECRET")
    data_dir: str = Field("/data", alias="BCK_DATA_DIR")
    public_url: str = Field("http://localhost", alias="BCK_PUBLIC_URL")
    cors_origins: str = Field("", alias="BCK_CORS_ORIGINS")
    timezone: str = Field("America/Sao_Paulo", alias="BCK_TIMEZONE")

    access_token_minutes: int = Field(15, alias="ACCESS_TOKEN_MINUTES")
    refresh_token_days: int = Field(30, alias="REFRESH_TOKEN_DAYS")
    login_max_failures: int = Field(5, alias="LOGIN_MAX_FAILURES")
    login_lock_minutes: int = Field(15, alias="LOGIN_LOCK_MINUTES")

    max_upload_mb: int = Field(25, alias="MAX_UPLOAD_MB")

    # Teto legal de juros simples mensais (%). Padrão conservador; confirme com advogado.
    legal_max_monthly_rate: Decimal = Field(Decimal("1.00"), alias="LEGAL_MAX_MONTHLY_RATE")

    # Comunicação
    msg_quiet_start: int = Field(20, alias="MSG_QUIET_START_HOUR")  # não sugerir mensagens a partir de 20h
    msg_quiet_end: int = Field(8, alias="MSG_QUIET_END_HOUR")  # ... até 8h
    msg_min_interval_hours: int = Field(72, alias="MSG_MIN_INTERVAL_HOURS")

    # Backup
    backup_age_recipient: str = Field("", alias="BACKUP_AGE_RECIPIENT")
    backup_rclone_remote: str = Field("", alias="BACKUP_RCLONE_REMOTE")
    backup_hour: int = Field(3, alias="BACKUP_HOUR")

    @field_validator("jwt_secret")
    @classmethod
    def _secret_len(cls, v: str) -> str:
        if len(v) < 32:
            raise ValueError("JWT_SECRET precisa ter pelo menos 32 caracteres (gere com: openssl rand -hex 32)")
        return v

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    @property
    def is_production(self) -> bool:
        return self.environment == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
