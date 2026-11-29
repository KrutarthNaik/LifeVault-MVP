"""Add file versions, snapshots, and retention policy.

Revision ID: 20261122_backup_history
Revises: 20261121_initial
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "20261122_backup_history"
down_revision = "20261121_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # The original baseline migration was intentionally empty and tables are
    # created by SQLAlchemy at startup. create_all preserves existing tables
    # while adding the new history tables, and also supports fresh deployments
    # where Alembic runs before the application starts.
    from app.database import Base
    from app import models  # noqa: F401 - registers model metadata

    Base.metadata.create_all(bind=op.get_bind())
    inspector = inspect(op.get_bind())
    if inspector.has_table("backup_items") and "history_managed" not in {
        column["name"] for column in inspector.get_columns("backup_items")
    }:
        op.add_column("backup_items", sa.Column("history_managed", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    inspector = inspect(op.get_bind())
    if inspector.has_table("backup_items") and "history_managed" in {
        column["name"] for column in inspector.get_columns("backup_items")
    }:
        op.drop_column("backup_items", "history_managed")
    for table in (
        "backup_retention_policies",
        "backup_snapshot_items",
        "file_versions",
        "backup_snapshots",
    ):
        op.drop_table(table, if_exists=True)
