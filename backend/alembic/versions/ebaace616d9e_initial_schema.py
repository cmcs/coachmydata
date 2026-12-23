"""initial schema

Revision ID: ebaace616d9e
Revises:
Create Date: 2026-09-01 22:03:34.978773

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'ebaace616d9e'
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing = set(inspector.get_table_names())

    if 'users' not in existing:
        op.create_table('users',
            sa.Column('id', sa.String(), nullable=False),
            sa.Column('email', sa.String(), nullable=False),
            sa.Column('name', sa.String(), nullable=True),
            sa.Column('created_at', sa.DateTime(), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=True),
            sa.Column('last_login', sa.DateTime(), nullable=True),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('email'),
        )

    if 'user_settings' not in existing:
        op.create_table('user_settings',
            sa.Column('user_id', sa.String(), nullable=False),
            sa.Column('garmin_email', sa.String(), nullable=False),
            sa.Column('garmin_password_encrypted', sa.String(), nullable=True),
            sa.Column('garmin_data_dir', sa.String(), nullable=False),
            sa.Column('sync_enabled', sa.Boolean(), nullable=True),
            sa.Column('sync_schedule', sa.String(), nullable=True),
            sa.Column('preferences', sa.JSON(), nullable=True),
            sa.Column('updated_at', sa.DateTime(), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=True),
            sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
            sa.PrimaryKeyConstraint('user_id'),
        )

    if 'athlete_profiles' not in existing:
        op.create_table('athlete_profiles',
            sa.Column('user_id', sa.String(), nullable=False),
            sa.Column('date_of_birth', sa.String(), nullable=True),
            sa.Column('gender', sa.String(), nullable=True),
            sa.Column('weight_kg', sa.Float(), nullable=True),
            sa.Column('height_cm', sa.Float(), nullable=True),
            sa.Column('resting_hr', sa.Integer(), nullable=True),
            sa.Column('max_hr', sa.Integer(), nullable=True),
            sa.Column('z2_hr_ceiling', sa.Integer(), nullable=True),
            sa.Column('lt_hr_low', sa.Integer(), nullable=True),
            sa.Column('lt_hr_high', sa.Integer(), nullable=True),
            sa.Column('easy_pace_low', sa.String(), nullable=True),
            sa.Column('easy_pace_high', sa.String(), nullable=True),
            sa.Column('tempo_pace_low', sa.String(), nullable=True),
            sa.Column('tempo_pace_high', sa.String(), nullable=True),
            sa.Column('interval_pace_low', sa.String(), nullable=True),
            sa.Column('interval_pace_high', sa.String(), nullable=True),
            sa.Column('race_5k_pace', sa.String(), nullable=True),
            sa.Column('max_run_days_per_week', sa.Integer(), nullable=True),
            sa.Column('preferred_long_run_day', sa.String(), server_default=sa.text("'saturday'"), nullable=True),
            sa.Column('availability_json', sa.JSON(), nullable=True),
            sa.Column('equipment_json', sa.JSON(), nullable=True),
            sa.Column('race_history_json', sa.JSON(), nullable=True),
            sa.Column('notes', sa.Text(), nullable=True),
            sa.Column('updated_at', sa.DateTime(), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=True),
            sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
            sa.PrimaryKeyConstraint('user_id'),
        )

    if 'goals' not in existing:
        op.create_table('goals',
            sa.Column('id', sa.String(), nullable=False),
            sa.Column('user_id', sa.String(), nullable=False),
            sa.Column('name', sa.String(), nullable=False),
            sa.Column('race_distance', sa.String(), nullable=False),
            sa.Column('race_date', sa.DateTime(), nullable=False),
            sa.Column('target_time_seconds', sa.Integer(), nullable=True),
            sa.Column('notes', sa.Text(), nullable=True),
            sa.Column('status', sa.String(), nullable=True),
            sa.Column('created_at', sa.DateTime(), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=True),
            sa.Column('updated_at', sa.DateTime(), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=True),
            sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
            sa.PrimaryKeyConstraint('id'),
        )

    if 'training_plans' not in existing:
        op.create_table('training_plans',
            sa.Column('id', sa.String(), nullable=False),
            sa.Column('user_id', sa.String(), nullable=False),
            sa.Column('goal_id', sa.String(), nullable=True),
            sa.Column('name', sa.String(), nullable=False),
            sa.Column('description', sa.Text(), nullable=True),
            sa.Column('race_date', sa.DateTime(), nullable=True),
            sa.Column('start_date', sa.DateTime(), nullable=True),
            sa.Column('end_date', sa.DateTime(), nullable=True),
            sa.Column('total_weeks', sa.Integer(), nullable=True),
            sa.Column('phase_type', sa.String(), nullable=True),
            sa.Column('rationale', sa.Text(), nullable=True),
            sa.Column('status', sa.String(), nullable=True),
            sa.Column('created_at', sa.DateTime(), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=True),
            sa.Column('updated_at', sa.DateTime(), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=True),
            sa.ForeignKeyConstraint(['goal_id'], ['goals.id'], ),
            sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
            sa.PrimaryKeyConstraint('id'),
        )

    if 'training_workouts' not in existing:
        op.create_table('training_workouts',
            sa.Column('id', sa.String(), nullable=False),
            sa.Column('plan_id', sa.String(), nullable=False),
            sa.Column('week_number', sa.Integer(), nullable=False),
            sa.Column('day_of_week', sa.Integer(), nullable=False),
            sa.Column('workout_type', sa.String(), nullable=False),
            sa.Column('description', sa.String(), nullable=False),
            sa.Column('distance_km', sa.Float(), nullable=True),
            sa.Column('target_pace', sa.String(), nullable=True),
            sa.Column('intervals', sa.JSON(), nullable=True),
            sa.Column('notes', sa.Text(), nullable=True),
            sa.Column('completed', sa.Boolean(), nullable=True),
            sa.Column('completed_at', sa.DateTime(), nullable=True),
            sa.Column('actual_activity_id', sa.String(), nullable=True),
            sa.Column('workout_feedback', sa.Text(), nullable=True),
            sa.ForeignKeyConstraint(['plan_id'], ['training_plans.id'], ),
            sa.PrimaryKeyConstraint('id'),
        )

    if 'conversations' not in existing:
        op.create_table('conversations',
            sa.Column('id', sa.String(), nullable=False),
            sa.Column('user_id', sa.String(), nullable=False),
            sa.Column('title', sa.String(), nullable=True),
            sa.Column('started_at', sa.DateTime(), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=True),
            sa.Column('last_message_at', sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
            sa.PrimaryKeyConstraint('id'),
        )

    if 'messages' not in existing:
        op.create_table('messages',
            sa.Column('id', sa.String(), nullable=False),
            sa.Column('conversation_id', sa.String(), nullable=False),
            sa.Column('user_id', sa.String(), nullable=False),
            sa.Column('role', sa.String(), nullable=False),
            sa.Column('content', sa.Text(), nullable=False),
            sa.Column('meta', sa.JSON(), nullable=True),
            sa.Column('timestamp', sa.DateTime(), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=True),
            sa.ForeignKeyConstraint(['conversation_id'], ['conversations.id'], ),
            sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
            sa.PrimaryKeyConstraint('id'),
        )

    if 'personal_records' not in existing:
        op.create_table('personal_records',
            sa.Column('id', sa.String(), nullable=False),
            sa.Column('user_id', sa.String(), nullable=False),
            sa.Column('distance_name', sa.String(), nullable=False),
            sa.Column('distance_meters', sa.Integer(), nullable=False),
            sa.Column('time_seconds', sa.Integer(), nullable=False),
            sa.Column('pace_per_km', sa.String(), nullable=True),
            sa.Column('activity_id', sa.String(), nullable=True),
            sa.Column('activity_date', sa.DateTime(), nullable=True),
            sa.Column('updated_at', sa.DateTime(), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=True),
            sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
            sa.PrimaryKeyConstraint('id'),
        )

    if 'sync_jobs' not in existing:
        op.create_table('sync_jobs',
            sa.Column('id', sa.String(), nullable=False),
            sa.Column('user_id', sa.String(), nullable=False),
            sa.Column('status', sa.String(), nullable=False),
            sa.Column('started_at', sa.DateTime(), nullable=True),
            sa.Column('completed_at', sa.DateTime(), nullable=True),
            sa.Column('error_message', sa.Text(), nullable=True),
            sa.Column('records_synced', sa.Integer(), nullable=True),
            sa.Column('progress', sa.Integer(), nullable=True),
            sa.Column('progress_message', sa.String(), nullable=True),
            sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
            sa.PrimaryKeyConstraint('id'),
        )

    if 'webauthn_credentials' not in existing:
        op.create_table('webauthn_credentials',
            sa.Column('id', sa.String(), nullable=False),
            sa.Column('user_id', sa.String(), nullable=False),
            sa.Column('credential_id', sa.Text(), nullable=False),
            sa.Column('public_key', sa.Text(), nullable=False),
            sa.Column('sign_count', sa.Integer(), nullable=True),
            sa.Column('created_at', sa.DateTime(), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=True),
            sa.Column('last_used_at', sa.DateTime(), nullable=True),
            sa.Column('device_name', sa.String(), nullable=True),
            sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('credential_id'),
        )


def downgrade() -> None:
    op.drop_table('webauthn_credentials')
    op.drop_table('sync_jobs')
    op.drop_table('personal_records')
    op.drop_table('messages')
    op.drop_table('conversations')
    op.drop_table('training_workouts')
    op.drop_table('training_plans')
    op.drop_table('goals')
    op.drop_table('athlete_profiles')
    op.drop_table('user_settings')
    op.drop_table('users')
