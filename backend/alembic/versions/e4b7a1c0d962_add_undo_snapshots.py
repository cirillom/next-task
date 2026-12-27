"""Store each user's latest undoable task action for a few minutes."""

import sqlalchemy as sa
from alembic import op

revision = "e4b7a1c0d962"
down_revision = "c91e5d27ab40"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "undo_snapshots",
        sa.Column(
            "user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column("action", sa.String(20), nullable=False),
        sa.Column("task_id", sa.Integer(), nullable=False),
        sa.Column("before_json", sa.Text(), nullable=False),
        sa.Column("after_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("undo_snapshots")
