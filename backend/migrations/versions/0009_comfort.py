"""One paid plan, shop logo, contact name on a job, alerts read per person, one link per order, fixable name lists"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = '0009'
down_revision = '0008'

COLUMNS = [
    ("tenants", sa.Column("logo_key", sa.String(500), server_default="", nullable=False)),
    ("jobs", sa.Column("contact_name", sa.String(160), server_default="", nullable=False)),
    ("jobs", sa.Column("track_token", sa.String(40))),
    ("notifications", sa.Column("read_by_json", JSONB, server_default="[]", nullable=False)),
    ("notifications", sa.Column("chat", sa.String(160), server_default="", nullable=False)),
    ("artwork_versions", sa.Column("merge_json", JSONB, server_default="{}", nullable=False)),
]
PLANS = "ck_subscription_plan"


def upgrade():
    for table, column in COLUMNS:
        op.add_column(table, column)
    op.execute("""UPDATE notifications n SET read_by_json =
        (SELECT coalesce(jsonb_agg(u.id::text), '[]') FROM users u WHERE u.tenant_id = n.tenant_id) WHERE is_read""")
    op.drop_column("notifications", "is_read")
    op.execute("UPDATE jobs SET track_token = replace(gen_random_uuid()::text, '-', '')")
    op.alter_column("jobs", "track_token", nullable=False)
    op.create_unique_constraint("uq_jobs_track_token", "jobs", ["track_token"])
    op.drop_constraint(PLANS, "tenants")
    op.execute("UPDATE tenants SET subscription_plan = 'paid' WHERE subscription_plan IN ('starter', 'pro')")
    op.create_check_constraint(PLANS, "tenants", "subscription_plan IN ('trial', 'paid')")
    for name in ("razorpay_subscription_id", "subscription_event_at", "logo_url"):
        op.drop_column("tenants", name)


def downgrade():
    op.add_column("tenants", sa.Column("logo_url", sa.String(500), server_default="", nullable=False))
    op.add_column("tenants", sa.Column("subscription_event_at", sa.Integer, server_default="0", nullable=False))
    op.add_column("tenants", sa.Column("razorpay_subscription_id", sa.String(60), server_default="", nullable=False))
    op.drop_constraint(PLANS, "tenants")
    op.execute("UPDATE tenants SET subscription_plan = 'pro' WHERE subscription_plan = 'paid'")
    op.create_check_constraint(PLANS, "tenants", "subscription_plan IN ('trial', 'starter', 'pro')")
    op.drop_constraint("uq_jobs_track_token", "jobs")
    op.add_column("notifications", sa.Column("is_read", sa.Boolean, server_default="false", nullable=False))
    for table, column in reversed(COLUMNS):
        op.drop_column(table, column.name)
