from logging.config import fileConfig

from alembic import context
from geoalchemy2 import alembic_helpers
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from atlas_api.config import get_settings
from atlas_api.models import Base

config = context.config
if config.config_file_name:
    fileConfig(config.config_file_name, disable_existing_loggers=False)


def include_object(obj, name, type_, reflected, compare_to) -> bool:
    # spatial_ref_sys belongs to the PostGIS extension, not to our models.
    return not (type_ == "table" and name == "spatial_ref_sys")


def run(url) -> None:
    settings = get_settings()
    engine = create_engine(
        url,
        poolclass=NullPool,
        connect_args={
            "connect_timeout": settings.db_connect_timeout_seconds,
            # The image puts tiger and topology on the search_path, which would make their
            # tables look unmanaged and autogenerate would propose dropping them.
            "options": "-c search_path=public",
        },
    )
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=Base.metadata,
            include_object=include_object,
            render_item=alembic_helpers.render_item,
        )
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()



def run_offline(url) -> None:
    """Print SQL for inspection (`alembic upgrade 0001:head --sql`) without connecting."""
    context.configure(url=url, target_metadata=Base.metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


# Tests override the target database through config.attributes.
target_url = config.attributes.get("url", get_settings().database_url)
if context.is_offline_mode():
    run_offline(target_url)
else:
    run(target_url)
