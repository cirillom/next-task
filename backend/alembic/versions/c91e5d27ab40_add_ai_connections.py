"""Keep one AI connection per user and provider, moving saved Gemini keys unchanged."""

import sqlalchemy as sa
from alembic import op

revision = "c91e5d27ab40"
down_revision = "8d2f0c4a913b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ai_connections",
        sa.Column(
            "user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column("provider", sa.String(20), primary_key=True),
        sa.Column("api_key_encrypted", sa.Text()),
        sa.Column("server", sa.String(500)),
        sa.Column("model", sa.String(200)),
    )
    op.add_column("users", sa.Column("ai_provider", sa.String(20)))
    op.execute(
        "INSERT INTO ai_connections (user_id, provider, api_key_encrypted, model) "
        "SELECT id, 'gemini', gemini_api_key_encrypted, gemini_model FROM users "
        "WHERE gemini_api_key_encrypted IS NOT NULL"
    )
    op.execute(
        "UPDATE users SET ai_provider = 'gemini' WHERE gemini_api_key_encrypted IS NOT NULL"
    )
    # Plain ALTER TABLE statements: rebuilding users would touch every table that refers to it.
    op.drop_column("users", "gemini_api_key_encrypted")
    op.drop_column("users", "gemini_model")


def downgrade() -> None:
    op.add_column("users", sa.Column("gemini_api_key_encrypted", sa.Text()))
    op.add_column("users", sa.Column("gemini_model", sa.String(100)))
    columns = {"gemini_api_key_encrypted": "api_key_encrypted", "gemini_model": "model"}
    for column, source in columns.items():
        op.execute(
            f"UPDATE users SET {column} = (SELECT {source} FROM ai_connections "
            "WHERE user_id = users.id AND provider = 'gemini')"
        )
    op.drop_column("users", "ai_provider")
    op.drop_table("ai_connections")
