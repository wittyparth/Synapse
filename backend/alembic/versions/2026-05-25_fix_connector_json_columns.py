"""fix_connector_json_columns

Revision ID: 85927d1a2c79
Revises: 680471b20b48
Create Date: 2026-05-25 18:34:20.801532

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "85927d1a2c79"
down_revision: str | None = "680471b20b48"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column(
        "connector_runs",
        "details",
        existing_type=sa.TEXT(),
        type_=sa.JSON(),
        existing_nullable=True,
        postgresql_using="details::json",
    )
    op.alter_column(
        "connectors",
        "config",
        existing_type=sa.TEXT(),
        type_=sa.JSON(),
        existing_nullable=True,
        postgresql_using="config::json",
    )
    op.alter_column(
        "unified_documents",
        "vector_document_ids",
        existing_type=sa.TEXT(),
        type_=sa.JSON(),
        existing_nullable=True,
        postgresql_using="vector_document_ids::json",
    )


def downgrade() -> None:
    op.alter_column(
        "unified_documents",
        "vector_document_ids",
        existing_type=sa.JSON(),
        type_=sa.TEXT(),
        existing_nullable=True,
        postgresql_using="vector_document_ids::text",
    )
    op.alter_column(
        "connectors",
        "config",
        existing_type=sa.JSON(),
        type_=sa.TEXT(),
        existing_nullable=True,
        postgresql_using="config::text",
    )
    op.alter_column(
        "connector_runs",
        "details",
        existing_type=sa.JSON(),
        type_=sa.TEXT(),
        existing_nullable=True,
        postgresql_using="details::text",
    )
