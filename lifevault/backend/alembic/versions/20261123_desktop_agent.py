"""Add real desktop agent scheduling and backup job state.

Revision ID: 20261123_desktop_agent
Revises: 20261122_backup_history
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "20261123_desktop_agent"
down_revision = "20261122_backup_history"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from app.database import Base
    from app import models  # noqa: F401

    Base.metadata.create_all(bind=op.get_bind())
    inspector = inspect(op.get_bind())
    present = {column["name"] for column in inspector.get_columns("desktop_migration_schedules")}
    additions = [
        ("agent_id", sa.Column("agent_id", sa.Integer(), sa.ForeignKey("desktop_backup_agents.id", ondelete="SET NULL"), nullable=True)),
        ("exclusions", sa.Column("exclusions", sa.Text(), nullable=False, server_default="[]")),
        ("run_status", sa.Column("run_status", sa.String(20), nullable=False, server_default="waiting")),
        ("last_error", sa.Column("last_error", sa.Text(), nullable=True)),
        ("last_files_scanned", sa.Column("last_files_scanned", sa.Integer(), nullable=False, server_default="0")),
        ("last_files_uploaded", sa.Column("last_files_uploaded", sa.Integer(), nullable=False, server_default="0")),
        ("last_files_unchanged", sa.Column("last_files_unchanged", sa.Integer(), nullable=False, server_default="0")),
        ("lease_until", sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True)),
    ]
    missing = [(name, column) for name, column in additions if name not in present]
    if op.get_bind().dialect.name == "sqlite" and missing:
        with op.batch_alter_table("desktop_migration_schedules", recreate="always") as batch:
            for _, column in missing:
                batch.add_column(column)
    else:
        for _, column in missing:
            op.add_column("desktop_migration_schedules", column)


def downgrade() -> None:
    inspector = inspect(op.get_bind())
    if inspector.has_table("desktop_migration_schedules"):
        present = {column["name"] for column in inspector.get_columns("desktop_migration_schedules")}
        for name in ("lease_until", "last_files_unchanged", "last_files_uploaded", "last_files_scanned", "last_error", "run_status", "exclusions", "agent_id"):
            if name in present:
                op.drop_column("desktop_migration_schedules", name)
    op.drop_table("desktop_backup_agents", if_exists=True)
