"""add_workflow_fields_and_notifications

Revision ID: 90e501ce7477
Revises: 70621945ec80
Create Date: 2026-11-24

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '90e501ce7477'
down_revision: Union[str, None] = '70621945ec80'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Add telegram_chat_id to agents
    op.add_column('agents', sa.Column('telegram_chat_id', sa.String(), nullable=True))

    # 2. Add supported_platforms to agent_rules
    op.add_column(
        'agent_rules',
        sa.Column('supported_platforms', sa.String(), server_default='shein,aliexpress', nullable=True),
    )

    # 3. Add workflow fields to orders
    op.add_column('orders', sa.Column('platform', sa.String(), server_default='shein', nullable=True))
    op.add_column('orders', sa.Column('cart_link', sa.Text(), nullable=True))
    op.add_column('orders', sa.Column('agent_notes', sa.Text(), nullable=True))
    op.add_column('orders', sa.Column('receipt_media', sa.Text(), nullable=True))

    # 4. Create agent_notifications table
    op.create_table(
        'agent_notifications',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('agent_id', sa.Integer(), nullable=False),
        sa.Column('order_id', sa.Integer(), nullable=True),
        sa.Column('event_type', sa.String(), nullable=False),
        sa.Column('message', sa.Text(), nullable=False),
        sa.Column('is_read', sa.Boolean(), server_default=sa.text('false'), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['agent_id'], ['agents.id']),
        sa.ForeignKeyConstraint(['order_id'], ['orders.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_agent_notifications_id'), 'agent_notifications', ['id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_agent_notifications_id'), table_name='agent_notifications')
    op.drop_table('agent_notifications')
    op.drop_column('orders', 'receipt_media')
    op.drop_column('orders', 'agent_notes')
    op.drop_column('orders', 'cart_link')
    op.drop_column('orders', 'platform')
    op.drop_column('agent_rules', 'supported_platforms')
    op.drop_column('agents', 'telegram_chat_id')