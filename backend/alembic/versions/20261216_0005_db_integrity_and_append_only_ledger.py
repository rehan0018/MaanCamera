"""Enforce append-only ledger/audit logs, gateway ID uniqueness, monetary CHECKs, and 1:1 profile ownership.

Revision ID: 20261216_0005
Revises: 20261201_0004
Create Date: 2026-12-16 12:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op
from app.core.config import settings

revision: str = "20261216_0005"
down_revision: str | None = "20261201_0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    is_postgres = bind.dialect.name == "postgresql"

    # 0. Widen users.totp_secret from VARCHAR(64) to Text for authenticated enc:v1:... payloads
    op.alter_column(
        "users",
        "totp_secret",
        existing_type=sa.String(length=64),
        type_=sa.Text(),
        existing_nullable=True,
    )

    # 1. Gateway identifier uniqueness & non-negative/positive monetary CHECK constraints
    op.create_unique_constraint(
        "uq_payments_provider_order_id",
        "payments",
        ["provider_order_id"],
    )
    op.create_unique_constraint(
        "uq_payments_provider_payment_id",
        "payments",
        ["provider_payment_id"],
    )
    op.create_check_constraint(
        "ck_payments_amount_positive",
        "payments",
        "amount_minor > 0",
    )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_payments_one_pending_per_booking "
        "ON payments (booking_id) WHERE payment_status = 'pending'"
    )

    op.create_unique_constraint(
        "uq_refunds_provider_refund_id",
        "refunds",
        ["provider_refund_id"],
    )
    op.create_check_constraint(
        "ck_refunds_amount_positive",
        "refunds",
        "amount_minor > 0",
    )

    op.create_check_constraint(
        "ck_bookings_agreed_non_negative",
        "bookings",
        "agreed_amount_minor >= 0",
    )
    op.create_check_constraint(
        "ck_bookings_paid_non_negative",
        "bookings",
        "paid_amount_minor >= 0",
    )

    # 2. Prevent duplicate professional profiles per owner user at DB level
    op.create_unique_constraint(
        "uq_professional_profiles_owner_user_id",
        "professional_profiles",
        ["owner_user_id"],
    )

    # 3. True database-enforced append-only semantics on ledger & audit logs
    if is_postgres:
        app_role = settings.APP_DB_USER.replace('"', '""')
        op.execute(f'REVOKE UPDATE, DELETE ON TABLE payment_ledger_entries FROM "{app_role}"')
        op.execute(f'REVOKE UPDATE, DELETE ON TABLE audit_logs FROM "{app_role}"')
        op.execute(
            """
            CREATE OR REPLACE FUNCTION public.prevent_append_only_mutation()
            RETURNS TRIGGER
            LANGUAGE plpgsql
            AS $$
            BEGIN
                RAISE EXCEPTION 'Table % is append-only; UPDATE and DELETE are forbidden.', TG_TABLE_NAME
                    USING ERRCODE = '42501';
                RETURN NULL;
            END;
            $$
            """
        )
        op.execute(
            """
            DROP TRIGGER IF EXISTS trg_payment_ledger_append_only ON payment_ledger_entries;
            CREATE TRIGGER trg_payment_ledger_append_only
            BEFORE UPDATE OR DELETE ON payment_ledger_entries
            FOR EACH ROW
            EXECUTE FUNCTION public.prevent_append_only_mutation();
            """
        )
        op.execute(
            """
            DROP TRIGGER IF EXISTS trg_audit_logs_append_only ON audit_logs;
            CREATE TRIGGER trg_audit_logs_append_only
            BEFORE UPDATE OR DELETE ON audit_logs
            FOR EACH ROW
            EXECUTE FUNCTION public.prevent_append_only_mutation();
            """
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        app_role = settings.APP_DB_USER.replace('"', '""')
        op.execute("DROP TRIGGER IF EXISTS trg_audit_logs_append_only ON audit_logs")
        op.execute("DROP TRIGGER IF EXISTS trg_payment_ledger_append_only ON payment_ledger_entries")
        op.execute("DROP FUNCTION IF EXISTS public.prevent_append_only_mutation()")
        op.execute(f'GRANT UPDATE, DELETE ON TABLE audit_logs TO "{app_role}"')
        op.execute(f'GRANT UPDATE, DELETE ON TABLE payment_ledger_entries TO "{app_role}"')

    op.drop_constraint("uq_professional_profiles_owner_user_id", "professional_profiles", type_="unique")
    op.drop_constraint("ck_bookings_paid_non_negative", "bookings", type_="check")
    op.drop_constraint("ck_bookings_agreed_non_negative", "bookings", type_="check")
    op.drop_constraint("ck_refunds_amount_positive", "refunds", type_="check")
    op.drop_constraint("uq_refunds_provider_refund_id", "refunds", type_="unique")
    op.execute("DROP INDEX IF EXISTS uq_payments_one_pending_per_booking")
    op.drop_constraint("ck_payments_amount_positive", "payments", type_="check")
    op.drop_constraint("uq_payments_provider_payment_id", "payments", type_="unique")
    op.drop_constraint("uq_payments_provider_order_id", "payments", type_="unique")
    op.alter_column(
        "users",
        "totp_secret",
        existing_type=sa.Text(),
        type_=sa.String(length=64),
        existing_nullable=True,
    )
