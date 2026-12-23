"""add users.is_admin

Admins see every user's AI usage in Settings. Nobody is an admin until
granted with `python set_admin.py <email>`.

Revision ID: e3a7c9b1f528
Revises: d8e1f4a2b739
Create Date: 2026-11-22 11:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'e3a7c9b1f528'
down_revision: Union[str, None] = 'd8e1f4a2b739'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('users') as batch:
        batch.add_column(sa.Column('is_admin', sa.Boolean(), nullable=False, server_default='0'))


def downgrade() -> None:
    with op.batch_alter_table('users') as batch:
        batch.drop_column('is_admin')
