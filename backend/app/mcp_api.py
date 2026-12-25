"""MCP endpoint (Phase 2 task D4): the HTTP JSON-RPC transport
for ``app.mcp_server``.

One route: ``POST /api/v1/businesses/{business_id}/mcp``.

HTTP-layer responsibilities (everything else lives in the
dispatch core):

- Authentication via the existing principal dependency (401 for
  unauthenticated callers).
- Membership authorization BEFORE any dispatch (403 for
  non-members and cross-tenant callers, with NO side effects —
  no audit row, no settings write; the route-matrix invariant).
  The business is resolved from the route only: a caller can
  never name another tenant's connection.
- Body decoding: an unparseable body is a JSON-RPC parse error,
  not a 422 — the endpoint speaks JSON-RPC, not REST validation.
- Commit: the dispatch flushes audit events and the connection's
  scan report; this layer owns the transaction, like every other
  router. Even a refused tool call commits — its audit row is
  the record of the attempt.

Every JSON-RPC outcome (including protocol errors) answers HTTP
200 with a JSON-RPC body; notifications answer 202 with no body.
"""
from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy.orm import Session

from app.dependencies import get_principal, get_session
from app.extended_common import _authorized
from app.mcp_server import ERR_INTERNAL, ERR_PARSE, _error_body, dispatch_rpc
from app.security import AuthenticatedPrincipal, AuthorizationError

router = APIRouter(
    prefix="/api/v1/businesses/{business_id}/mcp",
    tags=["mcp"],
)


@router.post("")
async def mcp_endpoint(
    business_id: UUID,
    request: Request,
    session: Session = Depends(get_session),
    principal: AuthenticatedPrincipal = Depends(get_principal),
):
    """Serve one JSON-RPC request for the business's MCP surface."""
    try:
        _authorized(session, principal, business_id)
    except AuthorizationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    try:
        payload = await request.json()
    except ValueError:
        return JSONResponse(
            status_code=200,
            content=_error_body(
                None, ERR_PARSE, "parse error: the request body is not valid JSON"
            ),
        )
    client_factory = getattr(request.app.state, "mcp_client_factory", None)
    try:
        status_code, body = dispatch_rpc(
            session,
            principal=principal,
            business_id=business_id,
            payload=payload,
            server_version=request.app.version,
            client_factory=client_factory,
        )
        session.commit()
    except Exception:  # noqa: BLE001 - designed surface: no tracebacks
        session.rollback()
        return JSONResponse(
            status_code=200,
            content=_error_body(None, ERR_INTERNAL, "internal error in the MCP server"),
        )
    if body is None:
        return Response(status_code=status_code)
    return JSONResponse(status_code=status_code, content=body)
