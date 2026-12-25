"""Grace after a failed subscription charge, and the provider's address for a payment link"""
from alembic import op
import sqlalchemy as sa

revision = '0007'
down_revision = '0006'


def upgrade():
    op.add_column("tenants", sa.Column("past_due_since", sa.DateTime(timezone=True), nullable=True))
    op.add_column("payments", sa.Column("provider_url", sa.String(500), server_default="", nullable=False))
    op.execute("UPDATE tenants SET past_due_since = now() WHERE subscription_status = 'past_due'")


def downgrade():
    op.drop_column("payments", "provider_url")
    op.drop_column("tenants", "past_due_since")
