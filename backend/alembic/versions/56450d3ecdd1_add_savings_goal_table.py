"""add savings_goal table

Revision ID: 56450d3ecdd1
Revises: 06b3f357d53a
Create Date: 2026-12-28 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel


# revision identifiers, used by Alembic.
revision: str = '56450d3ecdd1'
down_revision: Union[str, Sequence[str], None] = '06b3f357d53a'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('savings_goal',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('recommendation_key', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
    sa.Column('status', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
    sa.Column('baseline_monthly_cents', sa.Integer(), nullable=True),
    sa.Column('target_monthly_cents', sa.Integer(), nullable=True),
    sa.Column('snapshot', sa.LargeBinary(), nullable=True),
    sa.Column('responded_at', sa.DateTime(), nullable=False),
    sa.Column('closed_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['user_id'], ['app_user.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('savings_goal', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_savings_goal_user_id'), ['user_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_savings_goal_recommendation_key'), ['recommendation_key'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table('savings_goal', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_savings_goal_recommendation_key'))
        batch_op.drop_index(batch_op.f('ix_savings_goal_user_id'))

    op.drop_table('savings_goal')
