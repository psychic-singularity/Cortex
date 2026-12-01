from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from cortex.api import create_app
from cortex.config import Settings
from cortex.generation import INSUFFICIENT_EVIDENCE_ANSWER
from cortex.indexing import index_missing_chunks
from cortex.models import GeneratedAnswer, GeneratedCitation, HashEmbeddingAdapter, ModelError
from cortex.storage import Revision
from tests.test_ingestion import snapshot, sync


class _StubGenerator:
    model_id = "stub-gen-v1"

    def __init__(self, fail=False):
        self.fail = fail

    def generate(self, question, evidence):
        if self.fail:
            raise ModelError("Generator HTTP 503")
        return GeneratedAnswer(
            answer="Atlas uses PostgreSQL [E1].",
            sufficient_evidence=True,
            citations=[GeneratedCitation("E1", "Atlas production uses PostgreSQL.")],
        )


@pytest.mark.parametrize(
    "extra",
    [
        {"valid_at": "2026-03-25T12:00:00Z"},
        {"known_at": "2026-03-25T12:00:00Z"},
        {"valid_at": None, "known_at": None},
        {"topk": 3},
    ],
)
def test_query_rejects_unknown_fields_before_processing(engine, extra):
    # No configured generator: reaching the handler would return 503, not 422.
    app = create_app(Settings(llm_provider="none", embedding_provider="none"), engine)
    with TestClient(app) as client:
        response = client.post("/query", json={"question": "What DB?", **extra})
    assert response.status_code == 422
    errors = response.json()["detail"]
    assert {error["loc"][-1] for error in errors} == set(extra)
    assert all(error["type"] == "extra_forbidden" for error in errors)


def test_enqueue_poll_and_missing_job(engine):
    app = create_app(Settings(repository="test/cortex", markdown_paths=[]), engine)
    with TestClient(app) as client:
        assert client.get("/health").status_code == 503
        with engine.begin() as connection:
            connection.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32))"))
            connection.execute(text("INSERT INTO alembic_version VALUES ('0003')"))
        health = client.get("/health").json()
        assert health == {"status": "ready", "phase": "rag-baseline"}
        assert client.post("/query", json={"question": "What DB?"}).status_code == 503
        response = client.post("/sync")
        assert response.status_code == 202
        job = response.json()
        assert job["status"] == "queued" and job["attempts"] == 0
        polled = client.get(f"/jobs/{job['id']}").json()
        # SQLite strips timezone metadata; the PostgreSQL suite checks aware persistence.
        first_time = datetime.fromisoformat(job.pop("created_at")).replace(tzinfo=None)
        read_time = datetime.fromisoformat(polled.pop("created_at")).replace(tzinfo=None)
        assert first_time == read_time
        assert polled == job
        assert client.get("/jobs/missing").status_code == 404
        assert client.post(f"/jobs/{job['id']}/retry").status_code == 409


def test_query_endpoint_returns_grounded_citations_and_errors(engine):
    source_text = "🧠 Notes\n\nAtlas production uses PostgreSQL.\nAdditional context."
    sync(engine, [snapshot(source_text, key="markdown:README.md")])
    embedder = HashEmbeddingAdapter(dimensions=32)
    with Session(engine) as session:
        index_missing_chunks(session, "test/cortex", embedder)

    settings = Settings(repository="test/cortex", markdown_paths=["README.md"])
    app = create_app(settings, engine, embedder=embedder, generator=_StubGenerator())
    with TestClient(app) as client:
        resp = client.post("/query", json={"question": "What DB does Atlas use?"})
        assert resp.status_code == 200
        body = resp.json()
        assert body["sufficient_evidence"] is True
        assert body["answer"] == "Atlas uses PostgreSQL [E1]."
        assert len(body["citations"]) == 1
        assert body["citations"][0]["source_key"] == "markdown:README.md"
        citation = body["citations"][0]
        with Session(engine) as session:
            revision = session.get(Revision, citation["revision_id"])
            assert (
                revision.text[citation["quote_start_offset"] : citation["quote_end_offset"]]
                == citation["quote"]
            )
        assert citation["start_offset"] == 0
        assert citation["end_offset"] == len(source_text)
        assert citation["quote_start_offset"] == source_text.index(citation["quote"])
        assert citation["quote_end_offset"] < citation["end_offset"]
        assert body["generator_model"] == "stub-gen-v1"

        unsupported = client.post("/query", json={"question": "Does Atlas use Cassandra?"})
        assert unsupported.status_code == 200
        # Stub always cites "Atlas production uses PostgreSQL." unless no chunks matched.
        # Empty question fails validation cleanly:
        assert client.post("/query", json={"question": "   "}).status_code == 422

    # Unrelated question with keyword+dense returning nothing or insufficient evidence:
    failing_app = create_app(
        settings, engine, embedder=embedder, generator=_StubGenerator(fail=True)
    )
    with TestClient(failing_app) as client:
        err = client.post("/query", json={"question": "PostgreSQL"})
        assert err.status_code == 502

    keyword_only_app = create_app(
        settings, engine, embedder=None, generator=_StubGenerator(fail=True)
    )
    with TestClient(keyword_only_app) as client:
        no_match = client.post("/query", json={"question": "zzzzunlikelytoken"})
        assert no_match.status_code == 200
        assert no_match.json()["sufficient_evidence"] is False
        assert no_match.json()["answer"] == INSUFFICIENT_EVIDENCE_ANSWER
