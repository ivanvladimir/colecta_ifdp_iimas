"""project member consent: when a recorder confirmed age and agreed to take part

Revision ID: b8d2e4f6a1c3
Revises: a3f1c8e2b7d4
Create Date: 2026-12-06 18:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b8d2e4f6a1c3"
down_revision: Union[str, Sequence[str], None] = "a3f1c8e2b7d4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "project_members",
        sa.Column("consented_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("project_members") as batch_op:
        batch_op.drop_column("consented_at")
