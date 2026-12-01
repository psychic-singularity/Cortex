import re
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from cortex.models import EmbeddingAdapter, EvidenceItem, GeneratorAdapter
from cortex.retrieval import RetrievedCandidate, retrieve_evidence
from cortex.storage import Revision

INSUFFICIENT_EVIDENCE_ANSWER = (
    "Insufficient evidence in the indexed repository snapshots to answer this question."
)


def _answer_references(answer: str) -> set[str] | None:
    """Reserve [E...] for canonical citations; reject grouped or truncated markers."""
    references: set[str] = set()
    for marker in re.finditer(r"\[[Ee][^\]\n]*(?:\]|(?=\n|$))", answer):
        if re.fullmatch(r"\[E[1-9][0-9]*\]", marker.group()) is None:
            return None
        references.add(marker.group()[1:-1])
    return references


@dataclass(frozen=True)
class Citation:
    evidence_id: str
    chunk_id: str
    revision_id: str
    source_key: str
    source_kind: str
    source_url: str
    commit_sha: str | None
    start_offset: int
    end_offset: int
    quote_start_offset: int
    quote_end_offset: int
    quote: str


@dataclass(frozen=True)
class QueryResult:
    answer: str
    sufficient_evidence: bool
    citations: list[Citation]
    evidence_gaps: list[str]
    retrieved_count: int
    embedding_model: str | None
    generator_model: str


def _to_evidence_items(
    candidates: list[RetrievedCandidate],
) -> tuple[list[EvidenceItem], dict[str, tuple[EvidenceItem, RetrievedCandidate]]]:
    items: list[EvidenceItem] = []
    by_id: dict[str, tuple[EvidenceItem, RetrievedCandidate]] = {}
    for index, candidate in enumerate(candidates, start=1):
        eid = f"E{index}"
        item = EvidenceItem(
            evidence_id=eid,
            chunk_id=candidate.chunk_id,
            revision_id=candidate.revision_id,
            source_key=candidate.source_key,
            source_kind=candidate.source_kind,
            source_url=candidate.source_url,
            commit_sha=candidate.commit_sha,
            source_timestamp=candidate.source_timestamp,
            start_offset=candidate.start_offset,
            end_offset=candidate.end_offset,
            text=candidate.text,
        )
        items.append(item)
        by_id[eid] = (item, candidate)
    return items, by_id


def answer_question(
    session: Session,
    repository: str,
    question: str,
    generator: GeneratorAdapter,
    embedder: EmbeddingAdapter | None = None,
    top_k: int = 8,
) -> QueryResult:
    """Retrieve active evidence, generate an answer, and enforce strict citation grounding."""
    retrieval = retrieve_evidence(
        session=session,
        repository=repository,
        question=question,
        embedder=embedder,
        top_k=top_k,
    )
    embedding_model = embedder.model_id if embedder is not None else None
    if not retrieval.candidates:
        return QueryResult(
            answer=INSUFFICIENT_EVIDENCE_ANSWER,
            sufficient_evidence=False,
            citations=[],
            evidence_gaps=retrieval.gaps,
            retrieved_count=0,
            embedding_model=embedding_model,
            generator_model=generator.model_id,
        )

    evidence_items, by_id = _to_evidence_items(retrieval.candidates)
    generated = generator.generate(question.strip(), evidence_items)
    revisions = {
        revision.id: revision
        for revision in session.scalars(
            select(Revision)
            .where(Revision.id.in_({item.revision_id for item in evidence_items}))
            .execution_options(populate_existing=True)
        )
    }

    verified_citations: list[Citation] = []
    seen_citations: set[tuple[str, str]] = set()
    invalid_citation = False
    for raw_citation in generated.citations:
        matched = by_id.get(raw_citation.evidence_id)
        if matched is None:
            invalid_citation = True
            continue
        item, candidate = matched
        quote = raw_citation.quote.strip()
        if not quote or quote not in item.text:
            invalid_citation = True
            continue
        revision = revisions.get(candidate.revision_id)
        # Existing offsets describe the chunk. Quote offsets are absolute Unicode
        # positions in its revision; repeated quotes use the first match in the chunk.
        quote_start = candidate.start_offset + item.text.index(quote)
        quote_end = quote_start + len(quote)
        if (
            revision is None
            or not 0 <= candidate.start_offset <= candidate.end_offset <= len(revision.text)
            or revision.text[candidate.start_offset : candidate.end_offset] != item.text
            or revision.text[quote_start:quote_end] != quote
        ):
            invalid_citation = True
            continue
        dedupe_key = (candidate.chunk_id, quote)
        if dedupe_key in seen_citations:
            continue
        seen_citations.add(dedupe_key)
        verified_citations.append(
            Citation(
                evidence_id=item.evidence_id,
                chunk_id=candidate.chunk_id,
                revision_id=candidate.revision_id,
                source_key=candidate.source_key,
                source_kind=candidate.source_kind,
                source_url=candidate.source_url,
                commit_sha=candidate.commit_sha,
                start_offset=candidate.start_offset,
                end_offset=candidate.end_offset,
                quote_start_offset=quote_start,
                quote_end_offset=quote_end,
                quote=quote,
            )
        )

    # One valid quote must not mask a bad reference elsewhere in the answer.
    references = _answer_references(generated.answer)
    citation_ids = {citation.evidence_id for citation in verified_citations}
    sufficient = bool(
        generated.sufficient_evidence
        and generated.answer.strip()
        and citation_ids
        and not invalid_citation
        and references == citation_ids
    )
    answer = generated.answer if sufficient else INSUFFICIENT_EVIDENCE_ANSWER
    return QueryResult(
        answer=answer,
        sufficient_evidence=sufficient,
        citations=verified_citations if sufficient else [],
        evidence_gaps=retrieval.gaps,
        retrieved_count=len(retrieval.candidates),
        embedding_model=embedding_model,
        generator_model=generator.model_id,
    )
