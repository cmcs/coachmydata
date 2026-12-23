"""replace food_favourites with a food library: foods and meals

Ingredients are recorded once (per 100 g or 100 ml, with named portions) and
meals are built from them. food_entries records which ingredient, how much
and which saved meal an entry came from; its figures are still copied in.
The nutrition data logged before this was test data, so it is cleared rather
than converted.

Revision ID: c7d2a4e8f163
Revises: b3e6f9a2c517
Create Date: 2026-11-01 14:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'c7d2a4e8f163'
down_revision: Union[str, None] = 'b3e6f9a2c517'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute('DELETE FROM food_entries')
    op.drop_index('ix_food_favourites_user_id', 'food_favourites')
    op.drop_table('food_favourites')
    with op.batch_alter_table('food_entries') as batch:
        batch.drop_column('favourite_id')
        batch.add_column(sa.Column('food_id', sa.String(), nullable=True))
        batch.add_column(sa.Column('amount', sa.Float(), nullable=True))
        batch.add_column(sa.Column('amount_unit', sa.String(), nullable=True))
        batch.add_column(sa.Column('meal_id', sa.String(), nullable=True))

    op.create_table(
        'foods',
        sa.Column('id', sa.String(), primary_key=True),
        sa.Column('user_id', sa.String(), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('name', sa.String(), nullable=False),
        sa.Column('brand', sa.String(), nullable=True),
        sa.Column('barcode', sa.String(), nullable=True),
        sa.Column('basis', sa.String(), nullable=False, server_default='g'),
        sa.Column('density', sa.Float(), nullable=True),
        sa.Column('calories', sa.Float(), nullable=False),
        sa.Column('protein', sa.Float(), nullable=True),
        sa.Column('fat', sa.Float(), nullable=True),
        sa.Column('carbs', sa.Float(), nullable=True),
        sa.Column('fiber', sa.Float(), nullable=True),
        sa.Column('sugar', sa.Float(), nullable=True),
        sa.Column('saturated_fat', sa.Float(), nullable=True),
        sa.Column('sodium', sa.Float(), nullable=True),
        sa.Column('portions', sa.JSON(), nullable=True),
        sa.Column('default_portion', sa.String(), nullable=True),
        sa.Column('source', sa.String(), nullable=False),
        sa.Column('confidence', sa.Float(), nullable=False),
        sa.Column('schedule', sa.String(), nullable=True),
        sa.Column('archived', sa.Boolean(), nullable=False, server_default='0'),
        sa.Column('use_count', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('last_used', sa.DateTime(), nullable=True),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.func.now()),
    )
    op.create_index('ix_foods_user_id', 'foods', ['user_id'])

    op.create_table(
        'meals',
        sa.Column('id', sa.String(), primary_key=True),
        sa.Column('user_id', sa.String(), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('name', sa.String(), nullable=False),
        sa.Column('meal_time', sa.String(), nullable=True),
        sa.Column('components', sa.JSON(), nullable=False),
        sa.Column('use_count', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('last_used', sa.DateTime(), nullable=True),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now()),
    )
    op.create_index('ix_meals_user_id', 'meals', ['user_id'])


def downgrade() -> None:
    op.drop_index('ix_meals_user_id', 'meals')
    op.drop_table('meals')
    op.drop_index('ix_foods_user_id', 'foods')
    op.drop_table('foods')
    with op.batch_alter_table('food_entries') as batch:
        batch.drop_column('meal_id')
        batch.drop_column('amount_unit')
        batch.drop_column('amount')
        batch.drop_column('food_id')
        batch.add_column(sa.Column('favourite_id', sa.String(), nullable=True))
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
