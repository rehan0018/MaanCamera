"""Configure statement_timeout, idle_in_transaction_session_timeout, and lock_timeout on app role.

Revision ID: 20261229_0007
Revises: 20261225_0006
Create Date: 2026-12-29 12:10:00+00:00
"""

from collections.abc import Sequence

from alembic import op
from app.core.config import settings

revision: str = "20261229_0007"
down_revision: str | None = "20261225_0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    app_role = settings.APP_DB_USER.replace('"', '""')
    op.execute(f"ALTER ROLE \"{app_role}\" SET statement_timeout = '10s'")
    op.execute(f"ALTER ROLE \"{app_role}\" SET idle_in_transaction_session_timeout = '15s'")
    op.execute(f"ALTER ROLE \"{app_role}\" SET lock_timeout = '5s'")


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    app_role = settings.APP_DB_USER.replace('"', '""')
    op.execute(f'ALTER ROLE "{app_role}" RESET lock_timeout')
    op.execute(f'ALTER ROLE "{app_role}" RESET idle_in_transaction_session_timeout')
    op.execute(f'ALTER ROLE "{app_role}" RESET statement_timeout')
