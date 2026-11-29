"""Scheduled summary endpoints (3A-256 C6, T47).

Five member-level routes on the business router:

- ``POST /summaries/generate`` — lazy generation: compute the due
  summary (at most one per call) or report why nothing was created.
  Idempotent; a second call for the same period returns the existing
  row. Always 200 — the ``generated`` flag is the discriminator.
- ``GET /summaries`` — delivered summaries, newest first.
- ``GET /summaries/{summary_id}`` — one summary with its snapshot.
- ``POST /summaries/read-all`` — mark delivered summaries read
  (the bell badge clears).
- ``GET /summaries/{summary_id}.csv`` — the snapshot as a CSV download.

Roles: every route is member-level. A summary is data the member can
already read (the brief sections), generation is idempotent and
audited, and in-app delivery involves no downstream provider — so
there is no owner-only route in this module (unlike manual
``POST /notifications``, which stays owner-only because it may
trigger downstream delivery). The CSV route is registered BEFORE the
detail route: ``/summaries/{id}.csv`` would otherwise match the
detail template with ``summary_id="<id>.csv"``.

Error mapping mirrors ``api._run``: AuthorizationError → 403,
WorkflowError → 422, ValueError/KeyError → 422, IntegrityError →
409 (the deduplication-key unique constraint), unknown id → 404.
"""
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.dependencies import get_principal, get_session
from app.extended_common import _authorized, _dict
from app.models import Notification
from app.security import AuthenticatedPrincipal, AuthorizationError
from app.services import WorkflowError
from app.summaries import (
    SUMMARY_KIND,
    generate_summary,
    mark_summaries_read,
    summary_csv,
)

router = APIRouter(prefix="/api/v1/businesses/{business_id}", tags=["scheduled summaries"])

_SUMMARY_FIELDS = (
    "id", "business_id", "kind", "title", "body", "status",
    "deduplication_key", "scheduled_at", "sent_at", "read_at", "created_at",
)
_SUMMARY_DETAIL_FIELDS = _SUMMARY_FIELDS + ("payload",)


def _run(session: Session, operation):
    try:
        result = operation()
        session.commit()
        return result
    except AuthorizationError as exc:
        session.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except WorkflowError as exc:
        session.rollback()
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail=str(exc)) from exc
    except (ValueError, KeyError) as exc:
        session.rollback()
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail=str(exc)) from exc
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="The operation conflicts with existing business data.") from exc
    except Exception:
        session.rollback()
        raise


def _find_summary(session: Session, *, business_id: UUID, summary_id: UUID) -> Notification:
    item = session.scalar(select(Notification).where(
        Notification.id == summary_id,
        Notification.business_id == business_id,
        Notification.kind == SUMMARY_KIND,
    ))
    if item is None:
        raise HTTPException(status_code=404, detail="Summary not found")
    return item


@router.post("/summaries/generate")
def generate_scheduled_summary(business_id: UUID,
                               session: Session = Depends(get_session),
                               principal: AuthenticatedPrincipal = Depends(get_principal)):
    def op():
        _authorized(session, principal, business_id)
        result = generate_summary(session, business_id=business_id,
                                  actor_subject=principal.subject)
        record = result["summary"]
        return {
            "generated": result["generated"],
            "reason": result["reason"],
            "summary": (_dict(record, _SUMMARY_DETAIL_FIELDS)
                        if record is not None else None),
        }
    return _run(session, op)


@router.get("/summaries")
def list_summaries(business_id: UUID, limit: int = Query(default=50, ge=1, le=200),
                   session: Session = Depends(get_session),
                   principal: AuthenticatedPrincipal = Depends(get_principal)):
    def op():
        _authorized(session, principal, business_id)
        items = session.scalars(select(Notification).where(
            Notification.business_id == business_id,
            Notification.kind == SUMMARY_KIND,
        ).order_by(Notification.created_at.desc()).limit(limit)).all()
        return [_dict(x, _SUMMARY_FIELDS) for x in items]
    return _run(session, op)


# Registered BEFORE the detail route (see the module docstring):
# "/summaries/{id}.csv" must not be swallowed by "/summaries/{id}".
@router.get("/summaries/{summary_id}.csv")
def download_summary_csv(business_id: UUID, summary_id: UUID,
                         session: Session = Depends(get_session),
                         principal: AuthenticatedPrincipal = Depends(get_principal)):
    def op():
        _authorized(session, principal, business_id)
        item = _find_summary(session, business_id=business_id, summary_id=summary_id)
        text = summary_csv(item.payload or {})
        due = item.scheduled_at.date() if item.scheduled_at else item.created_at.date()
        return Response(
            content=text, media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="summary-{due.isoformat()}.csv"'},
        )
    return _run(session, op)


@router.get("/summaries/{summary_id}")
def get_summary(business_id: UUID, summary_id: UUID,
                session: Session = Depends(get_session),
                principal: AuthenticatedPrincipal = Depends(get_principal)):
    def op():
        _authorized(session, principal, business_id)
        item = _find_summary(session, business_id=business_id, summary_id=summary_id)
        return _dict(item, _SUMMARY_DETAIL_FIELDS)
    return _run(session, op)


@router.post("/summaries/read-all")
def mark_summaries_read_endpoint(business_id: UUID,
                                 session: Session = Depends(get_session),
                                 principal: AuthenticatedPrincipal = Depends(get_principal)):
    def op():
        _authorized(session, principal, business_id)
        marked = mark_summaries_read(session, business_id=business_id,
                                     actor_subject=principal.subject)
        return {"marked": marked}
    return _run(session, op)
