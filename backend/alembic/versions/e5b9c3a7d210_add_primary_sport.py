"""add athlete_profiles.primary_sport

Lets a rower see rowing first and get a rowing coach; everyone else stays a
runner by default.

Revision ID: e5b9c3a7d210
Revises: d4a7e2c1b958
Create Date: 2026-10-05 21:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'e5b9c3a7d210'
down_revision: Union[str, None] = 'd4a7e2c1b958'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('athlete_profiles', sa.Column('primary_sport', sa.String(), nullable=False,
                                                server_default='running'))


def downgrade() -> None:
    with op.batch_alter_table('athlete_profiles') as batch:
        batch.drop_column('primary_sport')
