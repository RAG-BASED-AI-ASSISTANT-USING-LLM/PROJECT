"""add_quiz_type_to_quizzes

Revision ID: e2311b439f01
Revises: d113e0f3c90c
Create Date: 2026-10-03 17:25:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e2311b439f01'
down_revision: Union[str, None] = 'd113e0f3c90c'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'quizzes',
        sa.Column('quiz_type', sa.String(length=50), nullable=False, server_default='KNOWLEDGE_CHECK')
    )
    op.create_index(op.f('ix_quizzes_quiz_type'), 'quizzes', ['quiz_type'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_quizzes_quiz_type'), table_name='quizzes')
    op.drop_column('quizzes', 'quiz_type')
