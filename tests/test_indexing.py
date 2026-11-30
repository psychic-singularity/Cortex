import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from cortex.indexing import index_missing_chunks
from cortex.ingestion import enqueue, run_job
from cortex.models import HashEmbeddingAdapter, ModelError
from cortex.storage import Chunk, ChunkEmbedding, Revision, Source, SyncJob
from tests.test_ingestion import REPO, Inventory, snapshot, sync


class BrokenEmbedder:
    model_id = "broken-v1"
    dimensions = 8

    def embed(self, texts):
        return [[0.1] * 4 for _ in texts]


def test_index_missing_chunks_skips_withdrawn_and_superseded(engine):
    sync(engine, [snapshot("Initial text", "issue:1"), snapshot("Second issue", "issue:2")])
    sync(engine, [snapshot("Updated text", "issue:1")])  # issue:1 edited, issue:2 withdrawn

    embedder = HashEmbeddingAdapter(model_id="hash-v1", dimensions=16)
    with Session(engine) as session:
        assert index_missing_chunks(session, REPO, embedder, batch_size=1) == 1
        assert index_missing_chunks(session, REPO, embedder, batch_size=1) == 0

        embeddings = session.scalars(select(ChunkEmbedding)).all()
        assert len(embeddings) == 1
        chunk = session.get(Chunk, embeddings[0].chunk_id)
        assert chunk.text == "Updated text"

        alt_embedder = HashEmbeddingAdapter(model_id="hash-v2", dimensions=32)
        assert index_missing_chunks(session, REPO, alt_embedder) == 1
        assert session.scalar(select(func.count()).select_from(ChunkEmbedding)) == 2


def test_run_job_embeds_transactionally_and_rolls_back_on_error(engine):
    embedder = HashEmbeddingAdapter(model_id="hash-v1", dimensions=16)
    with Session(engine) as session:
        job_id = enqueue(session, REPO, []).id
    assert run_job(engine, REPO, Inventory([snapshot("First", "issue:1")]), embedder=embedder) == (
        job_id
    )
    with Session(engine) as session:
        assert session.get(SyncJob, job_id).status == "succeeded"
        assert session.scalar(select(func.count()).select_from(ChunkEmbedding)) == 1

    with Session(engine) as session:
        failed_id = enqueue(session, REPO, []).id
    run_job(
        engine,
        REPO,
        Inventory([snapshot("First", "issue:1"), snapshot("Second", "issue:2")]),
        embedder=BrokenEmbedder(),
    )
    with Session(engine) as session:
        failed = session.get(SyncJob, failed_id)
        assert failed.status == "failed"
        assert "dimension mismatch" in failed.error
        assert session.scalar(select(func.count()).select_from(Source)) == 1
        assert session.scalar(select(func.count()).select_from(Revision)) == 1
        assert session.scalar(select(func.count()).select_from(ChunkEmbedding)) == 1

    with Session(engine) as session:
        with pytest.raises(ModelError):
            index_missing_chunks(session, REPO, BrokenEmbedder())
