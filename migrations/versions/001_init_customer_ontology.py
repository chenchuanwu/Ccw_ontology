"""S01: customer and order tables, edits log, and app_user grants.

Revision ID: 001
Revises: None
"""

from collections.abc import Sequence

revision: str = "001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create the 5 tables of DATA_ONTOLOGY_CONTRACT section 2.1, then grant to app_user."""
    raise NotImplementedError("S01 not implemented: migration 001 upgrade")


def downgrade() -> None:
    """Drop everything created by upgrade(), including the audit records."""
    raise NotImplementedError("S01 not implemented: migration 001 downgrade")
