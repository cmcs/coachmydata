"""add invites

Settings → Users: Google sign-in creates an account only for an invited email.
Existing accounts sign in as before.

Revision ID: b4e8f1a6c392
Revises: a7d2c9e4b186
Create Date: 2026-12-15 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'b4e8f1a6c392'
down_revision: Union[str, None] = 'a7d2c9e4b186'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'invites',
        sa.Column('email', sa.String(), primary_key=True),
        sa.Column('invited_by', sa.String(), sa.ForeignKey('users.id')),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table('invites')
