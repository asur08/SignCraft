"""Payment corrections, refunds and receipts, edit history, frozen bills, chats that need a person, instant prices"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0006'
down_revision = '0005'

COLUMNS = (
    ("payments", sa.Column("request_key", sa.String(64), nullable=True)),
    ("payments", sa.Column("note", sa.Text(), server_default="", nullable=False)),
    ("payments", sa.Column("recorded_by", sa.String(120), server_default="", nullable=False)),
    ("payments", sa.Column("voided_at", sa.DateTime(timezone=True), nullable=True)),
    ("payments", sa.Column("voided_by", sa.String(120), server_default="", nullable=False)),
    ("payments", sa.Column("void_reason", sa.Text(), server_default="", nullable=False)),
    ("payments", sa.Column("receipt_pdf_url", sa.String(500), server_default="", nullable=False)),
    ("jobs", sa.Column("request_key", sa.String(64), nullable=True)),
    ("jobs", sa.Column("invoiced_at", sa.DateTime(timezone=True), nullable=True)),
    ("jobs", sa.Column("invoice_json", postgresql.JSONB(), server_default="{}", nullable=False)),
    ("whatsapp_sessions", sa.Column("needs_reply", sa.Boolean(), server_default=sa.false(), nullable=False)),
    ("whatsapp_sessions", sa.Column("last_staff_at", sa.DateTime(timezone=True), nullable=True)),
    ("whatsapp_sessions", sa.Column("contact_phone", sa.String(20), server_default="", nullable=False)),
    ("whatsapp_sessions", sa.Column("provider_user_id", sa.String(160), server_default="", nullable=False)),
    ("rate_card_items", sa.Column("instant_price", sa.Boolean(), server_default=sa.false(), nullable=False)),
    ("rate_card_items", sa.Column("pack_size", sa.Integer(), server_default="1", nullable=False)),
)
OLD_TYPES, NEW_TYPES = "'advance', 'balance', 'full'", "'advance', 'balance', 'full', 'refund'"
OLD_STATUS, NEW_STATUS = "'pending', 'captured', 'cancelled'", "'pending', 'captured', 'cancelled', 'voided'"


def _checks(types, statuses):
    op.drop_constraint("ck_payment_type", "payments", type_="check")
    op.drop_constraint("ck_status", "payments", type_="check")
    op.create_check_constraint("ck_payment_type", "payments", f"payment_type IN ({types})")
    op.create_check_constraint("ck_status", "payments", f"status IN ({statuses})")


def upgrade():
    for table, column in COLUMNS:
        op.add_column(table, column)
    _checks(NEW_TYPES, NEW_STATUS)
    op.create_unique_constraint("payments_tenant_id_request_key_key", "payments", ["tenant_id", "request_key"])
    op.create_unique_constraint("jobs_tenant_id_request_key_key", "jobs", ["tenant_id", "request_key"])
    op.create_check_constraint("ck_pack_size", "rate_card_items", "pack_size > 0")
    # A chat with a customer who hides their number is kept under Meta's user ID, which is longer than a phone number.
    op.alter_column("whatsapp_sessions", "customer_phone", type_=sa.String(160))
    op.alter_column("whatsapp_messages", "customer_phone", type_=sa.String(160))
    op.create_table(
        "change_log",
        sa.Column("job_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("customer_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("by_name", sa.String(120), nullable=False),
        sa.Column("changes_json", postgresql.JSONB(), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["tenant_id", "job_id"], ["jobs.tenant_id", "jobs.id"]),
        sa.ForeignKeyConstraint(["tenant_id", "customer_id"], ["customers.tenant_id", "customers.id"]),
        sa.PrimaryKeyConstraint("id"))
    op.create_index("ix_change_log_tenant_id", "change_log", ["tenant_id"])
    op.create_index("ix_change_log_job", "change_log", ["tenant_id", "job_id", "created_at"])
    op.execute("ALTER TABLE change_log ENABLE ROW LEVEL SECURITY")
    # The real date is printed on the old PDF; delivery day is the closest thing the database knows.
    op.execute("UPDATE jobs SET invoiced_at = COALESCE(delivered_at, updated_at) WHERE invoice_number IS NOT NULL")
    op.execute("UPDATE whatsapp_sessions SET needs_reply = true WHERE current_state = 'human'")
    # "Visiting Cards (box of 100)": customers say 100 cards, not 100 boxes.
    op.execute(r"UPDATE rate_card_items SET pack_size = regexp_replace(lower(name), '.*(box|pack|set) of (\d{1,5}).*', '\2')::int "
               r"WHERE lower(name) ~ '(box|pack|set) of [1-9]\d{0,4}'")


def downgrade():
    op.drop_table("change_log")
    op.execute("DELETE FROM payments WHERE payment_type = 'refund'")
    op.execute("UPDATE payments SET status = 'cancelled' WHERE status = 'voided'")
    op.alter_column("whatsapp_messages", "customer_phone", type_=sa.String(20),
                    postgresql_using="left(customer_phone, 20)")
    op.alter_column("whatsapp_sessions", "customer_phone", type_=sa.String(20),
                    postgresql_using="left(customer_phone, 20)")
    op.drop_constraint("ck_pack_size", "rate_card_items", type_="check")
    op.drop_constraint("jobs_tenant_id_request_key_key", "jobs", type_="unique")
    op.drop_constraint("payments_tenant_id_request_key_key", "payments", type_="unique")
    _checks(OLD_TYPES, OLD_STATUS)
    for table, column in reversed(COLUMNS):
        op.drop_column(table, column.name)
