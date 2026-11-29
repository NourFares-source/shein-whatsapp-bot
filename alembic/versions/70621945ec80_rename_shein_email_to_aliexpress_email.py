"""rename shein_email to aliexpress_email

Revision ID: 70621945ec80
Revises: 4ae7fea59301
Create Date: 2026-11-14 08:52:55.480342

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '70621945ec80'
down_revision: Union[str, Sequence[str], None] = '4ae7fea59301'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

def upgrade() -> None:
    """Upgrade schema by renaming shein_email to aliexpress_email."""
    op.alter_column('agents', 'shein_email', new_column_name='aliexpress_email')


def downgrade() -> None:
    """Downgrade schema by renaming aliexpress_email back to shein_email."""
    op.alter_column('agents', 'aliexpress_email', new_column_name='shein_email')