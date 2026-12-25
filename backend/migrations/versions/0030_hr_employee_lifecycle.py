"""HR employee lifecycle schema (C7, 3A-257).

Revision ID: 0030_hr_employee_lifecycle
Revises: 0029_reorder_point_repair
Create Date: 2026-11-30

Four new tables, all additive — no existing table changes, no data
change, no rows seeded. They back the owner's C7 decisions
(2026-11-30): QR attendance with owner approval, settings-driven
leave balances, one fixed shift per business, and absence recording
that never touches payroll by itself.

- ``business_shifts``: the ONE fixed shift per business (decision
  3) — unique per business, start <> end enforced by CHECK.
- ``attendance_links``: the public QR capability — one row per
  business holding the current unguessable token (unique). Kept out
  of ``business_settings`` on purpose: the token is a secret, and
  the settings surface lists values to any member. Rotating the row
  kills the old link immediately.
- ``attendance_records``: one row per (business, employee, local
  day) — composite FK forces the employee into the record's own
  business. Status pending/approved/rejected/absent; source qr
  (public page) or owner (a directly recorded fact, e.g. absence).
- ``leave_requests``: one request per row with the inclusive day
  count stored at creation (a later settings change never rewrites
  history); type annual/sick/unpaid; status pending/approved/
  rejected; source qr or owner.

Nothing writes these tables until the HR feature switch
(``hr.enabled`` through the general resolver in
``app.feature_switches``) is on for a business — the schema landing
first is inert by design.

Rollback/recovery: downgrade drops the four tables (leave +
attendance first, then links + shifts). Applying this migration
remains subject to the repository release gates (exact SQL review
and disposable PostgreSQL CI validation first); the app does not
auto-run migrations at startup.
"""

import sqlalchemy as sa
from alembic import op

revision = "0030_hr_employee_lifecycle"
down_revision = "0029_reorder_point_repair"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "business_shifts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("business_id", sa.Uuid(), nullable=False),
        sa.Column("start_time", sa.Time(), nullable=False),
        sa.Column("end_time", sa.Time(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.CheckConstraint(
            "start_time <> end_time", name="ck_business_shifts_distinct_times"
        ),
        sa.ForeignKeyConstraint(
            ["business_id"], ["businesses.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("business_id", name="uq_business_shifts_business"),
    )

    op.create_table(
        "attendance_links",
        sa.Column("business_id", sa.Uuid(), nullable=False),
        sa.Column("token", sa.String(length=80), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(
            ["business_id"], ["businesses.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("business_id"),
        sa.UniqueConstraint("token", name="uq_attendance_links_token"),
    )

    op.create_table(
        "attendance_records",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("business_id", sa.Uuid(), nullable=False),
        sa.Column("employee_id", sa.Uuid(), nullable=False),
        sa.Column("work_date", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("check_in_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decided_by_subject", sa.String(length=128), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'absent')",
            name="ck_attendance_status",
        ),
        sa.CheckConstraint("source IN ('qr', 'owner')", name="ck_attendance_source"),
        sa.ForeignKeyConstraint(
            ["business_id"], ["businesses.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["employee_id", "business_id"],
            ["employees.id", "employees.business_id"],
            name="fk_attendance_employee_business",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "business_id", "employee_id", "work_date",
            name="uq_attendance_business_employee_date",
        ),
        sa.UniqueConstraint(
            "id", "business_id", name="uq_attendance_records_id_business"
        ),
    )
    op.create_index(
        "ix_attendance_business_date_status",
        "attendance_records",
        ["business_id", "work_date", "status"],
    )

    op.create_table(
        "leave_requests",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("business_id", sa.Uuid(), nullable=False),
        sa.Column("employee_id", sa.Uuid(), nullable=False),
        sa.Column("leave_type", sa.String(length=16), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("days", sa.Integer(), nullable=False),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("created_by_subject", sa.String(length=128), nullable=False),
        sa.Column("decided_by_subject", sa.String(length=128), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.CheckConstraint(
            "leave_type IN ('annual', 'sick', 'unpaid')", name="ck_leave_type"
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'rejected')", name="ck_leave_status"
        ),
        sa.CheckConstraint("source IN ('qr', 'owner')", name="ck_leave_source"),
        sa.CheckConstraint("end_date >= start_date", name="ck_leave_date_order"),
        sa.CheckConstraint("days > 0", name="ck_leave_days_positive"),
        sa.ForeignKeyConstraint(
            ["business_id"], ["businesses.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["employee_id", "business_id"],
            ["employees.id", "employees.business_id"],
            name="fk_leave_employee_business",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "id", "business_id", name="uq_leave_requests_id_business"
        ),
    )
    op.create_index(
        "ix_leave_business_status", "leave_requests", ["business_id", "status"]
    )
    op.create_index(
        "ix_leave_business_employee_start",
        "leave_requests",
        ["business_id", "employee_id", "start_date"],
    )


def downgrade() -> None:
    op.drop_table("leave_requests")
    op.drop_table("attendance_records")
    op.drop_table("attendance_links")
    op.drop_table("business_shifts")
