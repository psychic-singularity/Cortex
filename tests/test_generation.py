import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from cortex.generation import INSUFFICIENT_EVIDENCE_ANSWER, answer_question
from cortex.indexing import index_missing_chunks
from cortex.models import GeneratedAnswer, GeneratedCitation, HashEmbeddingAdapter
from cortex.storage import Chunk, Revision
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
                    GeneratedCitation("E1", "Atlas migrated to PostgreSQL in PR #12"),
                ],
            )
        )
        res = answer_question(session, REPO, "Why did Atlas migrate?", gen, embedder=embedder)
        assert res.sufficient_evidence is True
        assert res.answer == "Atlas migrated to PostgreSQL [E1]."
        assert len(res.citations) == 1
        assert res.citations[0].source_key == "pr:12"
        assert res.citations[0].quote == "Atlas migrated to PostgreSQL in PR #12"


@pytest.mark.parametrize(
    ("answer", "citations"),
    [
        ("PostgreSQL.", [GeneratedCitation("E1", "PostgreSQL")]),
        ("PostgreSQL [E1][E999].", [GeneratedCitation("E1", "PostgreSQL")]),
        ("PostgreSQL [E2].", [GeneratedCitation("E1", "PostgreSQL")]),
        ("PostgreSQL [E1, E2].", [GeneratedCitation("E1", "PostgreSQL")]),
        ("PostgreSQL [E1][e2].", [GeneratedCitation("E1", "PostgreSQL")]),
        ("PostgreSQL [E1][E2", [GeneratedCitation("E1", "PostgreSQL")]),
        ("PostgreSQL [E01].", [GeneratedCitation("E1", "PostgreSQL")]),
        ("   ", [GeneratedCitation("E1", "PostgreSQL")]),
        (
            "PostgreSQL [E1].",
            [GeneratedCitation("E1", "PostgreSQL"), GeneratedCitation("E999", "PostgreSQL")],
        ),
        (
            "PostgreSQL [E1].",
            [GeneratedCitation("E1", "PostgreSQL"), GeneratedCitation("E1", "SQLite")],
        ),
    ],
)
def test_inconsistent_citations_fail_closed(engine, answer, citations):
    sync(engine, [snapshot("Atlas uses PostgreSQL.")])
    with Session(engine) as session:
        result = answer_question(
            session, REPO, "PostgreSQL", FakeGenerator(GeneratedAnswer(answer, True, citations))
        )
    assert not result.sufficient_evidence
    assert result.answer == INSUFFICIENT_EVIDENCE_ANSWER
    assert result.citations == []


@pytest.mark.parametrize(
    ("answer", "sufficient"),
    [("Atlas uses PostgreSQL [E1][E2], with evidence [E1].", True), ("Atlas [E1].", False)],
)
def test_citation_list_matches_references_in_both_directions(engine, answer, sufficient):
    sync(engine, [snapshot("Atlas uses PostgreSQL."), snapshot("PostgreSQL stores Atlas.", "pr:2")])

    class Generator:
        model_id = "fixture"

        def generate(self, question, evidence):
            return GeneratedAnswer(
                answer,
                True,
                [GeneratedCitation(item.evidence_id, item.text) for item in evidence]
                + [GeneratedCitation("E1", "PostgreSQL")],
            )

    with Session(engine) as session:
        result = answer_question(session, REPO, "PostgreSQL", Generator())
    assert result.sufficient_evidence is sufficient
    if sufficient:
        assert {citation.evidence_id for citation in result.citations} == {"E1", "E2"}
        assert len(result.citations) == 3
    else:
        assert result.answer == INSUFFICIENT_EVIDENCE_ANSWER
        assert result.citations == []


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


def test_quote_offsets_are_revision_relative_unicode_spans(engine):
    quote = "PostgreSQL supports transactions."
    source_text = "🧠 e\u0301 " * 500 + f"\n\n{quote} More context. {quote}"
    sync(engine, [snapshot(source_text)])
    generator = FakeGenerator(
        GeneratedAnswer("Transactions [E1].", True, [GeneratedCitation("E1", f"  {quote}  ")])
    )
    with Session(engine) as session:
        result = answer_question(session, REPO, "PostgreSQL", generator)
        assert result.sufficient_evidence
        citation = result.citations[0]
        revision = session.get(Revision, citation.revision_id)
        chunk = session.get(Chunk, citation.chunk_id)
        assert citation.start_offset == chunk.start_offset > 0
        assert citation.end_offset == chunk.end_offset
        assert revision.text[citation.start_offset : citation.end_offset] == chunk.text
        assert revision.text[citation.quote_start_offset : citation.quote_end_offset] == quote
        assert citation.quote_start_offset == source_text.index(quote)
        assert citation.quote_end_offset == source_text.index(quote) + len(quote)
        assert citation.quote_start_offset > citation.start_offset
        assert citation.quote_end_offset < citation.end_offset


def test_quote_in_corrupted_chunk_cannot_support_answer(engine):
    sync(engine, [snapshot("Atlas uses PostgreSQL.")])
    with Session(engine) as session:
        chunk = session.scalar(select(Chunk))
        chunk.text = "Fabricated PostgreSQL evidence."
        session.commit()
        generator = FakeGenerator(
            GeneratedAnswer(
                "PostgreSQL [E1].", True, [GeneratedCitation("E1", "Fabricated PostgreSQL")]
            )
        )
        result = answer_question(session, REPO, "PostgreSQL", generator)
    assert not result.sufficient_evidence
    assert result.answer == INSUFFICIENT_EVIDENCE_ANSWER
    assert result.citations == []
