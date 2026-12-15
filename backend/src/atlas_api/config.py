from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, field_validator
from atlas_science.sar_model import CARD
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

    # Scientific jobs (amendment A06): one API instance with a bounded local process pool.
    job_workers: int = Field(2, ge=1, le=8, validation_alias="ATLAS_JOB_WORKERS")
    job_timeout_seconds: int = Field(600, ge=1, le=86_400,
                                     validation_alias="ATLAS_JOB_TIMEOUT_SECONDS")
    max_active_jobs: int = Field(20, ge=1, le=1000, validation_alias="ATLAS_MAX_ACTIVE_JOBS")

    artifact_root: Path = Field(REPO_ROOT / "artifacts", validation_alias="ATLAS_ARTIFACT_ROOT")

    # Pretrained SAR model (M4.2): pinned weights outside Git, from scripts/fetch_sar_model.py.
    sar_model_path: Path = Field(
        REPO_ROOT / "models" / "tidetrace-oil-unet" / CARD.revision / CARD.file,
        validation_alias="ATLAS_SAR_MODEL_PATH")
    # CPU only: MPS differed from CPU on real data (D102).
    sar_model_threads: int = Field(4, ge=1, le=16, validation_alias="ATLAS_SAR_MODEL_THREADS")

    @field_validator("artifact_root", "sar_model_path")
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
