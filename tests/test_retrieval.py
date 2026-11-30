from sqlalchemy.orm import Session

from cortex.indexing import index_missing_chunks
from cortex.models import HashEmbeddingAdapter
from cortex.retrieval import retrieve_evidence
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
