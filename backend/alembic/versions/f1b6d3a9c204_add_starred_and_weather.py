"""add starred_activities and activity_weather; stop writing to garmin.db

garmin.db belongs to garmin-givemydata. Stars move here from the `starred`
column the app had added to its activity table (dropped after copying), and
weather comes from Open-Meteo into activity_weather (backfill_weather.py)
instead of overwriting Garmin's airport-station readings.

Revision ID: f1b6d3a9c204
Revises: e3a7c9b1f528
Create Date: 2026-11-22 14:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'f1b6d3a9c204'
down_revision: Union[str, None] = 'e3a7c9b1f528'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'starred_activities',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('user_id', sa.String(), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('activity_id', sa.BigInteger(), nullable=False),
        sa.Column('starred_at', sa.DateTime(), server_default=sa.func.now()),
        sa.UniqueConstraint('user_id', 'activity_id'),
    )
    op.create_index('ix_starred_activities_user_id', 'starred_activities', ['user_id'])

    op.create_table(
        'activity_weather',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('user_id', sa.String(), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('activity_id', sa.BigInteger(), nullable=False),
        sa.Column('temperature_c', sa.Float()),
        sa.Column('apparent_temperature_c', sa.Float()),
        sa.Column('humidity_pct', sa.Float()),
        sa.Column('wind_speed_kmh', sa.Float()),
        sa.Column('wind_direction_deg', sa.Integer()),
        sa.Column('precipitation_mm', sa.Float()),
        sa.Column('weather_code', sa.Integer()),
        sa.Column('conditions', sa.String()),
        sa.Column('observed_at', sa.DateTime()),
        sa.Column('source', sa.String(), nullable=False),
        sa.Column('fetched_at', sa.DateTime(), server_default=sa.func.now()),
        sa.UniqueConstraint('user_id', 'activity_id'),
    )
    op.create_index('ix_activity_weather_user_id', 'activity_weather', ['user_id'])

    from paths import garmin_db_for
    from starred import drop_starred_column, stars_in_garmin_db

    conn = op.get_bind()
    insert = sa.text("INSERT OR IGNORE INTO starred_activities (user_id, activity_id) VALUES (:u, :a)")
    copied = []
    for user_id, email in conn.execute(sa.text("SELECT id, email FROM users")).fetchall():
        if not email:
            continue
        ids = stars_in_garmin_db(garmin_db_for(email))
        if ids is None:
            continue
        for activity_id in ids:
            conn.execute(insert, {'u': user_id, 'a': activity_id})
        copied.append(garmin_db_for(email))
    # Every user's stars are copied before any garmin.db loses its column
    for path in copied:
        drop_starred_column(path)


def downgrade() -> None:
    # Stars aren't put back into garmin.db
    op.drop_index('ix_activity_weather_user_id', table_name='activity_weather')
    op.drop_table('activity_weather')
    op.drop_index('ix_starred_activities_user_id', table_name='starred_activities')
    op.drop_table('starred_activities')
