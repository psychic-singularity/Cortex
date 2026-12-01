from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
)
from sqlalchemy.dialects.postgresql.base import ischema_names
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker
from sqlalchemy.types import UserDefinedType


class VectorType(UserDefinedType):
    """pgvector column type for PostgreSQL; paired with JSON variant in SQLite tests."""

    cache_ok = True

    def get_col_spec(self, **kw) -> str:
        return "vector"

    def bind_processor(self, dialect):
        def process(value):
            if value is None:
                return None
            return "[" + ",".join(str(float(x)) for x in value) + "]"

        return process

    def result_processor(self, dialect, coltype):
        def process(value):
            if value is None:
                return None
            if isinstance(value, str):
                inner = value.strip()[1:-1].strip()
                return [float(x) for x in inner.split(",")] if inner else []
            return [float(x) for x in value]

        return process


ischema_names.setdefault("vector", VectorType)


def now() -> datetime:
    return datetime.now(UTC)


def identifier() -> str:
    return str(uuid4())


class Base(DeclarativeBase):
    pass


class Source(Base):
    __tablename__ = "source"
    __table_args__ = (UniqueConstraint("repository", "source_key"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=identifier)
    repository: Mapped[str] = mapped_column(String(255), index=True)
    repository_id: Mapped[int] = mapped_column(BigInteger)
    source_key: Mapped[str] = mapped_column(String(1024))
    kind: Mapped[str] = mapped_column(String(40))
    url: Mapped[str] = mapped_column(Text)
    current_revision_id: Mapped[str | None] = mapped_column(String(36))
    withdrawn: Mapped[bool] = mapped_column(Boolean, default=False)


class Revision(Base):
    __tablename__ = "revision"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=identifier)
    source_id: Mapped[str] = mapped_column(ForeignKey("source.id"), index=True)
    fingerprint: Mapped[str] = mapped_column(String(64))
    source_timestamp: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    commit_sha: Mapped[str | None] = mapped_column(String(64))
    text: Mapped[str] = mapped_column(Text)
    raw: Mapped[dict] = mapped_column(JSON)
    deleted: Mapped[bool] = mapped_column(Boolean, default=False)
    parser_version: Mapped[str] = mapped_column(String(40), default="github-v1")


class Chunk(Base):
    __tablename__ = "chunk"
    __table_args__ = (UniqueConstraint("revision_id", "ordinal"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=identifier)
    revision_id: Mapped[str] = mapped_column(ForeignKey("revision.id"), index=True)
    ordinal: Mapped[int] = mapped_column(Integer)
    start_offset: Mapped[int] = mapped_column(Integer)
    end_offset: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    chunker_version: Mapped[str] = mapped_column(String(40), default="chars-v1")


class ChunkEmbedding(Base):
    __tablename__ = "chunk_embedding"
    __table_args__ = (UniqueConstraint("chunk_id", "embedding_model"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=identifier)
    chunk_id: Mapped[str] = mapped_column(ForeignKey("chunk.id"), index=True)
    embedding_model: Mapped[str] = mapped_column(String(128), index=True)
    dimensions: Mapped[int] = mapped_column(Integer)
    embedding: Mapped[list[float]] = mapped_column(VectorType().with_variant(JSON(), "sqlite"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class EmbeddingIndex(Base):
    __tablename__ = "embedding_index"
    embedding_model: Mapped[str] = mapped_column(String(128), primary_key=True)
    dimensions: Mapped[int] = mapped_column(Integer)
    identity: Mapped[str] = mapped_column(String(64))


class SyncJob(Base):
    __tablename__ = "sync_job"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=identifier)
    repository: Mapped[str] = mapped_column(String(255), index=True)
    markdown_paths: Mapped[list] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    checkpoint: Mapped[str | None] = mapped_column(Text)
    processed: Mapped[int] = mapped_column(Integer, default=0)
    changed: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text)
    gaps: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


def database(url: str):
    return create_engine(url, pool_pre_ping=True)


def sessions(engine):
    return sessionmaker(engine, expire_on_commit=False)
