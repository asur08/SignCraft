"""Indexes for hot queries, money checks, locked approvals"""
from alembic import op
import sqlalchemy as sa

revision = '0003'
down_revision = '0002'

INDEXES = (
    ("ix_jobs_customer", "jobs", ["tenant_id", "customer_id"]),
    ("ix_jobs_board", "jobs", ["tenant_id", "status", "due_at"]),
    ("ix_messages_thread", "whatsapp_messages", ["tenant_id", "customer_phone", "created_at"]),
    ("ix_notifications_recent", "notifications", ["tenant_id", "created_at"]),
)


def upgrade():
    for name, table, cols in INDEXES:
        op.create_index(name, table, cols)
    op.create_index("ix_tasks_review", "background_tasks", ["tenant_id", sa.text("(payload_json ->> 'job_id')")],
                    unique=True, postgresql_where=sa.text("kind = 'review_request'"))
    op.create_check_constraint("ck_balance", "jobs", "balance_due = GREATEST(total_amount - amount_paid, 0)")
    op.create_check_constraint("ck_captured_paid_at", "payments", "status <> 'captured' OR paid_at IS NOT NULL")
    op.execute("""CREATE FUNCTION lock_approved_artwork() RETURNS trigger AS $$
        BEGIN RAISE EXCEPTION 'approved artwork is locked'; END $$ LANGUAGE plpgsql""")
    op.execute("""CREATE TRIGGER approved_artwork_locked BEFORE UPDATE ON artwork_versions FOR EACH ROW
        WHEN (OLD.approval_status = 'approved' AND
              (NEW.approval_status, NEW.approved_at, NEW.approved_ip, NEW.approved_user_agent, NEW.artwork_hash,
               NEW.source_file_url, NEW.print_ready_pdf_url, NEW.print_ready_svg_url)
              IS DISTINCT FROM
              (OLD.approval_status, OLD.approved_at, OLD.approved_ip, OLD.approved_user_agent, OLD.artwork_hash,
               OLD.source_file_url, OLD.print_ready_pdf_url, OLD.print_ready_svg_url))
        EXECUTE FUNCTION lock_approved_artwork()""")


def downgrade():
    op.execute("DROP TRIGGER approved_artwork_locked ON artwork_versions")
    op.execute("DROP FUNCTION lock_approved_artwork()")
    op.drop_constraint("ck_captured_paid_at", "payments")
    op.drop_constraint("ck_balance", "jobs")
    op.drop_index("ix_tasks_review", "background_tasks")
    for name, table, _ in INDEXES:
        op.drop_index(name, table)
