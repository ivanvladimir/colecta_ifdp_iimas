"""drop tier: unused leftover from the template project

Revision ID: 7c2e9a41d5b3
Revises: 016cf8038a86
Create Date: 2026-12-06 12:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "7c2e9a41d5b3"
down_revision: Union[str, Sequence[str], None] = "016cf8038a86"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # SQLite can't drop a column with a foreign key in place: batch mode
    # rebuilds the table from reflection. Override two reflected columns:
    # tier_id without its unnamed FK, and uuid, which SQLite reflects as
    # NUMERIC (that affinity would turn an all-digit uuid into a number).
    with op.batch_alter_table(
        "users",
        reflect_args=[
            sa.Column("tier_id", sa.Integer()),
            sa.Column("uuid", postgresql.UUID(as_uuid=True), nullable=False),
        ],
    ) as batch_op:
        batch_op.drop_index(batch_op.f("ix_users_tier_id"))
        batch_op.drop_column("tier_id")
    op.drop_table("tier")


def downgrade() -> None:
    """Downgrade schema."""
    op.create_table(
        "tier",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("id"),
        sa.UniqueConstraint("name"),
    )
    with op.batch_alter_table("users") as batch_op:
        batch_op.add_column(sa.Column("tier_id", sa.Integer(), nullable=True))
        batch_op.create_index(batch_op.f("ix_users_tier_id"), ["tier_id"])
        batch_op.create_foreign_key("fk_users_tier_id", "tier", ["tier_id"], ["id"])
