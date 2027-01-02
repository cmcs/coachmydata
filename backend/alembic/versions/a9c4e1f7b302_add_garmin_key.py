"""add garmin key

Settings → Garmin key: syncs use it first, then the browser.

Revision ID: a9c4e1f7b302
Revises: e7f3a1c5b928
Create Date: 2027-01-02 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'a9c4e1f7b302'
down_revision: Union[str, None] = 'e7f3a1c5b928'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('user_settings', sa.Column('garmin_key_encrypted', sa.String()))
    op.add_column('user_settings', sa.Column('garmin_key_refused', sa.Boolean(), nullable=False, server_default='0'))
    op.add_column('user_settings', sa.Column('browser_synced_at', sa.DateTime()))
    op.add_column('sync_jobs', sa.Column('data_ready', sa.Boolean(), nullable=False, server_default='0'))
    op.add_column('sync_jobs', sa.Column('browser_error', sa.Text()))
    # Every sync so far was the browser's
    op.execute("""UPDATE user_settings SET browser_synced_at = (
        SELECT MAX(completed_at) FROM sync_jobs
        WHERE sync_jobs.user_id = user_settings.user_id AND sync_jobs.status = 'success')""")


def downgrade() -> None:
    op.drop_column('sync_jobs', 'browser_error')
    op.drop_column('sync_jobs', 'data_ready')
    op.drop_column('user_settings', 'browser_synced_at')
    op.drop_column('user_settings', 'garmin_key_refused')
    op.drop_column('user_settings', 'garmin_key_encrypted')
