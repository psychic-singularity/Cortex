from sqlalchemy import select
from sqlalchemy.orm import Session

from cortex.models import EmbeddingAdapter, ModelError
from cortex.storage import Chunk, ChunkEmbedding, Revision, Source


def _embed_and_store(
    session: Session,
    chunk_rows: list[Chunk],
    embedder: EmbeddingAdapter,
    batch_size: int,
) -> int:
    if batch_size < 1:
        raise ValueError("batch_size must be positive")
    indexed = 0
    for start in range(0, len(chunk_rows), batch_size):
        batch = chunk_rows[start : start + batch_size]
        vectors = embedder.embed([chunk.text for chunk in batch])
        if len(vectors) != len(batch):
            raise ModelError("Embedding count mismatch")
        for chunk, vector in zip(batch, vectors, strict=True):
            if len(vector) != embedder.dimensions:
                raise ModelError(
                    f"Embedding dimension mismatch: expected {embedder.dimensions}, "
                    f"got {len(vector)}"
                )
            session.add(
                ChunkEmbedding(
                    chunk_id=chunk.id,
                    embedding_model=embedder.model_id,
                    dimensions=embedder.dimensions,
                    embedding=[float(x) for x in vector],
                )
            )
            indexed += 1
        session.flush()
    return indexed


def index_revision_chunks(
    session: Session,
    revision_id: str,
    embedder: EmbeddingAdapter,
    batch_size: int = 32,
) -> int:
    """Embed and stage missing chunks for one revision within the caller's transaction."""
    existing = select(ChunkEmbedding.chunk_id).where(
        ChunkEmbedding.embedding_model == embedder.model_id
    )
    rows = session.scalars(
        select(Chunk)
        .where(Chunk.revision_id == revision_id, ~Chunk.id.in_(existing))
        .order_by(Chunk.ordinal)
    ).all()
    if not rows:
        return 0
    return _embed_and_store(session, rows, embedder, batch_size)


def index_missing_chunks(
    session: Session,
    repository: str,
    embedder: EmbeddingAdapter,
    batch_size: int = 32,
) -> int:
    """Backfill embeddings for active, non-deleted chunks missing for embedder.model_id."""
    existing = select(ChunkEmbedding.chunk_id).where(
        ChunkEmbedding.embedding_model == embedder.model_id
    )
    rows = session.scalars(
        select(Chunk)
        .join(Revision, Chunk.revision_id == Revision.id)
        .join(Source, Revision.id == Source.current_revision_id)
        .where(
            Source.repository == repository,
            Source.withdrawn.is_(False),
            Revision.deleted.is_(False),
            ~Chunk.id.in_(existing),
        )
        .order_by(Source.source_key, Chunk.ordinal)
    ).all()
    if not rows:
        return 0
    indexed = 0
    for start in range(0, len(rows), batch_size):
        batch = rows[start : start + batch_size]
        indexed += _embed_and_store(session, batch, embedder, batch_size)
        session.commit()
    return indexed
