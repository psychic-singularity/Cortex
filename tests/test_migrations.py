"""Exercise real migrations in a database created exclusively for this test."""

import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url

from tests.test_ingestion import counts, snapshot, sync

pytestmark = pytest.mark.postgres
PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_postgres_migration_lifecycle_preserves_evidence():
    configured_url = os.environ.get("CORTEX_TEST_DATABASE_URL")
    if not configured_url:
        pytest.skip("Set CORTEX_TEST_DATABASE_URL to a disposable PostgreSQL database")
    # Never downgrade or drop the configured database. Only this generated database
    # belongs to the test; creation failure must not trigger cleanup of other data.
    database_name = f"cortex_migrations_{uuid4().hex}"
    url = make_url(configured_url).set(database=database_name)
    admin = create_engine(configured_url, isolation_level="AUTOCOMMIT")
    created = False
    engine = None
    try:
        with admin.connect() as connection:
            connection.exec_driver_sql(f'CREATE DATABASE "{database_name}"')
        created = True
        engine = create_engine(url)

        def alembic(*arguments):
            environment = dict(os.environ)
            environment["CORTEX_DATABASE_URL"] = url.render_as_string(hide_password=False)
            result = subprocess.run(
                [sys.executable, "-m", "alembic", *arguments],
                cwd=PROJECT_ROOT,
                env=environment,
                capture_output=True,
                text=True,
                timeout=60,
            )
            assert result.returncode == 0, result.stdout + result.stderr

        alembic("upgrade", "0002")
        assert sync(engine, [snapshot("Evidence before embedding migration")]).status == "succeeded"
        evidence_counts = counts(engine)
        alembic("upgrade", "0003")
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO chunk_embedding "
                    "(id, chunk_id, embedding_model, dimensions, embedding, created_at) "
                    "SELECT 'legacy', id, 'legacy-model', 8, '[1,1,1,1,1,1,1,1]', now() "
                    "FROM chunk LIMIT 1"
                )
            )
        alembic("upgrade", "head")
        alembic("check")
        assert counts(engine) == evidence_counts
        with engine.connect() as connection:
            assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "0004"
            assert connection.scalar(text("SELECT to_regclass('ix_chunk_fts')")) is not None
            assert connection.scalar(
                text("SELECT extname FROM pg_extension WHERE extname='vector'")
            )
            assert connection.scalar(text("SELECT count(*) FROM embedding_index")) == 0
            assert connection.scalar(text("SELECT count(*) FROM chunk_embedding")) == 1
        assert "chunk_embedding" in inspect(engine).get_table_names()
        assert "embedding_index" in inspect(engine).get_table_names()
        alembic("upgrade", "head")  # Re-running migration must be harmless.
        alembic("downgrade", "0002")
        assert counts(engine) == evidence_counts
        assert "chunk_embedding" not in inspect(engine).get_table_names()
        assert "embedding_index" not in inspect(engine).get_table_names()
        with engine.connect() as connection:
            assert connection.scalar(text("SELECT to_regclass('ix_chunk_fts')")) is None
        alembic("upgrade", "head")
        alembic("check")
        assert counts(engine) == evidence_counts
    finally:
        if engine is not None:
            engine.dispose()
        if created:
            with admin.connect() as connection:
                connection.exec_driver_sql(f'DROP DATABASE "{database_name}"')
        admin.dispose()
