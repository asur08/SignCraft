"""Public order form: enquiries table, quotes can come from the form"""
from alembic import op
import sqlalchemy as sa

revision = '0005'
down_revision = '0004'

CATEGORIES = ("flex_signage", "trophies_mementos", "uv_gifts", "laser_cutting", "print_stationery")


def _sources(values):
    op.drop_constraint("ck_source", "quotes")
    op.create_check_constraint("ck_source", "quotes", "source IN (" + ", ".join(repr(v) for v in values) + ")")


def upgrade():
    op.create_table(
        "enquiries",
        sa.Column("customer_name", sa.String(120), nullable=False),
        sa.Column("phone", sa.String(20), nullable=False),
        sa.Column("category", sa.String(40), nullable=True),
        sa.Column("item_id", sa.UUID(), nullable=True),
        sa.Column("item_name", sa.String(160), nullable=False),
        sa.Column("width", sa.Numeric(10, 2), nullable=True),
        sa.Column("height", sa.Numeric(10, 2), nullable=True),
        sa.Column("unit", sa.String(10), nullable=False),
        sa.Column("size", sa.String(60), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("attachment_url", sa.String(500), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("quote_id", sa.UUID(), nullable=True),
        sa.Column("client_ip", sa.String(64), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("status IN ('new', 'quoted', 'closed')", name="ck_status"),
        sa.CheckConstraint("category IS NULL OR category IN (" + ", ".join(repr(c) for c in CATEGORIES) + ")",
                           name="ck_category"),
        sa.ForeignKeyConstraint(["tenant_id", "item_id"], ["rate_card_items.tenant_id", "rate_card_items.id"]),
        sa.ForeignKeyConstraint(["tenant_id", "quote_id"], ["quotes.tenant_id", "quotes.id"]),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "id"),
    )
    op.create_index("ix_enquiries_tenant_id", "enquiries", ["tenant_id"])
    op.create_index("ix_enquiries_inbox", "enquiries", ["tenant_id", "status", "created_at"])
    op.create_index("ix_enquiries_phone", "enquiries", ["tenant_id", "phone", "created_at"])
    # Same as every other table: Supabase's REST API stays closed.
    op.execute("ALTER TABLE enquiries ENABLE ROW LEVEL SECURITY")
    _sources(("whatsapp_bot", "counter", "enquiry_form"))


def downgrade():
    op.execute("UPDATE quotes SET source = 'counter' WHERE source = 'enquiry_form'")
    _sources(("whatsapp_bot", "counter"))
    op.drop_table("enquiries")
