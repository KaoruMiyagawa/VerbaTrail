"""Persist Listening tutoring independently of formal attempts."""

import sqlalchemy as sa
from alembic import op

revision = "0018_listening_tutorial"
down_revision = "0017_writing_evaluation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "listening_tutorials",
        sa.Column("source_attempt_id", sa.String(64),
                  sa.ForeignKey("attempts.id", ondelete="RESTRICT"), primary_key=True),
        sa.Column("content_version", sa.String(64), nullable=False),
        sa.Column("probe_answer", sa.String(24)),
        sa.Column("practice_id", sa.String(64)),
        sa.Column("practice_answer", sa.Integer()),
        sa.Column("transfer_id", sa.String(64)),
        sa.Column("transfer_exposure_key", sa.String(64)),
        sa.Column("transfer_answer", sa.Integer()),
        sa.UniqueConstraint("transfer_exposure_key", name="uq_listening_transfer_exposure"),
        sa.CheckConstraint("(practice_id IS NULL) = (probe_answer IS NULL)", name="ck_listening_practice_assignment"),
        sa.CheckConstraint("practice_answer IS NULL OR (practice_id IS NOT NULL AND practice_answer BETWEEN 0 AND 2)",
                           name="ck_listening_practice_answer"),
        sa.CheckConstraint("(transfer_id IS NULL) = (transfer_exposure_key IS NULL)"
                           " AND (transfer_id IS NULL OR practice_answer IS NOT NULL)",
                           name="ck_listening_transfer_assignment"),
        sa.CheckConstraint("transfer_answer IS NULL OR (transfer_id IS NOT NULL AND transfer_answer BETWEEN 0 AND 2)",
                           name="ck_listening_transfer_answer"),
    )


def downgrade() -> None:
    op.drop_table("listening_tutorials")
