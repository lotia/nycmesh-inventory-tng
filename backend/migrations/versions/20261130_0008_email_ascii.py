"""email ascii: an administrator's or a volunteer's email address is plain
ASCII, before and after the @ (Ali, 2026-11-30, docs/decisions/0025,
inventory-tng-0nz2), as models.email_addresses.email_check writes it.
A volunteer's had no CHECK before.

Revision ID: 0008
Revises: 0007
Create Date: 2026-11-30 18:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0008"
down_revision: str | Sequence[str] | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# The admin table's check as it was, and both tables' as they are now.
BEFORE = "email ~ '^[^@[:space:]]+@[^@[:space:]]+$' AND length(email) <= 254"
ASCII = (
    "email ~ '^[^@[:space:]]+@[^@[:space:]]+$'"
    " AND octet_length(email) = length(email)"
    " AND length(email) <= 254"
)


def upgrade() -> None:
    op.drop_constraint(op.f("ck_admin_email"), "admin", type_="check")
    op.create_check_constraint(op.f("ck_admin_email"), "admin", ASCII)
    op.create_check_constraint(op.f("ck_volunteer_email"), "volunteer", ASCII)


def downgrade() -> None:
    op.drop_constraint(op.f("ck_volunteer_email"), "volunteer", type_="check")
    op.drop_constraint(op.f("ck_admin_email"), "admin", type_="check")
    op.create_check_constraint(op.f("ck_admin_email"), "admin", BEFORE)
