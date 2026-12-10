"""Bind a scheduled backup claim to its approved policy revision."""
from alembic import op
import sqlalchemy as sa

revision = "20261210_0001"
down_revision = "20261027_0003"
branch_labels = None
depends_on = None


def _has_revision():
    return any(column["name"] == "revision" for column in sa.inspect(op.get_bind()).get_columns("backup_schedules"))


def upgrade():
    if not _has_revision():
        op.add_column("backup_schedules", sa.Column("revision", sa.String(36), nullable=False, server_default=""))


def downgrade():
    if _has_revision():
        with op.batch_alter_table("backup_schedules") as batch:
            batch.drop_column("revision")
