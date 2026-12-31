"""Trigram indexes on lower(...) so the keyword search's lower(col) LIKE '%x%' can use an index.

The earlier indexes (migration 0001) cover the raw columns, but search queries lower(column),
so the planner could not use them.

Revision ID: 20261230_0008
Revises: 20261229_0007
Create Date: 2026-12-30 05:00:00+00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "20261230_0008"
down_revision: str | None = "20261229_0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_INDEXES: tuple[tuple[str, str, str], ...] = (
    ("ix_professional_profiles_display_name_lower_trgm", "professional_profiles", "display_name"),
    ("ix_professional_profiles_headline_lower_trgm", "professional_profiles", "headline"),
    ("ix_professional_profiles_biography_lower_trgm", "professional_profiles", "biography"),
    ("ix_projects_title_lower_trgm", "projects", "title"),
    ("ix_projects_style_lower_trgm", "projects", "style"),
)


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    op.execute('CREATE EXTENSION IF NOT EXISTS "pg_trgm"')
    # CONCURRENTLY avoids blocking writes while the index builds; it must run outside a transaction.
    with op.get_context().autocommit_block():
        for name, table, column in _INDEXES:
            op.execute(
                f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {name} "
                f"ON {table} USING gin (lower({column}) gin_trgm_ops)"
            )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    with op.get_context().autocommit_block():
        for name, _table, _column in _INDEXES:
            op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {name}")
