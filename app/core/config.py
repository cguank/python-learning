from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Task Manager API"
    log_level: str = "INFO"
    database_url: str = "mysql+pymysql://root:root@127.0.0.1/test?charset=utf8"
    jwt_secret_key: str = "change-this-in-real-projects-at-least-32-bytes"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: float = 0.5
    refresh_token_expire_days: int = 7
    refresh_token_cookie_name: str = "refresh_token"
    refresh_token_cookie_secure: bool = True
    refresh_token_cookie_samesite: str = "None"
    redis_url: str = "redis://localhost:6379/0"
    redis_key_prefix: str = "task_manager"
    upload_dir: str = "uploads"
    max_upload_size: int = 5 * 1024 * 1024
    first_admin_email: str | None = None
    first_admin_password: str | None = None
    allowed_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://localhost:5173"]
    )

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    @field_validator("allowed_origins", mode="before")
    @classmethod
    def parse_allowed_origins(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip().startswith("["):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
