import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from cortex.indexing import index_missing_chunks, index_revision_chunks
from cortex.ingestion import enqueue, run_job
from cortex.models import HashEmbeddingAdapter, ModelError
from cortex.storage import Chunk, ChunkEmbedding, EmbeddingIndex, Revision, Source, SyncJob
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


def test_index_identity_cannot_be_reused_even_when_no_chunks_are_missing(engine):
    sync(engine, [snapshot("PostgreSQL")])
    with Session(engine) as session:
        first = HashEmbeddingAdapter("registered", 16)
        index_missing_chunks(session, REPO, first)
        changed = HashEmbeddingAdapter("registered", 32)
        with pytest.raises(ModelError, match="incompatible"):
            index_missing_chunks(session, REPO, changed)
        changed = HashEmbeddingAdapter("registered", 16)
        changed.index_identity = "different-provider-or-revision"
        with pytest.raises(ModelError, match="incompatible"):
            index_missing_chunks(session, REPO, changed)
        assert session.get(EmbeddingIndex, "registered").dimensions == 16
        assert session.scalar(select(func.count()).select_from(ChunkEmbedding)) == 1


@pytest.mark.parametrize("value", [None, [], [[1.0] * 4], [[float("nan")] * 8], [[True] * 8]])
def test_custom_embedder_invalid_output_rolls_back_ingestion(engine, value):
    class InvalidEmbedder:
        model_id = "invalid"
        dimensions = 8

        def embed(self, texts):
            return value

    with Session(engine) as session:
        job_id = enqueue(session, REPO, []).id
    run_job(engine, REPO, Inventory([snapshot("PostgreSQL")]), embedder=InvalidEmbedder())
    with Session(engine) as session:
        assert session.get(SyncJob, job_id).status == "failed"
        for model in (Source, Revision, ChunkEmbedding, EmbeddingIndex):
            assert session.scalar(select(func.count()).select_from(model)) == 0


def test_legacy_embeddings_require_new_model_id(engine):
    sync(engine, [snapshot("PostgreSQL")])
    with Session(engine) as session:
        index_missing_chunks(session, REPO, HashEmbeddingAdapter("legacy", 16))
        session.delete(session.get(EmbeddingIndex, "legacy"))
        session.commit()
        with pytest.raises(ModelError, match="provenance unknown"):
            index_missing_chunks(session, REPO, HashEmbeddingAdapter("legacy", 16))
        assert index_missing_chunks(session, REPO, HashEmbeddingAdapter("new-version", 16)) == 1
        assert session.scalar(select(func.count()).select_from(ChunkEmbedding)) == 2


@pytest.mark.parametrize("batch_size", [0, -1])
def test_invalid_batch_size_is_rejected_for_empty_indexes(engine, batch_size):
    with Session(engine) as session:
        embedder = HashEmbeddingAdapter()
        with pytest.raises(ValueError, match="batch_size"):
            index_missing_chunks(session, REPO, embedder, batch_size)
        with pytest.raises(ValueError, match="batch_size"):
            index_revision_chunks(session, "missing", embedder, batch_size)
