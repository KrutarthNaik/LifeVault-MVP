"""Track backup-linked restore results and destination acknowledgements.

Revision ID: 20261124_restore_workflows
Revises: 20261123_desktop_agent
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "20261124_restore_workflows"
down_revision = "20261123_desktop_agent"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from app.database import Base
    from app import models  # noqa: F401

    Base.metadata.create_all(bind=op.get_bind())
    present = {c["name"] for c in inspect(op.get_bind()).get_columns("migration_items")}
    additions = [
        ("backup_id", sa.Column("backup_id", sa.Integer(), sa.ForeignKey("backup_items.id", ondelete="SET NULL"), nullable=True)),
        ("result_sha256", sa.Column("result_sha256", sa.String(64), nullable=True)),
        ("operation", sa.Column("operation", sa.String(40), nullable=True)),
        ("destination_path", sa.Column("destination_path", sa.String(1000), nullable=True)),
    ]
    missing = [(name, column) for name, column in additions if name not in present]
    if op.get_bind().dialect.name == "sqlite" and missing:
        with op.batch_alter_table("migration_items", recreate="always") as batch:
            for _, column in missing:
                batch.add_column(column)
    else:
        for _, column in missing:
            op.add_column("migration_items", column)
    if "backup_id" not in present:
        op.create_index("ix_migration_items_backup_id", "migration_items", ["backup_id"], unique=False)
    op.execute(sa.text("""
        UPDATE migration_sessions
        SET status = 'legacy_unverified', completed_at = NULL
        WHERE status = 'completed'
          AND (
            NOT EXISTS (SELECT 1 FROM migration_items mi WHERE mi.session_id = migration_sessions.id)
            OR EXISTS (
              SELECT 1 FROM migration_items mi
              WHERE mi.session_id = migration_sessions.id
                AND (mi.status != 'restored' OR mi.sha256 IS NULL OR mi.result_sha256 IS NULL OR mi.sha256 != mi.result_sha256)
            )
          )
    """))


def downgrade() -> None:
    present = {c["name"] for c in inspect(op.get_bind()).get_columns("migration_items")}
    names = ("destination_path", "operation", "result_sha256", "backup_id")
    indexes = {index["name"] for index in inspect(op.get_bind()).get_indexes("migration_items")}
    if "ix_migration_items_backup_id" in indexes:
        op.drop_index("ix_migration_items_backup_id", table_name="migration_items")
    if op.get_bind().dialect.name == "sqlite" and any(name in present for name in names):
        with op.batch_alter_table("migration_items", recreate="always") as batch:
            for name in names:
                if name in present:
                    batch.drop_column(name)
    else:
        for name in names:
            if name in present:
                op.drop_column("migration_items", name)
