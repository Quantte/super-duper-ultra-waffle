from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SECRETSTORE_", env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./secretstore.db"
    encryption_secret: str = "change-me-before-production"
    access_token_ttl_minutes: int = 60 * 24 * 30


@lru_cache
def get_settings() -> Settings:
    return Settings()
