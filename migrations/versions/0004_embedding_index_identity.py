"""Record embedding index compatibility without guessing legacy provenance."""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "embedding_index",
        sa.Column("embedding_model", sa.String(128), primary_key=True),
        sa.Column("dimensions", sa.Integer(), nullable=False),
        sa.Column("identity", sa.String(64), nullable=False),
    )


def downgrade():
    op.drop_table("embedding_index")
