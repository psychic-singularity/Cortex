import os

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from cortex.indexing import index_missing_chunks
from cortex.ingestion import WorkerBusy, repository_connection
from cortex.models import HashEmbeddingAdapter, ModelError
from cortex.retrieval import retrieve_evidence
from cortex.storage import Base, ChunkEmbedding, Revision, database
from tests.test_ingestion import REPO, counts, snapshot, sync

pytestmark = pytest.mark.postgres


@pytest.fixture
def postgres():
    url = os.environ.get("CORTEX_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set CORTEX_TEST_DATABASE_URL to a disposable PostgreSQL database")
    engine = database(url)
    # Never drop canonical evidence: this suite uses its own dedicated test schema.
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE EXTENSION IF NOT EXISTS vector")
        connection.exec_driver_sql("CREATE SCHEMA IF NOT EXISTS cortex_test")
    test_engine = engine.execution_options(schema_translate_map={None: "cortex_test"})
    Base.metadata.drop_all(test_engine)
    Base.metadata.create_all(test_engine)
    yield test_engine
    Base.metadata.drop_all(test_engine)
    with engine.begin() as connection:
        connection.exec_driver_sql("DROP SCHEMA cortex_test")
    engine.dispose()


def test_real_postgres_transactions_timestamps_and_lock(postgres):
    assert sync(postgres, [snapshot()]).status == "succeeded"
    sync(postgres, [snapshot()])
    assert counts(postgres) == (1, 1)
    with Session(postgres) as session:
        revision = session.scalar(select(Revision))
        assert revision.observed_at.tzinfo is not None
        assert revision.source_timestamp.tzinfo is not None
    with repository_connection(postgres, "test/cortex"):
        with pytest.raises(WorkerBusy):
            with repository_connection(postgres, "test/cortex"):
                pytest.fail("Second worker acquired an occupied lock")
    with repository_connection(postgres, "test/cortex"):
        pass


def test_real_postgres_partial_import_and_retry(postgres):
    from cortex.ingestion import retry_job, run_job
    from tests.test_ingestion import Inventory

    sync(postgres, [snapshot(), snapshot("Other", "issue:2")])
    job = sync(postgres, [snapshot("Edit")], fail=True)
    assert job.status == "failed"
    with Session(postgres) as session:
        assert session.scalar(select(func.count()).select_from(Revision)) == 3
        retry_job(session, job.id, "test/cortex")
    run_job(postgres, "test/cortex", Inventory([snapshot("Edit")]))
    assert counts(postgres) == (2, 4)


def test_real_postgres_pgvector_and_fts(postgres):
    sync(
        postgres,
        [
            snapshot(
                "Atlas production uses PostgreSQL 17 with pgvector.", key="markdown:README.md"
            ),
            snapshot("Temporary draft note about MongoDB.", key="issue:9"),
        ],
    )
    # Withdraw issue:9 and verify neither pgvector nor FTS surfaces it.
    sync(
        postgres,
        [
            snapshot(
                "Atlas production uses PostgreSQL 17 with pgvector.",
                key="markdown:README.md",
            )
        ],
    )
    embedder = HashEmbeddingAdapter(model_id="hash-v1", dimensions=32)
    with Session(postgres) as session:
        assert index_missing_chunks(session, REPO, embedder) == 1
        result = retrieve_evidence(
            session,
            REPO,
            "PostgreSQL pgvector",
            embedder=embedder,
            top_k=5,
        )
        assert len(result.candidates) == 1
        candidate = result.candidates[0]
        assert candidate.source_key == "markdown:README.md"
        assert set(candidate.methods) == {"dense", "keyword"}
        assert candidate.dense_score is not None and candidate.keyword_score is not None


def test_postgres_index_coverage_and_incompatible_vectors(postgres):
    embedder = HashEmbeddingAdapter(dimensions=32)
    sync(postgres, [snapshot("PostgreSQL first")])
    with Session(postgres) as session:
        index_missing_chunks(session, REPO, embedder)
    sync(postgres, [snapshot("PostgreSQL first"), snapshot("PostgreSQL second", "issue:2")])
    with Session(postgres) as session:
        result = retrieve_evidence(session, REPO, "PostgreSQL", embedder)
        assert any("1/2 active chunks" in gap for gap in result.gaps)
        assert len(result.candidates) == 2
        with pytest.raises(ModelError, match="incompatible"):
            retrieve_evidence(session, REPO, "PostgreSQL", HashEmbeddingAdapter(dimensions=16))
        assert index_missing_chunks(session, REPO, embedder) == 1
        session.execute(update(ChunkEmbedding).values(embedding=[1.0] * 8))
        session.commit()
        # Stored metadata still says 32; catch physical vector corruption before <=>.
        with pytest.raises(ModelError, match="Stored embedding dimension mismatch"):
            retrieve_evidence(session, REPO, "PostgreSQL", embedder)
