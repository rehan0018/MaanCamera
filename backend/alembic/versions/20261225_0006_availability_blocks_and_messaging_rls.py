"""Add availability_blocks, busy-dates calendar helper, and messaging FORCE RLS policies.

Revision ID: 20261225_0006
Revises: 20261216_0005
Create Date: 2026-12-25 14:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op
from app.core.config import settings

revision: str = "20261225_0006"
down_revision: str | None = "20261216_0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "availability_blocks",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("professional_id", sa.UUID(), nullable=False),
        sa.Column("blocked_date", sa.Date(), nullable=False),
        sa.Column("reason", sa.String(length=200), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["professional_id"],
            ["professional_profiles.id"],
            name=op.f("fk_availability_blocks_professional_id_professional_profiles"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_availability_blocks")),
        sa.UniqueConstraint(
            "professional_id",
            "blocked_date",
            name="uq_availability_blocks_pro_date",
        ),
    )
    op.create_index(
        op.f("ix_availability_blocks_professional_id"),
        "availability_blocks",
        ["professional_id"],
        unique=False,
    )

    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    app_role = settings.APP_DB_USER.replace('"', '""')
    op.execute(f'GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE availability_blocks TO "{app_role}"')

    # Update busy-professionals search helper to respect explicit availability_blocks too.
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
              AND b.booking_status IN ('confirmed', 'in_progress')
            UNION
            SELECT DISTINCT ab.professional_id
            FROM public.availability_blocks ab
            WHERE ab.blocked_date = target_date;
        $$
        """
    )
    op.execute("REVOKE ALL ON FUNCTION public.get_busy_professional_ids(DATE) FROM PUBLIC")
    op.execute(f'GRANT EXECUTE ON FUNCTION public.get_busy_professional_ids(DATE) TO "{app_role}"')

    # Public availability helper exposing booked + explicitly blocked dates (without PII).
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.get_professional_busy_dates(pro_id UUID)
        RETURNS TABLE(busy_date DATE)
        LANGUAGE sql
        STABLE
        SECURITY DEFINER
        SET search_path = public, pg_temp
        SET app.current_user_role = 'system'
        AS $$
            SELECT DISTINCT d.busy_date
            FROM (
                SELECT b.shoot_date AS busy_date
                FROM public.bookings b
                WHERE b.professional_id = pro_id
                  AND b.booking_status IN ('confirmed', 'in_progress')
                UNION
                SELECT ab.blocked_date AS busy_date
                FROM public.availability_blocks ab
                WHERE ab.professional_id = pro_id
            ) d;
        $$
        """
    )
    op.execute("REVOKE ALL ON FUNCTION public.get_professional_busy_dates(UUID) FROM PUBLIC")
    op.execute(f'GRANT EXECUTE ON FUNCTION public.get_professional_busy_dates(UUID) TO "{app_role}"')

    # Non-recursive SECURITY DEFINER helpers for messaging RLS.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.is_conversation_participant(
            target_conversation_id UUID,
            caller_user_id TEXT
        )
        RETURNS BOOLEAN
        LANGUAGE sql
        STABLE
        SECURITY DEFINER
        SET search_path = public, pg_temp
        SET app.current_user_role = 'system'
        AS $$
            SELECT caller_user_id IS NOT NULL
               AND caller_user_id <> ''
               AND EXISTS (
                   SELECT 1
                   FROM public.conversation_participants cp
                   WHERE cp.conversation_id = target_conversation_id
                     AND cp.user_id::text = caller_user_id
               );
        $$
        """
    )
    op.execute("REVOKE ALL ON FUNCTION public.is_conversation_participant(UUID, TEXT) FROM PUBLIC")
    op.execute(
        f'GRANT EXECUTE ON FUNCTION public.is_conversation_participant(UUID, TEXT) TO "{app_role}"'
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.can_manage_conversation_parent(
            target_conversation_id UUID,
            caller_user_id TEXT
        )
        RETURNS BOOLEAN
        LANGUAGE sql
        STABLE
        SECURITY DEFINER
        SET search_path = public, pg_temp
        SET app.current_user_role = 'system'
        AS $$
            SELECT caller_user_id IS NOT NULL
               AND caller_user_id <> ''
               AND EXISTS (
                   SELECT 1
                   FROM public.conversations c
                   WHERE c.id = target_conversation_id
                     AND (
                         (
                             c.booking_id IS NOT NULL
                             AND EXISTS (
                                 SELECT 1
                                 FROM public.bookings b
                                 LEFT JOIN public.professional_profiles pp ON pp.id = b.professional_id
                                 WHERE b.id = c.booking_id
                                   AND (
                                       b.customer_id::text = caller_user_id
                                       OR pp.owner_user_id::text = caller_user_id
                                   )
                             )
                         )
                         OR (
                             c.enquiry_id IS NOT NULL
                             AND EXISTS (
                                 SELECT 1
                                 FROM public.enquiries e
                                 WHERE e.id = c.enquiry_id
                                   AND (
                                       e.customer_id::text = caller_user_id
                                       OR EXISTS (
                                           SELECT 1
                                           FROM public.enquiry_recipients er
                                           JOIN public.professional_profiles pp ON pp.id = er.professional_id
                                           WHERE er.enquiry_id = e.id
                                             AND pp.owner_user_id::text = caller_user_id
                                       )
                                   )
                             )
                         )
                     )
               );
        $$
        """
    )
    op.execute("REVOKE ALL ON FUNCTION public.can_manage_conversation_parent(UUID, TEXT) FROM PUBLIC")
    op.execute(
        f'GRANT EXECUTE ON FUNCTION public.can_manage_conversation_parent(UUID, TEXT) TO "{app_role}"'
    )

    # Enable fail-closed FORCE ROW LEVEL SECURITY on availability_blocks + messaging tables.
    op.execute("ALTER TABLE availability_blocks ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE availability_blocks FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY availability_blocks_public_select ON availability_blocks
        FOR SELECT
        USING (true)
        """
    )
    op.execute(
        """
        CREATE POLICY availability_blocks_owner_insert ON availability_blocks
        FOR INSERT
        WITH CHECK (
            current_setting('app.current_user_role', true) IN ('admin', 'system')
            OR professional_id IN (
                SELECT pp.id FROM professional_profiles pp
                WHERE pp.owner_user_id::text = NULLIF(current_setting('app.current_user_id', true), '')
            )
        )
        """
    )
    op.execute(
        """
        CREATE POLICY availability_blocks_owner_update ON availability_blocks
        FOR UPDATE
        USING (
            current_setting('app.current_user_role', true) IN ('admin', 'system')
            OR professional_id IN (
                SELECT pp.id FROM professional_profiles pp
                WHERE pp.owner_user_id::text = NULLIF(current_setting('app.current_user_id', true), '')
            )
        )
        WITH CHECK (
            current_setting('app.current_user_role', true) IN ('admin', 'system')
            OR professional_id IN (
                SELECT pp.id FROM professional_profiles pp
                WHERE pp.owner_user_id::text = NULLIF(current_setting('app.current_user_id', true), '')
            )
        )
        """
    )
    op.execute(
        """
        CREATE POLICY availability_blocks_owner_delete ON availability_blocks
        FOR DELETE
        USING (
            current_setting('app.current_user_role', true) IN ('admin', 'system')
            OR professional_id IN (
                SELECT pp.id FROM professional_profiles pp
                WHERE pp.owner_user_id::text = NULLIF(current_setting('app.current_user_id', true), '')
            )
        )
        """
    )

    op.execute("ALTER TABLE conversations ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE conversations FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY conversations_participant_isolation ON conversations
        USING (
            current_setting('app.current_user_role', true) IN ('admin', 'system')
            OR public.is_conversation_participant(
                id,
                NULLIF(current_setting('app.current_user_id', true), '')
            )
            OR (
                booking_id IS NOT NULL
                AND EXISTS (
                    SELECT 1 FROM bookings b
                    LEFT JOIN professional_profiles pp ON pp.id = b.professional_id
                    WHERE b.id = conversations.booking_id
                      AND (
                          b.customer_id::text = NULLIF(current_setting('app.current_user_id', true), '')
                          OR pp.owner_user_id::text = NULLIF(current_setting('app.current_user_id', true), '')
                      )
                )
            )
            OR (
                enquiry_id IS NOT NULL
                AND EXISTS (
                    SELECT 1 FROM enquiries e
                    WHERE e.id = conversations.enquiry_id
                      AND (
                          e.customer_id::text = NULLIF(current_setting('app.current_user_id', true), '')
                          OR EXISTS (
                              SELECT 1 FROM enquiry_recipients er
                              JOIN professional_profiles pp ON pp.id = er.professional_id
                              WHERE er.enquiry_id = e.id
                                AND pp.owner_user_id::text = NULLIF(current_setting('app.current_user_id', true), '')
                          )
                      )
                )
            )
        )
        WITH CHECK (
            current_setting('app.current_user_role', true) IN ('admin', 'system')
            OR (
                booking_id IS NOT NULL
                AND EXISTS (
                    SELECT 1 FROM bookings b
                    LEFT JOIN professional_profiles pp ON pp.id = b.professional_id
                    WHERE b.id = conversations.booking_id
                      AND (
                          b.customer_id::text = NULLIF(current_setting('app.current_user_id', true), '')
                          OR pp.owner_user_id::text = NULLIF(current_setting('app.current_user_id', true), '')
                      )
                )
            )
            OR (
                enquiry_id IS NOT NULL
                AND EXISTS (
                    SELECT 1 FROM enquiries e
                    WHERE e.id = conversations.enquiry_id
                      AND (
                          e.customer_id::text = NULLIF(current_setting('app.current_user_id', true), '')
                          OR EXISTS (
                              SELECT 1 FROM enquiry_recipients er
                              JOIN professional_profiles pp ON pp.id = er.professional_id
                              WHERE er.enquiry_id = e.id
                                AND pp.owner_user_id::text = NULLIF(current_setting('app.current_user_id', true), '')
                          )
                      )
                )
            )
        )
        """
    )

    op.execute("ALTER TABLE conversation_participants ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE conversation_participants FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY conversation_participants_isolation ON conversation_participants
        USING (
            current_setting('app.current_user_role', true) IN ('admin', 'system')
            OR user_id::text = NULLIF(current_setting('app.current_user_id', true), '')
            OR public.is_conversation_participant(
                conversation_id,
                NULLIF(current_setting('app.current_user_id', true), '')
            )
        )
        WITH CHECK (
            current_setting('app.current_user_role', true) IN ('admin', 'system')
            OR public.can_manage_conversation_parent(
                conversation_id,
                NULLIF(current_setting('app.current_user_id', true), '')
            )
        )
        """
    )

    op.execute("ALTER TABLE messages ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE messages FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY messages_select_participant ON messages
        FOR SELECT
        USING (
            current_setting('app.current_user_role', true) IN ('admin', 'system')
            OR public.is_conversation_participant(
                conversation_id,
                NULLIF(current_setting('app.current_user_id', true), '')
            )
        )
        """
    )
    op.execute(
        """
        CREATE POLICY messages_insert_sender ON messages
        FOR INSERT
        WITH CHECK (
            current_setting('app.current_user_role', true) IN ('admin', 'system')
            OR (
                sender_id::text = NULLIF(current_setting('app.current_user_id', true), '')
                AND public.is_conversation_participant(
                    conversation_id,
                    NULLIF(current_setting('app.current_user_id', true), '')
                )
            )
        )
        """
    )
    op.execute(
        """
        CREATE POLICY messages_update_participant ON messages
        FOR UPDATE
        USING (
            current_setting('app.current_user_role', true) IN ('admin', 'system')
            OR public.is_conversation_participant(
                conversation_id,
                NULLIF(current_setting('app.current_user_id', true), '')
            )
        )
        WITH CHECK (
            current_setting('app.current_user_role', true) IN ('admin', 'system')
            OR public.is_conversation_participant(
                conversation_id,
                NULLIF(current_setting('app.current_user_id', true), '')
            )
        )
        """
    )
    op.execute(
        """
        CREATE POLICY messages_delete_admin ON messages
        FOR DELETE
        USING (
            current_setting('app.current_user_role', true) IN ('admin', 'system')
        )
        """
    )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("DROP POLICY IF EXISTS messages_delete_admin ON messages")
        op.execute("DROP POLICY IF EXISTS messages_update_participant ON messages")
        op.execute("DROP POLICY IF EXISTS messages_insert_sender ON messages")
        op.execute("DROP POLICY IF EXISTS messages_select_participant ON messages")
        op.execute("ALTER TABLE messages NO FORCE ROW LEVEL SECURITY")
        op.execute("ALTER TABLE messages DISABLE ROW LEVEL SECURITY")

        op.execute(
            "DROP POLICY IF EXISTS conversation_participants_isolation ON conversation_participants"
        )
        op.execute("ALTER TABLE conversation_participants NO FORCE ROW LEVEL SECURITY")
        op.execute("ALTER TABLE conversation_participants DISABLE ROW LEVEL SECURITY")

        op.execute("DROP POLICY IF EXISTS conversations_participant_isolation ON conversations")
        op.execute("ALTER TABLE conversations NO FORCE ROW LEVEL SECURITY")
        op.execute("ALTER TABLE conversations DISABLE ROW LEVEL SECURITY")

        op.execute("DROP POLICY IF EXISTS availability_blocks_owner_delete ON availability_blocks")
        op.execute("DROP POLICY IF EXISTS availability_blocks_owner_update ON availability_blocks")
        op.execute("DROP POLICY IF EXISTS availability_blocks_owner_insert ON availability_blocks")
        op.execute("DROP POLICY IF EXISTS availability_blocks_public_select ON availability_blocks")
        op.execute("ALTER TABLE availability_blocks NO FORCE ROW LEVEL SECURITY")
        op.execute("ALTER TABLE availability_blocks DISABLE ROW LEVEL SECURITY")

        op.execute("DROP FUNCTION IF EXISTS public.can_manage_conversation_parent(UUID, TEXT)")
        op.execute("DROP FUNCTION IF EXISTS public.is_conversation_participant(UUID, TEXT)")
        op.execute("DROP FUNCTION IF EXISTS public.get_professional_busy_dates(UUID)")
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

    op.drop_index(op.f("ix_availability_blocks_professional_id"), table_name="availability_blocks")
    op.drop_table("availability_blocks")
