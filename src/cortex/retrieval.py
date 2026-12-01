import math
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import Float, func, select
from sqlalchemy.orm import Session

from cortex.indexing import ensure_embedding_index
from cortex.models import EmbeddingAdapter, ModelError, tokenize_terms, validate_embeddings
from cortex.storage import Chunk, ChunkEmbedding, Revision, Source, SyncJob

_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "did",
        "do",
        "does",
        "for",
        "from",
        "how",
        "in",
        "is",
        "it",
        "of",
        "on",
        "or",
        "that",
        "the",
        "this",
        "to",
        "was",
        "were",
        "what",
        "when",
        "where",
        "which",
        "who",
        "why",
        "with",
    }
)


@dataclass(frozen=True)
class RetrievedCandidate:
    chunk_id: str
    revision_id: str
    source_id: str
    source_key: str
    source_kind: str
    source_url: str
    commit_sha: str | None
    source_timestamp: datetime | None
    observed_at: datetime
    start_offset: int
    end_offset: int
    text: str
    score: float
    dense_score: float | None
    keyword_score: float | None
    methods: tuple[str, ...]


@dataclass(frozen=True)
class RetrievalResult:
    candidates: list[RetrievedCandidate]
    gaps: list[str]


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    if len(a) != len(b) or not a:
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def _tokenize_query(text: str) -> list[str]:
    tokens = tokenize_terms(text)
    meaningful = [tok for tok in tokens if tok not in _STOPWORDS]
    return meaningful or tokens


def _active_chunk_query(repository: str):
    return (
        select(Chunk, Revision, Source)
        .join(Revision, Chunk.revision_id == Revision.id)
        .join(Source, Revision.id == Source.current_revision_id)
        .where(
            Source.repository == repository,
            Source.withdrawn.is_(False),
            Revision.deleted.is_(False),
        )
    )


def _dense_candidates(
    session: Session,
    repository: str,
    question: str,
    embedder: EmbeddingAdapter,
    limit: int,
) -> tuple[list[tuple[Chunk, Revision, Source, float]], list[str]]:
    gaps: list[str] = []
    ensure_embedding_index(session, embedder)
    query_vec = validate_embeddings(embedder.embed([question]), 1, embedder.dimensions)[0]
    active_count = session.scalar(
        select(func.count()).select_from(_active_chunk_query(repository).subquery())
    )
    indexed_count = session.scalar(
        select(func.count())
        .select_from(ChunkEmbedding)
        .join(Chunk, ChunkEmbedding.chunk_id == Chunk.id)
        .join(Revision, Chunk.revision_id == Revision.id)
        .join(Source, Revision.id == Source.current_revision_id)
        .where(
            Source.repository == repository,
            Source.withdrawn.is_(False),
            Revision.deleted.is_(False),
            ChunkEmbedding.embedding_model == embedder.model_id,
        )
    )
    if active_count and not indexed_count:
        gaps.append(
            f"No chunk embeddings indexed for model {embedder.model_id}; dense search skipped."
        )
        return [], gaps
    if indexed_count < active_count:
        gaps.append(
            f"Partial embedding coverage for model {embedder.model_id}: "
            f"{indexed_count}/{active_count} active chunks indexed."
        )
    if not any(query_vec):
        gaps.append("Query embedding is zero; dense search skipped.")
        return [], gaps
    dialect = session.bind.dialect.name if session.bind is not None else ""
    if dialect == "postgresql":
        bad_vector = session.scalar(
            select(ChunkEmbedding.id)
            .where(
                ChunkEmbedding.embedding_model == embedder.model_id,
                func.vector_dims(ChunkEmbedding.embedding) != embedder.dimensions,
            )
            .limit(1)
        )
        if bad_vector is not None:
            raise ModelError("Stored embedding dimension mismatch")
        distance = ChunkEmbedding.embedding.op("<=>", return_type=Float)(query_vec)
        rows = session.execute(
            select(Chunk, Revision, Source, (1.0 - distance).label("dense_score"))
            .join(ChunkEmbedding, ChunkEmbedding.chunk_id == Chunk.id)
            .join(Revision, Chunk.revision_id == Revision.id)
            .join(Source, Revision.id == Source.current_revision_id)
            .where(
                Source.repository == repository,
                Source.withdrawn.is_(False),
                Revision.deleted.is_(False),
                ChunkEmbedding.embedding_model == embedder.model_id,
            )
            .order_by(distance.asc(), Chunk.id.asc())
            .limit(limit)
        ).all()
        return [
            (chunk, rev, src, float(score))
            for chunk, rev, src, score in rows
            if score is not None and math.isfinite(float(score)) and float(score) > 0.0
        ], gaps

    rows = session.execute(
        select(Chunk, Revision, Source, ChunkEmbedding.embedding)
        .join(ChunkEmbedding, ChunkEmbedding.chunk_id == Chunk.id)
        .join(Revision, Chunk.revision_id == Revision.id)
        .join(Source, Revision.id == Source.current_revision_id)
        .where(
            Source.repository == repository,
            Source.withdrawn.is_(False),
            Revision.deleted.is_(False),
            ChunkEmbedding.embedding_model == embedder.model_id,
        )
    ).all()
    scored: list[tuple[Chunk, Revision, Source, float]] = []
    for chunk, rev, src, vector in rows:
        vector = validate_embeddings([vector], 1, embedder.dimensions)[0]
        sim = _cosine_similarity(query_vec, vector)
        if math.isfinite(sim) and sim > 0.0:
            scored.append((chunk, rev, src, sim))
    scored.sort(key=lambda item: (-item[3], item[0].id))
    return scored[:limit], gaps


