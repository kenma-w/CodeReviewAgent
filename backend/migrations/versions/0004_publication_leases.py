"""Protect publication ownership and recover interrupted delivery.

Revision ID: 0004_publication_leases
Revises: 0003_jobs
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004_publication_leases"
down_revision: str | Sequence[str] | None = "0003_jobs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("publication_attempts", sa.Column("worker_token", sa.Uuid(), nullable=True))
    op.add_column(
        "publication_attempts",
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "publication_attempts",
        sa.Column("recovery_count", sa.Integer(), server_default="0", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("publication_attempts", "recovery_count")
    op.drop_column("publication_attempts", "lease_expires_at")
    op.drop_column("publication_attempts", "worker_token")
