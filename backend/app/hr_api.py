"""HR employee lifecycle (C7, 3A-257): shift, QR attendance, leave.

Built exactly on the owner's C7 decisions (2026-11-30):

- ONE fixed shift per business; the owner edits it directly (2, 3).
- Attendance is registered by the employee through a public,
  token-gated QR page (no login — employees are records, separate
  from memberships) and lands PENDING; the owner approves or rejects
  it (4). Approval here is OWNER-only: the membership role model has
  exactly two roles (owner, staff) and C8 departments/teams carry no
  manager designation, so the decision's "or the manager" half needs
  the approver-role build the C7 paper deferred to its own decision
  — the deviation is named in the PR body, never silently narrowed.
- Absence is a recorded fact (owner-recorded, or the day simply has
  no approved presence); per decision 5 it NEVER mutates a payroll
  record by itself — the payroll surface reads absence counts as
  reference information only, and deduction fields stay manual.
- Leave balances come from per-business SETTINGS (21 paid days +
  carryover up to 7 by default — decision 1; the numbers are read at
  policy time, never hardcoded in the policy path).
- Everything under /hr is gated by the general feature resolver
  (``app.feature_switches``): while ``hr`` is off for a business the
  surface answers a designed 422 and the public link is dead (404),
  so no HR data surfaces anywhere (decision 7 + the owner's
  dormant-features rule). Authorization runs BEFORE the switch
  check, so a denied actor always gets the plain 403.
"""
import secrets
from datetime import UTC, date, datetime, time
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.dependencies import get_principal, get_session
from app.feature_switches import is_feature_enabled
from app.hr_settings import (
    attendance_token,
    business_id_for_attendance_token,
    leave_annual_days,
    leave_carryover_days,
    leave_sick_day_cap,
)
from app.models import (
    AttendanceLink,
    AttendanceRecord,
    Business,
    BusinessShift,
    Employee,
    LeaveRequest,
    MembershipRole,
    Notification,
)
from app.rate_limit import rate_limit
from app.security import (
    AuthenticatedPrincipal,
    AuthorizationError,
    authorize_membership,
)

router = APIRouter(prefix="/api/v1/businesses/{business_id}", tags=["hr"])
public_router = APIRouter(
    prefix="/api/v1/attendance",
    tags=["attendance"],
    dependencies=[Depends(rate_limit("ATTENDANCE", default_limit=60))],
)

HR_FEATURE_KEY = "hr"
_LEAVE_TYPE_LABELS = {"annual": "سنوية", "sick": "مرضية", "unpaid": "بدون أجر"}


# ---------------------------------------------------------------------------
# Shared helpers (the employee_payroll_api conventions, HR-local copies).
# ---------------------------------------------------------------------------


def _owner(session: Session, principal: AuthenticatedPrincipal, business_id: UUID) -> None:
    try:
        authorize_membership(
            session, principal=principal, business_id=business_id,
            allowed_roles={MembershipRole.OWNER},
        )
    except AuthorizationError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc


def _commit(session: Session, action):
    try:
        result = action()
        session.commit()
        return result
    except HTTPException:
        session.rollback()
        raise
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The operation conflicts with existing HR data.",
        ) from exc
    except Exception:
        session.rollback()
        raise


def _audit(session: Session, business_id: UUID, actor: str, action: str,
           target_type: str, target_id: UUID, summary: str) -> None:
    from app.models import AuditEvent

    session.add(AuditEvent(
        business_id=business_id,
        actor_subject=actor,
        action=action,
        target_type=target_type,
        target_id=str(target_id),
        change_summary=summary,
    ))


def _require_hr(session: Session, business_id: UUID) -> None:
    """The C7 activation gate (decision 7): every HR surface —
    reads and writes — answers the designed refusal while the
    feature is off for the business. Runs after authorization."""
    if not is_feature_enabled(session, business_id=business_id, feature_key=HR_FEATURE_KEY):
        raise HTTPException(
            status_code=422,
            detail="HR is disabled for this business.",
        )


def _business_timezone(session: Session, business_id: UUID) -> ZoneInfo:
    """The business's own timezone, UTC when unset or unknown (the
    summaries.py convention)."""
    name = session.scalar(select(Business.timezone).where(Business.id == business_id))
    if name:
        try:
            return ZoneInfo(name)
        except ZoneInfoNotFoundError:
            pass
    return ZoneInfo("UTC")


