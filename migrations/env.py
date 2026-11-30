from alembic import context
from sqlalchemy import create_engine, pool

from cortex.config import Settings
from cortex.storage import Base

target_metadata = Base.metadata


def include_object(object, name, type_, reflected, compare_to):
    # ix_chunk_fts is a PostgreSQL-only GIN expression index managed in migration 0003.
    return not (type_ == "index" and name == "ix_chunk_fts")


def run_migrations_offline():
    context.configure(
        url=Settings().database_url,
        target_metadata=target_metadata,
        include_object=include_object,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online():
    engine = create_engine(Settings().database_url, poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            include_object=include_object,
        )
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
