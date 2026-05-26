"""add_performance_indexes

Revision ID: 5de8de2f68ff
Revises: 8690b9644fb9
Create Date: 2026-05-26 22:18:37.584895

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel


# revision identifiers, used by Alembic.
revision: str = '5de8de2f68ff'
down_revision: Union[str, None] = '8690b9644fb9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Analytics queries
    op.create_index(
        'idx_search_logs_org_date',
        'search_query_logs',
        ['organization_id', sa.text('created_at DESC')]
    )
    
    # 2. Timeline queries
    op.create_index(
        'idx_decisions_decided_at',
        'decisions',
        ['organization_id', sa.text('decided_at DESC NULLS LAST')]
    )
    
    # 3. Consolidation queries
    op.create_index(
        'idx_unified_docs_not_indexed',
        'unified_documents',
        ['organization_id', 'is_indexed'],
        postgresql_where=sa.text('is_indexed = FALSE')
    )
    
    # 4. Connector run status checks
    op.create_index(
        'idx_connector_runs_status',
        'connector_runs',
        ['connector_id', 'status', sa.text('created_at DESC')]
    )
    
    # 5. Entity alias fast lookup
    op.create_index(
        'idx_entity_aliases_normalized',
        'entity_aliases',
        ['organization_id', 'normalized_alias']
    )


def downgrade() -> None:
    op.drop_index('idx_entity_aliases_normalized', table_name='entity_aliases')
    op.drop_index('idx_connector_runs_status', table_name='connector_runs')
    op.drop_index('idx_unified_docs_not_indexed', table_name='unified_documents')
    op.drop_index('idx_decisions_decided_at', table_name='decisions')
    op.drop_index('idx_search_logs_org_date', table_name='search_query_logs')