def _local_today(session: Session, business_id: UUID) -> date:
    return datetime.now(UTC).astimezone(_business_timezone(session, business_id)).date()


def _notify(session: Session, business_id: UUID, *, dedup: str, title: str, body: str) -> None:
    """Land a request on the owner's notification center (the C6
    Notification store — no second notification system is built).
    The row is delivered (status sent) so it lists with the rest of
    the center; the header bell badge counts scheduled summaries
    only, by the C6 design."""
    session.add(Notification(
        business_id=business_id,
        kind="hr",
        title=title,
        body=body,
        status="sent",
        deduplication_key=dedup,
        sent_at=datetime.now(UTC),
    ))


def _active_employee(session: Session, business_id: UUID, employee_id: UUID) -> Employee:
    employee = session.scalars(
        select(Employee).where(
            Employee.id == employee_id,
            Employee.business_id == business_id,
            Employee.is_active.is_(True),
        )
    ).one_or_none()
    if employee is None:
        raise HTTPException(status_code=404, detail="Active employee not found")
    return employee


# ---------------------------------------------------------------------------
# Request bodies.
# ---------------------------------------------------------------------------


class ShiftUpsert(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_time: time
    end_time: time


class AbsenceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    employee_id: UUID
    date: date


class LeaveCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    employee_id: UUID
    leave_type: str = Field(pattern=r"^(annual|sick|unpaid)$")
    start_date: date
    end_date: date
    note: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _dates_ordered(self) -> "LeaveCreate":
        if self.end_date < self.start_date:
            raise ValueError("Leave end date must not precede its start date")
        return self


# ---------------------------------------------------------------------------
# Serializers.
# ---------------------------------------------------------------------------


def _shift_dict(shift: BusinessShift) -> dict:
    return {
        "start_time": shift.start_time.strftime("%H:%M"),
        "end_time": shift.end_time.strftime("%H:%M"),
    }


def _attendance_dict(record: AttendanceRecord, employee_name: str) -> dict:
    return {
        "id": str(record.id),
        "business_id": str(record.business_id),
        "employee_id": str(record.employee_id),
        "employee_name": employee_name,
        "work_date": record.work_date.isoformat(),
        "status": record.status,
        "source": record.source,
        "check_in_at": record.check_in_at.isoformat() if record.check_in_at else None,
        "decided_by_subject": record.decided_by_subject,
        "decided_at": record.decided_at.isoformat() if record.decided_at else None,
        "created_at": record.created_at.isoformat() if record.created_at else None,
    }


def _leave_dict(request: LeaveRequest, employee_name: str) -> dict:
    return {
        "id": str(request.id),
        "business_id": str(request.business_id),
        "employee_id": str(request.employee_id),
        "employee_name": employee_name,
        "leave_type": request.leave_type,
        "start_date": request.start_date.isoformat(),
        "end_date": request.end_date.isoformat(),
        "days": request.days,
        "note": request.note,
        "status": request.status,
        "source": request.source,
        "decided_by_subject": request.decided_by_subject,
        "decided_at": request.decided_at.isoformat() if request.decided_at else None,
        "created_at": request.created_at.isoformat() if request.created_at else None,
    }


# ---------------------------------------------------------------------------
# Leave balance policy (decision 1 — numbers from settings, read live).
# ---------------------------------------------------------------------------


def _used_leave_days(
    session: Session, *, business_id: UUID, employee_id: UUID, leave_type: str, year: int
) -> int:
    """Approved days of one type whose start falls in ``year`` (a
    request is attributed to its start year — v1 rule, documented)."""
    total = session.scalar(
        select(func.coalesce(func.sum(LeaveRequest.days), 0)).where(
            LeaveRequest.business_id == business_id,
            LeaveRequest.employee_id == employee_id,
            LeaveRequest.leave_type == leave_type,
            LeaveRequest.status == "approved",
            LeaveRequest.start_date >= date(year, 1, 1),
            LeaveRequest.start_date < date(year + 1, 1, 1),
        )
    )
    return int(total or 0)


def _carryover_in(session: Session, *, business_id: UUID, employee: Employee, year: int) -> int:
    """Unused annual days carried into ``year``, capped by the
    settings carryover count. An employee who joined in ``year``
    itself (or later) carries nothing — there was no prior year of
    entitlement to leave unused."""
    if employee.created_at is None or employee.created_at.year >= year:
        return 0
    annual_limit = leave_annual_days(session, business_id=business_id)
    used_prior = _used_leave_days(
        session, business_id=business_id, employee_id=employee.id,
        leave_type="annual", year=year - 1,
    )
    return min(
        leave_carryover_days(session, business_id=business_id),
        max(0, annual_limit - used_prior),
    )


def _balance_for(session: Session, *, business_id: UUID, employee: Employee, year: int) -> dict:
    annual_limit = leave_annual_days(session, business_id=business_id)
    carryover = _carryover_in(session, business_id=business_id, employee=employee, year=year)
    annual_used = _used_leave_days(
        session, business_id=business_id, employee_id=employee.id,
        leave_type="annual", year=year,
    )
    sick_cap = leave_sick_day_cap(session, business_id=business_id)
    sick_used = _used_leave_days(
        session, business_id=business_id, employee_id=employee.id,
        leave_type="sick", year=year,
    )
    unpaid_used = _used_leave_days(
        session, business_id=business_id, employee_id=employee.id,
        leave_type="unpaid", year=year,
    )
    return {
        "employee_id": str(employee.id),
        "employee_name": employee.name,
        "year": year,
        "annual_limit": annual_limit,
        "annual_carryover": carryover,
        "annual_used": annual_used,
        "annual_remaining": annual_limit + carryover - annual_used,
        "sick_limit": sick_cap,
        "sick_used": sick_used,
        "sick_remaining": (sick_cap - sick_used) if sick_cap is not None else None,
        "unpaid_used": unpaid_used,
    }


def _assert_balance(session: Session, *, business_id: UUID, request: LeaveRequest) -> None:
    """The approval-time balance gate: approving must never push a
    capped balance negative. Unpaid leave is never gated."""
    if request.leave_type == "unpaid":
        return
    employee = session.scalars(
        select(Employee).where(
            Employee.id == request.employee_id, Employee.business_id == business_id
        )
    ).one_or_none()
    if employee is None:
        raise HTTPException(status_code=409, detail="The employee is no longer available.")
    balance = _balance_for(
        session, business_id=business_id, employee=employee, year=request.start_date.year
    )
    if request.leave_type == "annual" and request.days > balance["annual_remaining"]:
        raise HTTPException(
            status_code=409,
            detail="Approving this request exceeds the employee's annual leave balance.",
        )
    if (
        request.leave_type == "sick"
        and balance["sick_limit"] is not None
        and request.days > (balance["sick_remaining"] or 0)
    ):
        raise HTTPException(
            status_code=409,
            detail="Approving this request exceeds the employee's sick leave balance.",
        )


# ---------------------------------------------------------------------------
# The fixed shift (decisions 2 + 3).
# ---------------------------------------------------------------------------


@router.get("/hr/shift")
def get_shift(
    business_id: UUID,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
):
    _owner(session, principal, business_id)
    _require_hr(session, business_id)
    shift = session.scalars(
        select(BusinessShift).where(BusinessShift.business_id == business_id)
    ).one_or_none()
    return _shift_dict(shift) if shift is not None else None


@router.put("/hr/shift")
def put_shift(
    business_id: UUID,
    body: ShiftUpsert,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
):
    def operation():
        _owner(session, principal, business_id)
        _require_hr(session, business_id)
        if body.start_time == body.end_time:
            raise HTTPException(
                status_code=422, detail="Shift start and end times must differ."
            )
        shift = session.scalars(
            select(BusinessShift).where(BusinessShift.business_id == business_id)
            .with_for_update()
        ).one_or_none()
        if shift is None:
            shift = BusinessShift(
                business_id=business_id,
                start_time=body.start_time,
                end_time=body.end_time,
            )
            session.add(shift)
        else:
            shift.start_time = body.start_time
            shift.end_time = body.end_time
        session.flush()
        _audit(session, business_id, principal.subject, "hr.shift_updated",
               "business_shift", shift.id,
               f"Fixed shift set to {body.start_time.strftime('%H:%M')}"
               f"-{body.end_time.strftime('%H:%M')}.")
        return shift

    return _shift_dict(_commit(session, operation))


# ---------------------------------------------------------------------------
# Attendance: owner surface (decision 4 approvals + decision 5 absence).
# ---------------------------------------------------------------------------


@router.get("/hr/attendance")
def list_attendance(
    business_id: UUID,
    work_date: date | None = None,
    record_status: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
):
    _owner(session, principal, business_id)
    _require_hr(session, business_id)
    day = work_date if work_date is not None else _local_today(session, business_id)
    query = (
        select(AttendanceRecord, Employee.name)
        .join(Employee, (Employee.id == AttendanceRecord.employee_id)
              & (Employee.business_id == AttendanceRecord.business_id))
        .where(
            AttendanceRecord.business_id == business_id,
            AttendanceRecord.work_date == day,
        )
    )
    if record_status:
        query = query.where(AttendanceRecord.status == record_status)
    rows = session.execute(
        query.order_by(Employee.name, AttendanceRecord.id).offset(offset).limit(limit)
    ).all()
    return [_attendance_dict(record, name) for record, name in rows]


def _decide_attendance(
    session: Session, *, business_id: UUID, record_id: UUID,
    principal: AuthenticatedPrincipal, decision: str,
) -> tuple[AttendanceRecord, str]:
    record = session.scalars(
        select(AttendanceRecord).where(
            AttendanceRecord.id == record_id,
            AttendanceRecord.business_id == business_id,
        ).with_for_update()
    ).one_or_none()
    if record is None:
        raise HTTPException(status_code=404, detail="Attendance record not found")
    if record.status != "pending":
        raise HTTPException(
            status_code=409, detail="Only a pending attendance record can be decided."
        )
    record.status = decision
    record.decided_by_subject = principal.subject
    record.decided_at = datetime.now(UTC)
    session.flush()
    _audit(session, business_id, principal.subject,
           "hr.attendance_approved" if decision == "approved" else "hr.attendance_rejected",
           "attendance_record", record.id,
           f"Attendance for {record.work_date.isoformat()} {decision}.")
    employee_name = session.scalar(select(Employee.name).where(
        Employee.id == record.employee_id, Employee.business_id == business_id
    )) or "Employee"
    return record, employee_name


@router.post("/hr/attendance/{record_id}/approve")
def approve_attendance(
    business_id: UUID,
    record_id: UUID,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
):
    def operation():
        _owner(session, principal, business_id)
        _require_hr(session, business_id)
        return _decide_attendance(
            session, business_id=business_id, record_id=record_id,
            principal=principal, decision="approved",
        )

    record, employee_name = _commit(session, operation)
    return _attendance_dict(record, employee_name)


@router.post("/hr/attendance/{record_id}/reject")
def reject_attendance(
    business_id: UUID,
    record_id: UUID,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
):
    def operation():
        _owner(session, principal, business_id)
        _require_hr(session, business_id)
        return _decide_attendance(
            session, business_id=business_id, record_id=record_id,
            principal=principal, decision="rejected",
        )

    record, employee_name = _commit(session, operation)
    return _attendance_dict(record, employee_name)


@router.post("/hr/attendance/absences", status_code=201)
def record_absence(
    business_id: UUID,
    body: AbsenceCreate,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
):
    """Decision 5: the owner records an absence fact. This writes an
    attendance row ONLY — no payroll record is read or mutated here,
    and the payroll surface consumes absence counts as reference."""

    def operation():
        _owner(session, principal, business_id)
        _require_hr(session, business_id)
        employee = _active_employee(session, business_id, body.employee_id)
        existing = session.scalars(
            select(AttendanceRecord).where(
                AttendanceRecord.business_id == business_id,
                AttendanceRecord.employee_id == employee.id,
                AttendanceRecord.work_date == body.date,
            )
        ).one_or_none()
        if existing is not None:
            if existing.status == "absent":
                raise HTTPException(
                    status_code=409,
                    detail="Absence is already recorded for this day.",
                )
            raise HTTPException(
                status_code=409,
                detail="An attendance record already exists for this day.",
            )
        record = AttendanceRecord(
            business_id=business_id,
            employee_id=employee.id,
            work_date=body.date,
            status="absent",
            source="owner",
            decided_by_subject=principal.subject,
            decided_at=datetime.now(UTC),
        )
        session.add(record)
        session.flush()
        _audit(session, business_id, principal.subject, "hr.absence_recorded",
               "attendance_record", record.id,
               f"Absence recorded for {body.date.isoformat()}.")
        return record, employee.name

    record, employee_name = _commit(session, operation)
    return _attendance_dict(record, employee_name)


@router.get("/hr/absence-summary")
def absence_summary(
    business_id: UUID,
    period: str | None = Query(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
):
    """Payroll REFERENCE information (decision 5): approved absence
    counts per employee for one period. Reading this never changes
    any payroll amount — deductions stay manual, as today."""
    _owner(session, principal, business_id)
    _require_hr(session, business_id)
    if period is None:
        period = _local_today(session, business_id).strftime("%Y-%m")
    year, month = int(period[:4]), int(period[5:7])
    first = date(year, month, 1)
    nxt = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)
    rows = session.execute(
        select(AttendanceRecord.employee_id, Employee.name, func.count())
        .join(Employee, (Employee.id == AttendanceRecord.employee_id)
              & (Employee.business_id == AttendanceRecord.business_id))
        .where(
            AttendanceRecord.business_id == business_id,
            AttendanceRecord.status == "absent",
            AttendanceRecord.work_date >= first,
            AttendanceRecord.work_date < nxt,
        )
        .group_by(AttendanceRecord.employee_id, Employee.name)
        .order_by(Employee.name)
    ).all()
    return {
        "period": period,
        "employees": [
            {
                "employee_id": str(employee_id),
                "employee_name": name,
                "absent_days": int(count),
            }
            for employee_id, name, count in rows
        ],
    }


# ---------------------------------------------------------------------------
# The QR link (decision 4): owner reads/rotates the capability.
# ---------------------------------------------------------------------------


def _qr_dict(session: Session, business_id: UUID) -> dict:
    token = attendance_token(session, business_id=business_id)
    return {
        "token": token,
        "path": f"/api/v1/attendance/{token}" if token else None,
    }


@router.get("/hr/attendance/qr")
def get_attendance_qr(
    business_id: UUID,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
):
    _owner(session, principal, business_id)
    _require_hr(session, business_id)
    return _qr_dict(session, business_id)


@router.post("/hr/attendance/qr/regenerate")
def regenerate_attendance_qr(
    business_id: UUID,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
):
    def operation():
        _owner(session, principal, business_id)
        _require_hr(session, business_id)
        link = session.scalars(
            select(AttendanceLink).where(AttendanceLink.business_id == business_id)
            .with_for_update()
        ).one_or_none()
        token = secrets.token_urlsafe(32)
        if link is None:
            session.add(AttendanceLink(business_id=business_id, token=token))
        else:
            link.token = token
        session.flush()
        # The token itself is a capability secret: the audit summary
        # records the rotation, never the value.
        link_row = session.scalars(
            select(AttendanceLink).where(AttendanceLink.business_id == business_id)
        ).one()
        _audit(session, business_id, principal.subject, "hr.attendance_link_rotated",
               "attendance_link", link_row.business_id,
               "Public attendance link regenerated; the previous link no longer works.")

    _commit(session, operation)
    return _qr_dict(session, business_id)


# ---------------------------------------------------------------------------
# Leave: owner surface (decisions 1 + 2).
# ---------------------------------------------------------------------------


@router.get("/hr/leave")
def list_leave(
    business_id: UUID,
    record_status: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
):
    _owner(session, principal, business_id)
    _require_hr(session, business_id)
    query = (
        select(LeaveRequest, Employee.name)
        .join(Employee, (Employee.id == LeaveRequest.employee_id)
              & (Employee.business_id == LeaveRequest.business_id))
        .where(LeaveRequest.business_id == business_id)
    )
    if record_status:
        query = query.where(LeaveRequest.status == record_status)
    rows = session.execute(
        query.order_by(LeaveRequest.start_date.desc(), LeaveRequest.id)
        .offset(offset).limit(limit)
    ).all()
    return [_leave_dict(request, name) for request, name in rows]


def _create_leave(
    session: Session, *, business_id: UUID, body: LeaveCreate,
    source: str, created_by: str,
) -> tuple[LeaveRequest, str]:
    employee = _active_employee(session, business_id, body.employee_id)
    days = (body.end_date - body.start_date).days + 1
    request = LeaveRequest(
        business_id=business_id,
        employee_id=employee.id,
        leave_type=body.leave_type,
        start_date=body.start_date,
        end_date=body.end_date,
        days=days,
        note=body.note.strip() if body.note and body.note.strip() else None,
        status="pending",
        source=source,
        created_by_subject=created_by,
    )
    session.add(request)
    session.flush()
    return request, employee.name


@router.post("/hr/leave", status_code=201)
def record_leave(
    business_id: UUID,
    body: LeaveCreate,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
):
    """The owner records a leave request on an employee's behalf
    (employees have no login in v1); it lands pending for the
    owner's own approval decision, like a QR-submitted one."""

    def operation():
        _owner(session, principal, business_id)
        _require_hr(session, business_id)
        request, name = _create_leave(
            session, business_id=business_id, body=body,
            source="owner", created_by=principal.subject,
        )
        _audit(session, business_id, principal.subject, "hr.leave_recorded",
               "leave_request", request.id,
               f"Leave ({request.leave_type}) recorded for "
               f"{request.start_date.isoformat()} to {request.end_date.isoformat()}.")
        return request, name

    request, employee_name = _commit(session, operation)
    return _leave_dict(request, employee_name)


def _decide_leave(
    session: Session, *, business_id: UUID, request_id: UUID,
    principal: AuthenticatedPrincipal, decision: str,
) -> tuple[LeaveRequest, str]:
    request = session.scalars(
        select(LeaveRequest).where(
            LeaveRequest.id == request_id,
            LeaveRequest.business_id == business_id,
        ).with_for_update()
    ).one_or_none()
    if request is None:
        raise HTTPException(status_code=404, detail="Leave request not found")
    if request.status != "pending":
        raise HTTPException(
            status_code=409, detail="Only a pending leave request can be decided."
        )
    if decision == "approved":
        _assert_balance(session, business_id=business_id, request=request)
    request.status = decision
    request.decided_by_subject = principal.subject
    request.decided_at = datetime.now(UTC)
    session.flush()
    _audit(session, business_id, principal.subject,
           "hr.leave_approved" if decision == "approved" else "hr.leave_rejected",
           "leave_request", request.id,
           f"Leave ({request.leave_type}) for {request.start_date.isoformat()} {decision}.")
    employee_name = session.scalar(select(Employee.name).where(
        Employee.id == request.employee_id, Employee.business_id == business_id
    )) or "Employee"
    return request, employee_name


@router.post("/hr/leave/{request_id}/approve")
def approve_leave(
    business_id: UUID,
    request_id: UUID,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
):
    def operation():
        _owner(session, principal, business_id)
        _require_hr(session, business_id)
        return _decide_leave(
            session, business_id=business_id, request_id=request_id,
            principal=principal, decision="approved",
        )

    request, employee_name = _commit(session, operation)
    return _leave_dict(request, employee_name)


@router.post("/hr/leave/{request_id}/reject")
def reject_leave(
    business_id: UUID,
    request_id: UUID,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
):
    def operation():
        _owner(session, principal, business_id)
        _require_hr(session, business_id)
        return _decide_leave(
            session, business_id=business_id, request_id=request_id,
            principal=principal, decision="rejected",
        )

    request, employee_name = _commit(session, operation)
    return _leave_dict(request, employee_name)


@router.get("/hr/leave/balances")
def leave_balances(
    business_id: UUID,
    year: int | None = Query(default=None, ge=2000, le=2100),
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
):
    _owner(session, principal, business_id)
    _require_hr(session, business_id)
    target_year = year if year is not None else _local_today(session, business_id).year
    employees = session.scalars(
        select(Employee).where(
            Employee.business_id == business_id, Employee.is_active.is_(True)
        ).order_by(Employee.name, Employee.id)
    ).all()
    return [
        _balance_for(session, business_id=business_id, employee=employee, year=target_year)
        for employee in employees
    ]


# ---------------------------------------------------------------------------
# The public QR surface (decision 4). The token is the capability;
# every failure — unknown token, inactive business, HR off — is the
# same generic 404, and the payload carries names + ids only (never
# emails, phones or salaries).
# ---------------------------------------------------------------------------


def _public_business(session: Session, token: str) -> Business:
    business_id = business_id_for_attendance_token(session, token=token)
    business = None
    if business_id is not None:
        business = session.scalars(
            select(Business).where(Business.id == business_id, Business.is_active.is_(True))
        ).one_or_none()
    if business is None or not is_feature_enabled(
        session, business_id=business.id, feature_key=HR_FEATURE_KEY
    ):
        raise HTTPException(status_code=404, detail="Attendance link is not valid.")
    return business


@public_router.get("/{token}")
def attendance_page(
    token: str,
    session: Session = Depends(get_session),
):
    business = _public_business(session, token)
    employees = session.scalars(
        select(Employee).where(
            Employee.business_id == business.id, Employee.is_active.is_(True)
        ).order_by(Employee.name, Employee.id)
    ).all()
    shift = session.scalars(
        select(BusinessShift).where(BusinessShift.business_id == business.id)
    ).one_or_none()
    return {
        "business_name": business.name,
        "date": _local_today(session, business.id).isoformat(),
        "shift": _shift_dict(shift) if shift is not None else None,
        "employees": [
            {"id": str(employee.id), "name": employee.name} for employee in employees
        ],
    }


class CheckInCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    employee_id: UUID


@public_router.post("/{token}/check-in", status_code=201)
def attendance_check_in(
    token: str,
    body: CheckInCreate,
    session: Session = Depends(get_session),
):
    def operation():
        business = _public_business(session, token)
        employee = session.scalars(
            select(Employee).where(
                Employee.id == body.employee_id,
                Employee.business_id == business.id,
                Employee.is_active.is_(True),
            )
        ).one_or_none()
        if employee is None:
            # Same generic 404 as a bad token: the page must not
            # reveal which employee ids exist in which business.
            raise HTTPException(status_code=404, detail="Attendance link is not valid.")
        today = _local_today(session, business.id)
        existing = session.scalars(
            select(AttendanceRecord).where(
                AttendanceRecord.business_id == business.id,
                AttendanceRecord.employee_id == employee.id,
                AttendanceRecord.work_date == today,
            )
        ).one_or_none()
        if existing is not None:
            if existing.status == "absent":
                raise HTTPException(
                    status_code=409,
                    detail="Absence is already recorded for today.",
                )
            raise HTTPException(
                status_code=409,
                detail="Attendance is already registered for today.",
            )
        record = AttendanceRecord(
            business_id=business.id,
            employee_id=employee.id,
            work_date=today,
            status="pending",
            source="qr",
            check_in_at=datetime.now(UTC),
        )
        session.add(record)
        session.flush()
        actor = f"employee:{employee.id}"
        _audit(session, business.id, actor, "hr.attendance_registered",
               "attendance_record", record.id,
               f"Attendance registered via the public QR page for {today.isoformat()};"
               " pending owner approval.")
        _notify(
            session, business.id,
            dedup=f"hr:attendance:{record.id}",
            title="تسجيل حضور بانتظار الاعتماد",
            body=f"{employee.name} سجّل حضوره ليوم {today.isoformat()} عبر صفحة الحضور"
                 " وبانتظار اعتمادك.",
        )
        return record, employee.name

    record, employee_name = _commit(session, operation)
    return _attendance_dict(record, employee_name)


@public_router.post("/{token}/leave-requests", status_code=201)
def attendance_leave_request(
    token: str,
    body: LeaveCreate,
    session: Session = Depends(get_session),
):
    def operation():
        business = _public_business(session, token)
        # The body's employee must belong to THIS business — the
        # shared create path enforces it (404 on a foreign id).
        try:
            request, name = _create_leave(
                session, business_id=business.id, body=body,
                source="qr", created_by=f"employee:{body.employee_id}",
            )
        except HTTPException as exc:
            if exc.status_code == 404:
                raise HTTPException(
                    status_code=404, detail="Attendance link is not valid."
                ) from exc
            raise
        _audit(session, business.id, f"employee:{body.employee_id}",
               "hr.leave_requested", "leave_request", request.id,
               f"Leave ({request.leave_type}) requested via the public QR page for "
               f"{request.start_date.isoformat()} to {request.end_date.isoformat()};"
               " pending owner approval.")
        _notify(
            session, business.id,
            dedup=f"hr:leave:{request.id}",
            title="طلب إجازة بانتظار الاعتماد",
            body=f"{name} طلب إجازة {_LEAVE_TYPE_LABELS[request.leave_type]} من "
                 f"{request.start_date.isoformat()} إلى {request.end_date.isoformat()}"
                 f" ({request.days} يوم) وبانتظار اعتمادك.",
        )
        return request, name

    request, employee_name = _commit(session, operation)
    return _leave_dict(request, employee_name)
