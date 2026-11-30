"""Add chunk embeddings table and PostgreSQL FTS index

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-30 19:15:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from cortex.storage import VectorType

# revision identifiers, used by Alembic.
revision: str = "0003"
down_revision: str | Sequence[str] | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.create_table(
        "chunk_embedding",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("chunk_id", sa.String(length=36), nullable=False),
        sa.Column("embedding_model", sa.String(length=128), nullable=False),
        sa.Column("dimensions", sa.Integer(), nullable=False),
        sa.Column("embedding", VectorType().with_variant(sa.JSON(), "sqlite"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["chunk_id"], ["chunk.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("chunk_id", "embedding_model"),
    )
    op.create_index(
        op.f("ix_chunk_embedding_chunk_id"), "chunk_embedding", ["chunk_id"], unique=False
    )
    op.create_index(
        op.f("ix_chunk_embedding_embedding_model"),
        "chunk_embedding",
        ["embedding_model"],
        unique=False,
    )
    if bind.dialect.name == "postgresql":
        op.execute(
            "CREATE INDEX IF NOT EXISTS ix_chunk_fts "
            "ON chunk USING gin (to_tsvector('english', text))"
        )


def downgrade() -> None:
    """Downgrade schema."""
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("DROP INDEX IF EXISTS ix_chunk_fts")
    op.drop_index(op.f("ix_chunk_embedding_embedding_model"), table_name="chunk_embedding")
    op.drop_index(op.f("ix_chunk_embedding_chunk_id"), table_name="chunk_embedding")
    op.drop_table("chunk_embedding")
