"""Add store_product_id to operation_lines."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'd24f7d485d7e'
down_revision: str | Sequence[str] | None = 'c9aae907202f'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema using batch mode for SQLite."""
    with op.batch_alter_table('operation_lines') as batch_op:
        batch_op.add_column(
            sa.Column('store_product_id', sa.Integer(), nullable=False, server_default='0')
        )
        batch_op.create_foreign_key(
            'fk_operation_lines_store_product_id',
            'store_products',
            ['store_product_id'],
            ['id'],
            ondelete='CASCADE',
        )


def downgrade() -> None:
    """Downgrade schema using batch mode for SQLite."""
    with op.batch_alter_table('operation_lines') as batch_op:
        batch_op.drop_constraint('fk_operation_lines_store_product_id', type_='foreignkey')
        batch_op.drop_column('store_product_id')
