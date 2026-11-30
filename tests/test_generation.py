from sqlalchemy.orm import Session

from cortex.generation import INSUFFICIENT_EVIDENCE_ANSWER, answer_question
from cortex.indexing import index_missing_chunks
from cortex.models import GeneratedAnswer, GeneratedCitation, HashEmbeddingAdapter
from tests.test_ingestion import REPO, snapshot, sync


class FakeGenerator:
    model_id = "fake-gen-v1"

    def __init__(self, response: GeneratedAnswer):
        self._response = response
        self.called = False

    def generate(self, question, evidence):
        self.called = True
        return self._response


def test_answer_question_enforces_valid_verbatim_citations(engine):
    sync(
        engine,
        [
            snapshot(
                "Atlas migrated to PostgreSQL in PR #12 for transactional consistency.",
                key="pr:12",
            )
        ],
    )
    embedder = HashEmbeddingAdapter(dimensions=32)
    with Session(engine) as session:
        index_missing_chunks(session, REPO, embedder)
        gen = FakeGenerator(
            GeneratedAnswer(
                answer="Atlas migrated to PostgreSQL [E1].",
                sufficient_evidence=True,
                citations=[
                    GeneratedCitation("E1", "Atlas migrated to PostgreSQL in PR #12"),
                    GeneratedCitation("E999", "fabricated source"),
                    GeneratedCitation("E1", "nonexistent quote not in chunk"),
                ],
            )
        )
        res = answer_question(session, REPO, "Why did Atlas migrate?", gen, embedder=embedder)
        assert res.sufficient_evidence is True
        assert res.answer == "Atlas migrated to PostgreSQL [E1]."
        assert len(res.citations) == 1
        assert res.citations[0].source_key == "pr:12"
        assert res.citations[0].quote == "Atlas migrated to PostgreSQL in PR #12"


def test_answer_question_rejects_ungrounded_or_empty_retrieval(engine):
    embedder = HashEmbeddingAdapter(dimensions=32)
    with Session(engine) as session:
        gen = FakeGenerator(
            GeneratedAnswer(
                answer="Should not be called",
                sufficient_evidence=True,
                citations=[GeneratedCitation("E1", "x")],
            )
        )
        empty_res = answer_question(session, REPO, "What DB?", gen, embedder=embedder)
        assert empty_res.sufficient_evidence is False
        assert empty_res.answer == INSUFFICIENT_EVIDENCE_ANSWER
        assert not gen.called

    sync(engine, [snapshot("Atlas uses PostgreSQL.", key="issue:1")])
    with Session(engine) as session:
        index_missing_chunks(session, REPO, embedder)
        bad_cite_gen = FakeGenerator(
            GeneratedAnswer(
                answer="Atlas uses SQLite.",
                sufficient_evidence=True,
                citations=[GeneratedCitation("E1", "Atlas uses SQLite.")],
            )
        )
        rejected = answer_question(
            session, REPO, "What database does Atlas use?", bad_cite_gen, embedder=embedder
        )
        assert rejected.sufficient_evidence is False
        assert rejected.answer == INSUFFICIENT_EVIDENCE_ANSWER
        assert rejected.citations == []
