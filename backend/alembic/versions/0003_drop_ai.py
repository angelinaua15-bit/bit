"""Прибрано помічника ШІ: його розмови та збережений ключ API видаляються."""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for table in ("ai_messages", "ai_conversations", "app_settings"):
        op.drop_table(table)


def downgrade() -> None:
    """Повертає лише порожні таблиці: видалені дані не відновлюються."""
    op.create_table(
        "app_settings",
        sa.Column("key", sa.String(64), primary_key=True), sa.Column("value", sa.LargeBinary(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False), sa.Column("updated_by", sa.UUID(), sa.ForeignKey("users.id"), index=True),
    )
    op.create_table(
        "ai_conversations",
        sa.Column("id", sa.UUID(), primary_key=True), sa.Column("user_id", sa.UUID(), sa.ForeignKey("users.id"), nullable=False, index=True),
        sa.Column("title", sa.String(200), nullable=False), sa.Column("subject_kind", sa.String(16)), sa.Column("subject_ref", sa.String(128)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "ai_messages",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("conversation_id", sa.UUID(), sa.ForeignKey("ai_conversations.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("role", sa.String(16), nullable=False), sa.Column("content", sa.Text(), nullable=False), sa.Column("data", postgresql.JSONB()),
        sa.Column("model", sa.String(100)), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
