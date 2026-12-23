"""add food_entries, food_favourites and nutrition_targets

Food logged in the app, saved meals and supplements for one-tap logging, and
the athlete's daily intake targets (append-only). food_entries uses the
column names and units of garmin.db's nutrition_food_log.

Revision ID: b3e6f9a2c517
Revises: a9d3f1c7b246
Create Date: 2026-11-01 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'b3e6f9a2c517'
down_revision: Union[str, None] = 'a9d3f1c7b246'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'food_entries',
        sa.Column('id', sa.String(), primary_key=True),
        sa.Column('user_id', sa.String(), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('calendar_date', sa.String(), nullable=False),
        sa.Column('logged_at', sa.DateTime(), server_default=sa.func.now()),
        sa.Column('meal_time', sa.String(), nullable=False),
        sa.Column('food_name', sa.String(), nullable=False),
        sa.Column('brand_name', sa.String(), nullable=True),
        sa.Column('serving_qty', sa.Float(), nullable=True),
        sa.Column('serving_unit', sa.String(), nullable=True),
        sa.Column('calories', sa.Float(), nullable=True),
        sa.Column('protein', sa.Float(), nullable=True),
        sa.Column('fat', sa.Float(), nullable=True),
        sa.Column('carbs', sa.Float(), nullable=True),
        sa.Column('fiber', sa.Float(), nullable=True),
        sa.Column('sugar', sa.Float(), nullable=True),
        sa.Column('saturated_fat', sa.Float(), nullable=True),
        sa.Column('sodium', sa.Float(), nullable=True),
        sa.Column('source', sa.String(), nullable=False),
        sa.Column('confidence', sa.Float(), nullable=False),
        sa.Column('group_id', sa.String(), nullable=True),
        sa.Column('favourite_id', sa.String(), nullable=True),
    )
    op.create_index('ix_food_entries_user_id', 'food_entries', ['user_id'])
    op.create_index('ix_food_entries_calendar_date', 'food_entries', ['calendar_date'])
    op.create_index('ix_food_entries_group_id', 'food_entries', ['group_id'])

    op.create_table(
        'food_favourites',
        sa.Column('id', sa.String(), primary_key=True),
        sa.Column('user_id', sa.String(), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('name', sa.String(), nullable=False),
        sa.Column('meal_time', sa.String(), nullable=True),
        sa.Column('items', sa.JSON(), nullable=False),
        sa.Column('schedule', sa.String(), nullable=True),
        sa.Column('use_count', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('last_used', sa.DateTime(), nullable=True),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now()),
    )
    op.create_index('ix_food_favourites_user_id', 'food_favourites', ['user_id'])

    op.create_table(
        'nutrition_targets',
        sa.Column('id', sa.String(), primary_key=True),
        sa.Column('user_id', sa.String(), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('effective_date', sa.String(), nullable=False),
        sa.Column('kcal_target', sa.Float(), nullable=True),
        sa.Column('protein_g', sa.Float(), nullable=True),
        sa.Column('carbs_g', sa.Float(), nullable=True),
        sa.Column('fat_g', sa.Float(), nullable=True),
        sa.Column('deficit_kcal', sa.Float(), nullable=True),
        sa.Column('goal_weight_kg', sa.Float(), nullable=True),
        sa.Column('target_rate_kg_per_week', sa.Float(), nullable=True),
        sa.Column('set_by', sa.String(), nullable=False),
        sa.Column('reason', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now()),
    )
    op.create_index('ix_nutrition_targets_user_id', 'nutrition_targets', ['user_id'])


def downgrade() -> None:
    op.drop_index('ix_nutrition_targets_user_id', 'nutrition_targets')
    op.drop_table('nutrition_targets')
    op.drop_index('ix_food_favourites_user_id', 'food_favourites')
    op.drop_table('food_favourites')
    op.drop_index('ix_food_entries_group_id', 'food_entries')
    op.drop_index('ix_food_entries_calendar_date', 'food_entries')
    op.drop_index('ix_food_entries_user_id', 'food_entries')
    op.drop_table('food_entries')
