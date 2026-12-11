"""One signed training record per preventive activity."""

from alembic import op

revision = "20261210_0037"
down_revision = "20261210_0036"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE maintenance_training_records (
            activity_id uuid PRIMARY KEY REFERENCES maintenance_activities(id) ON DELETE CASCADE,
            trainer_id varchar(80) NOT NULL REFERENCES users(id),
            trainer_name text NOT NULL,
            revision integer NOT NULL DEFAULT 1 CHECK (revision > 0),
            content jsonb NOT NULL,
            signatures jsonb NOT NULL DEFAULT '{}'::jsonb,
            pdf bytea,
            generated_at timestamptz,
            CHECK ((pdf IS NULL) = (generated_at IS NULL))
        )
    """)


def downgrade() -> None:
    op.drop_table("maintenance_training_records")
