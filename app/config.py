from functools import lru_cache
from typing import Literal
from urllib.parse import urlsplit

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class DatabaseSettings(BaseSettings):
    """Database connection settings shared with Alembic without loading app secrets."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str


class Settings(DatabaseSettings):
    """Full application configuration loaded from the runtime environment."""

    bot_token: SecretStr
    admin_chat_id: int | None = None
    business_name: str = "Macaron Atelier"
    mini_app_url: str = "http://localhost:5173/"
    support_username: str | None = None
    log_level: str = "INFO"
    tbank_env: Literal["test", "production"] = "test"
    t_bank_test_api_url: str = "https://rest-api-test.tinkoff.ru"
    t_bank_production_api_url: str = "https://securepay.tinkoff.ru"
    t_bank_terminal_key: str | None = None
    t_bank_password: SecretStr | None = None
    t_bank_api_token: SecretStr | None = None
    t_bank_webhook_url: str | None = None
    t_bank_success_url: str | None = None
    t_bank_fail_url: str | None = None

    @field_validator("t_bank_test_api_url", "t_bank_production_api_url")
    @classmethod
    def require_secure_tbank_api_urls(cls, value: str) -> str:
        parsed = urlsplit(value)
        if parsed.scheme != "https" or not parsed.hostname:
            raise ValueError("T-Bank API URLs must use HTTPS")
        return value

    @field_validator("t_bank_production_api_url")
    @classmethod
    def require_tbank_production_host(cls, value: str) -> str:
        try:
            parsed = urlsplit(value)
            port = parsed.port
        except ValueError as error:
            raise ValueError("T-Bank production API URL must target securepay.tinkoff.ru") from error

        if (
            parsed.scheme != "https"
            or parsed.hostname != "securepay.tinkoff.ru"
            or port not in (None, 443)
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path not in ("", "/")
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("T-Bank production API URL must target https://securepay.tinkoff.ru")
        return value

    @field_validator("t_bank_webhook_url", "t_bank_success_url", "t_bank_fail_url")
    @classmethod
    def require_secure_tbank_callback_urls(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        parsed = urlsplit(value)
        if parsed.scheme != "https" or not parsed.hostname:
            raise ValueError("T-Bank callback URLs must use HTTPS")
        return value

    @property
    def t_bank_api_url(self) -> str:
        """Return the API host selected by the explicit, test-by-default environment mode."""
        if self.tbank_env == "production":
            return self.t_bank_production_api_url
        return self.t_bank_test_api_url


@lru_cache
def get_settings() -> Settings:
    return Settings()


@lru_cache
def get_database_settings() -> DatabaseSettings:
    return DatabaseSettings()
