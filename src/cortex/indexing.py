from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from cortex.models import EmbeddingAdapter, ModelError, embedding_identity, validate_embeddings
from cortex.storage import Chunk, ChunkEmbedding, EmbeddingIndex, Revision, Source


def ensure_embedding_index(session: Session, embedder: EmbeddingAdapter, *, create=False):
    """Bind a model ID to one vector space, including across concurrent workers."""
    signature = embedding_identity(embedder)
    registered = session.get(EmbeddingIndex, embedder.model_id, populate_existing=True)
    if registered is None:
        legacy = session.scalar(
            select(ChunkEmbedding.id)
            .where(ChunkEmbedding.embedding_model == embedder.model_id)
            .limit(1)
        )
        if legacy is not None:
            raise ModelError("Embedding index provenance unknown; reindex with a new model ID")
        if not create:
            return
        # Unique key plus ON CONFLICT prevents racing registrations from mixing spaces.
        insert = postgres_insert if session.bind.dialect.name == "postgresql" else sqlite_insert
        session.execute(
            insert(EmbeddingIndex)
            .values(
                embedding_model=embedder.model_id,
                dimensions=embedder.dimensions,
                identity=signature,
            )
            .on_conflict_do_nothing(index_elements=["embedding_model"])
        )
        registered = session.get(EmbeddingIndex, embedder.model_id, populate_existing=True)
    if registered.dimensions != embedder.dimensions or registered.identity != signature:
        raise ModelError("Embedding index incompatible; reindex with a new model ID")
    # Include historical rows: hiding old incompatible dimensions must not permit reuse.
    mismatch = session.scalar(
        select(ChunkEmbedding.id)
        .where(
            ChunkEmbedding.embedding_model == embedder.model_id,
            ChunkEmbedding.dimensions != embedder.dimensions,
        )
        .limit(1)
    )
    if mismatch is not None:
        raise ModelError("Embedding index dimensions inconsistent; reindex with a new model ID")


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
        vectors = validate_embeddings(
            embedder.embed([chunk.text for chunk in batch]), len(batch), embedder.dimensions
        )
        for chunk, vector in zip(batch, vectors, strict=True):
            session.add(
                ChunkEmbedding(
                    chunk_id=chunk.id,
                    embedding_model=embedder.model_id,
                    dimensions=embedder.dimensions,
                    embedding=vector,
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
    if batch_size < 1:
        raise ValueError("batch_size must be positive")
    ensure_embedding_index(session, embedder, create=True)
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
    if batch_size < 1:
        raise ValueError("batch_size must be positive")
    ensure_embedding_index(session, embedder, create=True)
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
