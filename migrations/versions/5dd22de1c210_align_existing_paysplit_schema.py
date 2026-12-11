"""Baseline for the already-migrated PaySplit database."""

revision = "5dd22de1c210"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    pass


def downgrade():
    raise RuntimeError("Downgrade is disabled.")