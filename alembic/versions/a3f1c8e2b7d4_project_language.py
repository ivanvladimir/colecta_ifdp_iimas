"""project language: BCP 47 code of the texts, for the lang attribute

Revision ID: a3f1c8e2b7d4
Revises: 7c2e9a41d5b3
Create Date: 2026-12-06 13:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a3f1c8e2b7d4"
down_revision: Union[str, Sequence[str], None] = "7c2e9a41d5b3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "projects", sa.Column("language", sa.String(length=35), nullable=True)
    )


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("projects") as batch_op:
        batch_op.drop_column("language")
