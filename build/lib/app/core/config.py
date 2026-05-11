from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SECRETSTORE_", env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./secretstore.db"
    encryption_secret: str = "change-me-before-production"
    access_token_ttl_minutes: int = 60 * 24 * 30
    app_base_url: str = "http://localhost:3000"
    mail_enabled: bool = False
    mail_host: str = "localhost"
    mail_port: int = 1025
    mail_username: str | None = None
    mail_password: str | None = None
    mail_from_email: str = "secretstore@localhost"
    mail_from_name: str = "SecretStore"
    mail_use_tls: bool = False
    mail_use_ssl: bool = False
    mail_timeout_seconds: int = 10


@lru_cache
def get_settings() -> Settings:
    return Settings()