def _keyword_candidates(
    session: Session,
    repository: str,
    question: str,
    limit: int,
) -> list[tuple[Chunk, Revision, Source, float]]:
    dialect = session.bind.dialect.name if session.bind is not None else ""
    if dialect == "postgresql":
        ts_vector = func.to_tsvector("english", Chunk.text)
        ts_query = func.websearch_to_tsquery("english", question)
        rank = func.ts_rank_cd(ts_vector, ts_query).label("keyword_score")
        rows = session.execute(
            select(Chunk, Revision, Source, rank)
            .join(Revision, Chunk.revision_id == Revision.id)
            .join(Source, Revision.id == Source.current_revision_id)
            .where(
                Source.repository == repository,
                Source.withdrawn.is_(False),
                Revision.deleted.is_(False),
                ts_vector.op("@@")(ts_query),
            )
            .order_by(rank.desc(), Chunk.id.asc())
            .limit(limit)
        ).all()
        return [(chunk, rev, src, float(score)) for chunk, rev, src, score in rows if score > 0]

    terms = _tokenize_query(question)
    if not terms:
        return []
    unique_terms = list(dict.fromkeys(terms))
    rows = session.execute(_active_chunk_query(repository)).all()
    scored: list[tuple[Chunk, Revision, Source, float]] = []
    for chunk, rev, src in rows:
        chunk_tokens = tokenize_terms(chunk.text)
        if not chunk_tokens:
            continue
        counts: dict[str, int] = {}
        for tok in chunk_tokens:
            counts[tok] = counts.get(tok, 0) + 1
        matched = sum(1 for term in unique_terms if term in counts)
        if matched == 0:
            continue
        tf = sum(counts.get(term, 0) for term in unique_terms) / len(chunk_tokens)
        score = (matched / len(unique_terms)) + tf
        scored.append((chunk, rev, src, score))
    scored.sort(key=lambda item: (-item[3], item[0].id))
    return scored[:limit]


def retrieve_evidence(
    session: Session,
    repository: str,
    question: str,
    embedder: EmbeddingAdapter | None = None,
    top_k: int = 8,
) -> RetrievalResult:
    """Retrieve and RRF-fuse active dense + keyword evidence candidates."""
    cleaned = question.strip()
    if not cleaned:
        raise ValueError("Question must not be empty")
    if top_k < 1:
        raise ValueError("top_k must be positive")

    pool_limit = max(top_k * 2, 16)
    gaps: list[str] = []

    latest_job = session.scalar(
        select(SyncJob)
        .where(SyncJob.repository == repository, SyncJob.status == "succeeded")
        .order_by(SyncJob.finished_at.desc(), SyncJob.created_at.desc())
        .limit(1)
    )
    if latest_job is not None and latest_job.gaps:
        gaps.extend(latest_job.gaps)

    dense_rows: list[tuple[Chunk, Revision, Source, float]] = []
    if embedder is None:
        gaps.append("Embedding provider disabled; dense retrieval skipped.")
    else:
        dense_rows, dense_gaps = _dense_candidates(
            session, repository, cleaned, embedder, pool_limit
        )
        gaps.extend(dense_gaps)

    keyword_rows = _keyword_candidates(session, repository, cleaned, pool_limit)

    fused: dict[str, dict] = {}
    rrf_k = 60

    for rank, (chunk, rev, src, score) in enumerate(dense_rows, start=1):
        entry = fused.setdefault(
            chunk.id,
            {
                "chunk": chunk,
                "rev": rev,
                "src": src,
                "rrf": 0.0,
                "dense_score": None,
                "keyword_score": None,
                "methods": [],
            },
        )
        entry["rrf"] += 1.0 / (rrf_k + rank)
        entry["dense_score"] = score
        entry["methods"].append("dense")

    for rank, (chunk, rev, src, score) in enumerate(keyword_rows, start=1):
        entry = fused.setdefault(
            chunk.id,
            {
                "chunk": chunk,
                "rev": rev,
                "src": src,
                "rrf": 0.0,
                "dense_score": None,
                "keyword_score": None,
                "methods": [],
            },
        )
        entry["rrf"] += 1.0 / (rrf_k + rank)
        entry["keyword_score"] = score
        entry["methods"].append("keyword")

    ranked = sorted(fused.values(), key=lambda item: (-item["rrf"], item["chunk"].id))[:top_k]
    candidates = [
        RetrievedCandidate(
            chunk_id=item["chunk"].id,
            revision_id=item["rev"].id,
            source_id=item["src"].id,
            source_key=item["src"].source_key,
            source_kind=item["src"].kind,
            source_url=item["src"].url,
            commit_sha=item["rev"].commit_sha,
            source_timestamp=item["rev"].source_timestamp,
            observed_at=item["rev"].observed_at,
            start_offset=item["chunk"].start_offset,
            end_offset=item["chunk"].end_offset,
            text=item["chunk"].text,
            score=item["rrf"],
            dense_score=item["dense_score"],
            keyword_score=item["keyword_score"],
            methods=tuple(item["methods"]),
        )
        for item in ranked
    ]
    return RetrievalResult(candidates=candidates, gaps=list(dict.fromkeys(gaps)))
