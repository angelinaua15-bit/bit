"""Незмінність журналу аудиту, звітів і відбитків доказів на рівні бази."""
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    CREATE FUNCTION lbr_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      RAISE EXCEPTION '% is append-only', TG_TABLE_NAME;
    END $$""")
    for table in ("audit_events", "reports"):
        op.execute(f"CREATE TRIGGER {table}_append_only BEFORE UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION lbr_append_only()")
        op.execute(f"CREATE TRIGGER {table}_no_truncate BEFORE TRUNCATE ON {table} FOR EACH STATEMENT EXECUTE FUNCTION lbr_append_only()")
    op.execute("""
    CREATE FUNCTION lbr_evidence_guard() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'evidence cannot be deleted';
      END IF;
      IF (NEW.id, NEW.case_id, NEW.name, NEW.size, NEW.sha256, NEW.expected_sha256, NEW.origin, NEW.origin_path, NEW.origin_mtime, NEW.path, NEW.wrapped_key, NEW.created_by, NEW.created_at)
         IS DISTINCT FROM
         (OLD.id, OLD.case_id, OLD.name, OLD.size, OLD.sha256, OLD.expected_sha256, OLD.origin, OLD.origin_path, OLD.origin_mtime, OLD.path, OLD.wrapped_key, OLD.created_by, OLD.created_at) THEN
        RAISE EXCEPTION 'evidence acquisition fields are immutable';
      END IF;
      RETURN NEW;
    END $$""")
    op.execute("CREATE TRIGGER evidence_guard BEFORE UPDATE OR DELETE ON evidence FOR EACH ROW EXECUTE FUNCTION lbr_evidence_guard()")


def downgrade() -> None:
    op.execute("DROP TRIGGER evidence_guard ON evidence")
    for table in ("audit_events", "reports"):
        op.execute(f"DROP TRIGGER {table}_append_only ON {table}")
        op.execute(f"DROP TRIGGER {table}_no_truncate ON {table}")
    op.execute("DROP FUNCTION lbr_evidence_guard()")
    op.execute("DROP FUNCTION lbr_append_only()")
