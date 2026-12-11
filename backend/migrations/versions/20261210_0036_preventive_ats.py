"""Versioned templates and one pre-start safety analysis per preventive activity."""

from alembic import op

revision = "20261210_0036"
down_revision = "20261117_0035"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE maintenance_ats_templates (
            maintenance_template_id uuid NOT NULL REFERENCES maintenance_templates(id),
            revision integer NOT NULL CHECK (revision > 0),
            content jsonb NOT NULL,
            PRIMARY KEY (maintenance_template_id, revision)
        )
    """)
    op.execute("""
        CREATE TABLE maintenance_ats (
            activity_id uuid PRIMARY KEY REFERENCES maintenance_activities(id) ON DELETE CASCADE,
            template_revision integer,
            is_sample boolean NOT NULL DEFAULT false,
            revision integer NOT NULL DEFAULT 1 CHECK (revision > 0),
            content jsonb NOT NULL,
            signatures jsonb NOT NULL DEFAULT '{}'::jsonb,
            started_at timestamptz,
            frozen_html text,
            pdf bytea,
            generated_at timestamptz,
            CHECK ((started_at IS NULL) = (frozen_html IS NULL)),
            CHECK ((pdf IS NULL) = (generated_at IS NULL)),
            CHECK (pdf IS NULL OR started_at IS NOT NULL)
        )
    """)


def downgrade() -> None:
    op.drop_table("maintenance_ats")
    op.drop_table("maintenance_ats_templates")
