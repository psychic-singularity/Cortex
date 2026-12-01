import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from cortex.indexing import index_missing_chunks
from cortex.models import HashEmbeddingAdapter, ModelError
from cortex.retrieval import retrieve_evidence
from cortex.storage import ChunkEmbedding, EmbeddingIndex
from tests.test_ingestion import REPO, snapshot, sync


def test_hybrid_retrieval_deduplicates_and_excludes_withdrawn_and_old_revisions(engine):
    sync(
        engine,
        [
            snapshot(
                "MongoDB was the initial database before migration.",
                key="markdown:README.md",
            ),
            snapshot(
                "Issue 2: latency spikes with legacy cache zx991.",
                key="issue:2",
            ),
            snapshot(
                "Temporary note to be removed.",
                key="issue:3",
            ),
        ],
    )
    # Edit README to PostgreSQL and withdraw issue:3.
    sync(
        engine,
        [
            snapshot(
                "Atlas production now uses PostgreSQL 17 with pgvector.",
                key="markdown:README.md",
            ),
            snapshot(
                "Issue 2: latency spikes with legacy cache zx991.",
                key="issue:2",
            ),
        ],
    )
    embedder = HashEmbeddingAdapter(model_id="hash-v1", dimensions=64)
    with Session(engine) as session:
        index_missing_chunks(session, REPO, embedder)
        result = retrieve_evidence(
            session,
            REPO,
            "Which database does Atlas production use now?",
            embedder=embedder,
            top_k=5,
        )
        keys = [c.source_key for c in result.candidates]
        assert "markdown:README.md" in keys
        assert "issue:3" not in keys
        assert len(keys) == len(set(keys))
        readme = next(c for c in result.candidates if c.source_key == "markdown:README.md")
        assert "PostgreSQL 17" in readme.text
        assert "MongoDB" not in readme.text
        assert set(readme.methods) == {"dense", "keyword"}

        # Exact identifier keyword lookup works even without embeddings.
        kw_only = retrieve_evidence(session, REPO, "zx991", embedder=None, top_k=5)
        assert kw_only.candidates[0].source_key == "issue:2"
        assert kw_only.candidates[0].methods == ("keyword",)
        assert any("dense retrieval skipped" in g for g in kw_only.gaps)


def test_retrieval_reports_missing_embeddings_gap(engine):
    sync(engine, [snapshot("PostgreSQL migration PR", key="pr:1")])
    embedder = HashEmbeddingAdapter(model_id="hash-v1", dimensions=64)
    with Session(engine) as session:
        result = retrieve_evidence(session, REPO, "PostgreSQL", embedder=embedder)
        assert len(result.candidates) == 1
        assert any("No chunk embeddings indexed" in g for g in result.gaps)


def test_partial_index_coverage_is_visible_and_backfill_repairs_it(engine):
    sync(engine, [snapshot("PostgreSQL first")])
    embedder = HashEmbeddingAdapter(dimensions=16)
    with Session(engine) as session:
        index_missing_chunks(session, REPO, embedder)
    sync(engine, [snapshot("PostgreSQL first"), snapshot("PostgreSQL second", "issue:2")])
    with Session(engine) as session:
        partial = retrieve_evidence(session, REPO, "PostgreSQL", embedder)
        assert any("1/2 active chunks" in gap for gap in partial.gaps)
        assert len(partial.candidates) == 2  # Keyword retrieval still covers unembedded evidence.
        assert index_missing_chunks(session, REPO, embedder) == 1
        complete = retrieve_evidence(session, REPO, "PostgreSQL", embedder)
        assert not any("Partial embedding coverage" in gap for gap in complete.gaps)


@pytest.mark.parametrize("value", [None, [], [[0.1] * 4], [[float("inf")] * 16]])
def test_query_vectors_from_custom_adapters_are_validated(engine, value):
    class InvalidQuery(HashEmbeddingAdapter):
        def embed(self, texts):
            return value

    with Session(engine) as session:
        with pytest.raises(ModelError):
            retrieve_evidence(session, REPO, "PostgreSQL", InvalidQuery(dimensions=16))


@pytest.mark.parametrize("corruption", ["dimensions", "vector", "identity", "legacy"])
def test_incompatible_indexes_fail_before_distance_query(engine, corruption):
    sync(engine, [snapshot("PostgreSQL")])
    embedder = HashEmbeddingAdapter(dimensions=16)
    with Session(engine) as session:
        index_missing_chunks(session, REPO, embedder)
        embedding = session.scalar(select(ChunkEmbedding))
        if corruption == "dimensions":
            embedding.dimensions = 32
        elif corruption == "vector":
            embedding.embedding = [1.0] * 8
        elif corruption == "identity":
            embedder.index_identity = "changed-provider"
        else:
            session.delete(session.get(EmbeddingIndex, embedder.model_id))
        session.commit()
        with pytest.raises(ModelError):
            retrieve_evidence(session, REPO, "PostgreSQL", embedder)


def test_zero_query_vector_uses_keyword_fallback(engine):
    class ZeroQuery(HashEmbeddingAdapter):
        def embed(self, texts):
            return [[0.0] * self.dimensions for _ in texts]

    sync(engine, [snapshot("PostgreSQL")])
    embedder = ZeroQuery(dimensions=16)
    with Session(engine) as session:
        index_missing_chunks(session, REPO, embedder)
        result = retrieve_evidence(session, REPO, "PostgreSQL", embedder)
        assert result.candidates[0].methods == ("keyword",)
        assert any("Query embedding is zero" in gap for gap in result.gaps)
