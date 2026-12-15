"""GST bill types, HSN/SAC, place of supply, yearly invoice numbers, staff removal, trial end"""
from alembic import op
import sqlalchemy as sa

revision = '0004'
down_revision = '0003'

COLUMNS = (
    ("tenants", sa.Column("gst_composition", sa.Boolean(), server_default=sa.false(), nullable=False)),
    ("tenants", sa.Column("trial_ends_at", sa.DateTime(timezone=True), nullable=True)),
    ("tenants", sa.Column("invoice_fy", sa.String(7), server_default="", nullable=False)),
    ("users", sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False)),
    ("users", sa.Column("session_version", sa.Integer(), server_default="1", nullable=False)),
    ("rate_card_items", sa.Column("hsn_code", sa.String(8), server_default="", nullable=False)),
    ("customers", sa.Column("address", sa.Text(), server_default="", nullable=False)),
    ("customers", sa.Column("state_code", sa.String(2), server_default="", nullable=False)),
    ("jobs", sa.Column("hsn_code", sa.String(8), server_default="", nullable=False)),
)


def upgrade():
    for table, column in COLUMNS:
        op.add_column(table, column)


def downgrade():
    for table, column in reversed(COLUMNS):
        op.drop_column(table, column.name)
