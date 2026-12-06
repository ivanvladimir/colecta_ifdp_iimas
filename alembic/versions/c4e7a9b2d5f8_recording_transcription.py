"""recording transcription: the recorder's corrected version of the prompt

Revision ID: c4e7a9b2d5f8
Revises: b8d2e4f6a1c3
Create Date: 2026-12-06 19:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c4e7a9b2d5f8"
down_revision: Union[str, Sequence[str], None] = "b8d2e4f6a1c3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("recordings", sa.Column("transcription", sa.Text(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("recordings") as batch_op:
        batch_op.drop_column("transcription")
