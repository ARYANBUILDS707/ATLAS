"""Recreate the throwaway browser-test database. Only ever touches `atlas_e2e`.

Run with the backend environment: (cd backend && uv run python ../scripts/e2e_database.py)
"""

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from atlas_api.config import REPO_ROOT, get_settings

NAME = "atlas_e2e"


def main() -> None:
    base = get_settings().database_url
    admin = create_engine(base.set(database="postgres"), poolclass=NullPool,
                          isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(text(f"DROP DATABASE IF EXISTS {NAME} WITH (FORCE)"))
        connection.execute(text(f"CREATE DATABASE {NAME} TEMPLATE template0"))
    admin.dispose()
    config = Config(str(REPO_ROOT / "backend" / "alembic.ini"))
    config.attributes["url"] = base.set(database=NAME)
    command.upgrade(config, "head")


if __name__ == "__main__":
    main()
