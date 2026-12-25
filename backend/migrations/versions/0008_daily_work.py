"""Credit notes and cancelled bills, kept files, and the columns daily work needs"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = '0008'
down_revision = '0007'

COLUMNS = [
    ("jobs", sa.Column("cancelled_bills_json", JSONB, server_default="[]", nullable=False)),
    ("jobs", sa.Column("files_json", JSONB, server_default="[]", nullable=False)),
    ("tenants", sa.Column("next_credit_number", sa.Integer, server_default="1", nullable=False)),
    ("tenants", sa.Column("credit_fy", sa.String(7), server_default="", nullable=False)),
    ("rate_card_items", sa.Column("aliases", sa.String(300), server_default="", nullable=False)),
    ("tenants", sa.Column("whatsapp_business_id", sa.String(60), server_default="", nullable=False)),
    ("jobs", sa.Column("ready_sent_at", sa.DateTime(timezone=True))),
    ("artwork_versions", sa.Column("approved_by", sa.String(120), server_default="", nullable=False)),
    ("artwork_versions", sa.Column("approved_note", sa.String(400), server_default="", nullable=False)),
    ("tenants", sa.Column("font_url", sa.String(500), server_default="", nullable=False)),
    ("tenants", sa.Column("font_name", sa.String(120), server_default="", nullable=False)),
]


def upgrade():
    for table, column in COLUMNS:
        op.add_column(table, column)


def downgrade():
    for table, column in reversed(COLUMNS):
        op.drop_column(table, column.name)
