"""create_rag_evaluation_tables

Revision ID: f341b529a102
Revises: e2311b439f01
Create Date: 2026-10-03 21:45:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f341b529a102'
down_revision: Union[str, None] = 'e2311b439f01'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. rag_evaluations table
    op.create_table(
        'rag_evaluations',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('query', sa.Text(), nullable=False),
        sa.Column('user_id', sa.Uuid(), nullable=True),
        sa.Column('subject_id', sa.Uuid(), nullable=True),
        sa.Column('session_id', sa.Uuid(), nullable=True),
        sa.Column('chat_message_id', sa.Uuid(), nullable=True),
        sa.Column('retrieval_sufficient', sa.Boolean(), nullable=False, server_default='false'),
        sa.Column('retrieved_chunk_count', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('top_score', sa.Float(), nullable=True),
        sa.Column('average_retrieval_score', sa.Float(), nullable=True),
        sa.Column('retrieved_document_ids', sa.JSON(), nullable=True),
        sa.Column('retrieved_chunk_ids', sa.JSON(), nullable=True),
        sa.Column('retrieved_subjects', sa.JSON(), nullable=True),
        sa.Column('retrieval_latency_ms', sa.Float(), nullable=True),
        sa.Column('llm_latency_ms', sa.Float(), nullable=True),
        sa.Column('total_latency_ms', sa.Float(), nullable=True),
        sa.Column('answer_generated', sa.Boolean(), nullable=False, server_default='false'),
        sa.Column('grounding_status', sa.String(length=50), nullable=False, server_default='INSUFFICIENT_CONTEXT'),
        sa.Column('citation_count', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('metadata_json', sa.JSON(), nullable=True),
        sa.ForeignKeyConstraint(['chat_message_id'], ['chat_messages.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['session_id'], ['chat_sessions.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['subject_id'], ['subjects.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_rag_evaluations_created_at'), 'rag_evaluations', ['created_at'], unique=False)
    op.create_index(op.f('ix_rag_evaluations_grounding_status'), 'rag_evaluations', ['grounding_status'], unique=False)
    op.create_index(op.f('ix_rag_evaluations_retrieval_sufficient'), 'rag_evaluations', ['retrieval_sufficient'], unique=False)
    op.create_index(op.f('ix_rag_evaluations_session_id'), 'rag_evaluations', ['session_id'], unique=False)
    op.create_index(op.f('ix_rag_evaluations_subject_id'), 'rag_evaluations', ['subject_id'], unique=False)
    op.create_index(op.f('ix_rag_evaluations_user_id'), 'rag_evaluations', ['user_id'], unique=False)
    op.create_index(op.f('ix_rag_evaluations_chat_message_id'), 'rag_evaluations', ['chat_message_id'], unique=False)

    # 2. rag_benchmark_items table
    op.create_table(
        'rag_benchmark_items',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('question', sa.Text(), nullable=False),
        sa.Column('expected_subject_code', sa.String(length=50), nullable=True),
        sa.Column('expected_topic', sa.String(length=255), nullable=True),
        sa.Column('expected_module', sa.String(length=50), nullable=True),
        sa.Column('expected_document_ids', sa.JSON(), nullable=True),
        sa.Column('expected_chunk_ids', sa.JSON(), nullable=True),
        sa.Column('expected_answer', sa.Text(), nullable=True),
        sa.Column('category', sa.String(length=50), nullable=True, server_default='CONCEPT'),
        sa.Column('difficulty', sa.String(length=20), nullable=True, server_default='MEDIUM'),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default='true'),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('metadata_json', sa.JSON(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_rag_benchmark_items_created_at'), 'rag_benchmark_items', ['created_at'], unique=False)
    op.create_index(op.f('ix_rag_benchmark_items_expected_subject_code'), 'rag_benchmark_items', ['expected_subject_code'], unique=False)
    op.create_index(op.f('ix_rag_benchmark_items_is_active'), 'rag_benchmark_items', ['is_active'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_rag_benchmark_items_is_active'), table_name='rag_benchmark_items')
    op.drop_index(op.f('ix_rag_benchmark_items_expected_subject_code'), table_name='rag_benchmark_items')
    op.drop_index(op.f('ix_rag_benchmark_items_created_at'), table_name='rag_benchmark_items')
    op.drop_table('rag_benchmark_items')

    op.drop_index(op.f('ix_rag_evaluations_chat_message_id'), table_name='rag_evaluations')
    op.drop_index(op.f('ix_rag_evaluations_user_id'), table_name='rag_evaluations')
    op.drop_index(op.f('ix_rag_evaluations_subject_id'), table_name='rag_evaluations')
    op.drop_index(op.f('ix_rag_evaluations_session_id'), table_name='rag_evaluations')
    op.drop_index(op.f('ix_rag_evaluations_retrieval_sufficient'), table_name='rag_evaluations')
    op.drop_index(op.f('ix_rag_evaluations_grounding_status'), table_name='rag_evaluations')
    op.drop_index(op.f('ix_rag_evaluations_created_at'), table_name='rag_evaluations')
    op.drop_table('rag_evaluations')
