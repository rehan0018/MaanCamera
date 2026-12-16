"""Add SECURITY DEFINER availability helper function for RLS-safe search shoot_date filtering.

Revision ID: 20261201_0004
Revises: 20261127_0003
Create Date: 2026-12-01 18:35:00+00:00
"""

from collections.abc import Sequence

from alembic import op
from app.core.config import settings

revision: str = "20261201_0004"
down_revision: str | None = "20261127_0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    app_role = settings.APP_DB_USER.replace('"', '""')
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.get_busy_professional_ids(target_date DATE)
        RETURNS TABLE(professional_id UUID)
        LANGUAGE sql
        STABLE
        SECURITY DEFINER
        SET search_path = public, pg_temp
        SET app.current_user_role = 'system'
        AS $$
            SELECT DISTINCT b.professional_id
            FROM public.bookings b
            WHERE b.shoot_date = target_date
              AND b.booking_status IN ('confirmed', 'in_progress');
        $$
        """
    )
    op.execute("REVOKE ALL ON FUNCTION public.get_busy_professional_ids(DATE) FROM PUBLIC")
    op.execute(f'GRANT EXECUTE ON FUNCTION public.get_busy_professional_ids(DATE) TO "{app_role}"')


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    op.execute("DROP FUNCTION IF EXISTS public.get_busy_professional_ids(DATE)")
