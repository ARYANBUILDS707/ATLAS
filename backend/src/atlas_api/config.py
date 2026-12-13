from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL

REPO_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    """Runtime configuration from environment variables and the repository .env file."""

    model_config = SettingsConfigDict(env_file=REPO_ROOT / ".env", extra="ignore")

    postgres_db: str = "atlas"
    postgres_user: str = "atlas"
    postgres_password: SecretStr = SecretStr("")
    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5435

    api_port: int = Field(8001, validation_alias="ATLAS_API_PORT")
    cors_origins: str = Field(
        "http://localhost:3000,http://127.0.0.1:3000", validation_alias="ATLAS_CORS_ORIGINS"
    )
    # libpq treats values below 2 as 2.
    db_connect_timeout_seconds: int = Field(
        2, ge=2, le=30, validation_alias="ATLAS_DB_CONNECT_TIMEOUT_SECONDS"
    )

    artifact_root: Path = Field(REPO_ROOT / "artifacts", validation_alias="ATLAS_ARTIFACT_ROOT")

    @field_validator("artifact_root")
    @classmethod
    def relative_to_repository(cls, value: Path) -> Path:
        return value if value.is_absolute() else REPO_ROOT / value

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def database_url(self) -> URL:
        return URL.create(
            "postgresql+psycopg",
            username=self.postgres_user,
            password=self.postgres_password.get_secret_value(),
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
