"""project contact: how recorders reach the project's coordinator

Revision ID: d5f8b3c6e9a1
Revises: c4e7a9b2d5f8
Create Date: 2026-12-06 22:30:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d5f8b3c6e9a1"
down_revision: Union[str, Sequence[str], None] = "c4e7a9b2d5f8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("projects", sa.Column("contact", sa.String(length=200), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("projects") as batch_op:
        batch_op.drop_column("contact")
