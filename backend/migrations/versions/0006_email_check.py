"""Sign-up email check: when each user confirmed their email address"""
from alembic import op
import sqlalchemy as sa

revision = '0006'
down_revision = '0005'


def upgrade():
    op.add_column("users", sa.Column("email_checked_at", sa.DateTime(timezone=True), nullable=True))
    # Accounts made before the check existed are not asked to confirm.
    op.execute("UPDATE users SET email_checked_at = now()")


def downgrade():
    op.drop_column("users", "email_checked_at")
