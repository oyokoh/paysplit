"""make legacy full name nullable

Revision ID: c364e3247b98
Revises: 5dd22de1c210
Create Date: 2026-12-11 13:32:36.841428

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c364e3247b98'
down_revision: Union[str, Sequence[str], None] = '5dd22de1c210'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
