"""create_gamification_and_badge_tables

Revision ID: a1e5c2b9f301
Revises: f341b529a102
Create Date: 2026-10-05 22:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a1e5c2b9f301'
down_revision: Union[str, None] = 'f341b529a102'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. point_transactions table
    op.create_table(
        'point_transactions',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('user_id', sa.Uuid(), nullable=False),
        sa.Column('points', sa.Integer(), nullable=False),
        sa.Column('category', sa.String(length=50), nullable=False),
        sa.Column('reference_id', sa.Uuid(), nullable=True),
        sa.Column('description', sa.String(length=255), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('user_id', 'category', 'reference_id', name='uq_point_tx_idempotency'),
    )
    op.create_index(op.f('ix_point_transactions_user_id'), 'point_transactions', ['user_id'], unique=False)
    op.create_index(op.f('ix_point_transactions_category'), 'point_transactions', ['category'], unique=False)
    op.create_index(op.f('ix_point_transactions_reference_id'), 'point_transactions', ['reference_id'], unique=False)
    op.create_index(op.f('ix_point_transactions_created_at'), 'point_transactions', ['created_at'], unique=False)
    op.create_index('ix_point_transactions_user_date', 'point_transactions', ['user_id', 'created_at'], unique=False)

    # 2. badges catalogue table
    op.create_table(
        'badges',
        sa.Column('id', sa.String(length=50), nullable=False),
        sa.Column('name', sa.String(length=100), nullable=False),
        sa.Column('description', sa.Text(), nullable=False),
        sa.Column('category', sa.String(length=50), nullable=False),
        sa.Column('rarity', sa.String(length=50), nullable=False, server_default='COMMON'),
        sa.Column('icon', sa.String(length=50), nullable=False),
        sa.Column('bonus_points', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('criteria_json', sa.JSON(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_badges_category'), 'badges', ['category'], unique=False)

    # 3. student_badges table
    op.create_table(
        'student_badges',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('user_id', sa.Uuid(), nullable=False),
        sa.Column('badge_id', sa.String(length=50), nullable=False),
        sa.Column('unlocked_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('progress_pct', sa.Float(), nullable=False, server_default='100.0'),
        sa.ForeignKeyConstraint(['badge_id'], ['badges.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('user_id', 'badge_id', name='uq_student_badge'),
    )
    op.create_index(op.f('ix_student_badges_user_id'), 'student_badges', ['user_id'], unique=False)
    op.create_index(op.f('ix_student_badges_badge_id'), 'student_badges', ['badge_id'], unique=False)
    op.create_index('ix_student_badges_user_badge', 'student_badges', ['user_id', 'badge_id'], unique=False)

    # 4. student_profiles extensions
    op.add_column('student_profiles', sa.Column('total_points', sa.Integer(), nullable=False, server_default='0'))
    op.add_column('student_profiles', sa.Column('current_streak', sa.Integer(), nullable=False, server_default='0'))
    op.add_column('student_profiles', sa.Column('last_active_date', sa.Date(), nullable=True))
    op.create_index(op.f('ix_student_profiles_total_points'), 'student_profiles', ['total_points'], unique=False)
    op.create_index('ix_student_profiles_cohort_points', 'student_profiles', ['active_semester', 'branch', 'total_points'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_student_profiles_cohort_points', table_name='student_profiles')
    op.drop_index(op.f('ix_student_profiles_total_points'), table_name='student_profiles')
    op.drop_column('student_profiles', 'last_active_date')
    op.drop_column('student_profiles', 'current_streak')
    op.drop_column('student_profiles', 'total_points')

    op.drop_index('ix_student_badges_user_badge', table_name='student_badges')
    op.drop_index(op.f('ix_student_badges_badge_id'), table_name='student_badges')
    op.drop_index(op.f('ix_student_badges_user_id'), table_name='student_badges')
    op.drop_table('student_badges')

    op.drop_index(op.f('ix_badges_category'), table_name='badges')
    op.drop_table('badges')

    op.drop_index('ix_point_transactions_user_date', table_name='point_transactions')
    op.drop_index(op.f('ix_point_transactions_created_at'), table_name='point_transactions')
    op.drop_index(op.f('ix_point_transactions_reference_id'), table_name='point_transactions')
    op.drop_index(op.f('ix_point_transactions_category'), table_name='point_transactions')
    op.drop_index(op.f('ix_point_transactions_user_id'), table_name='point_transactions')
    op.drop_table('point_transactions')
