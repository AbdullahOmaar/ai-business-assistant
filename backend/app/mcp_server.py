"""MCP server core (Phase 2 task D4): tool registry + JSON-RPC
dispatch + the guard chain.

Transport decision (the D4 round left stdio/SSE to build time):
the v1 transport is HTTP JSON-RPC inside the existing FastAPI app
(``app.mcp_api``) — it inherits the app's Firebase principal,
business-scoped routing and audit trail, which a stdio process
could not. This module is transport-agnostic: the dispatch takes
a decoded JSON-RPC payload and returns ``(http_status, body)``,
so a stdio/SSE front can be added later on the same core.

Safety properties, by construction:

- READ-ONLY: the registry holds read tools only, and the tools
  ride the connector's method allowlist (``app.odoo_client``) —
  write methods are refused by the connector itself.
- Tenant scoping is the CONNECTION: a tool call resolves the
  business from the authenticated route, connects to THAT
  business's Odoo instance (one company = one business), and no
  tool argument can name another business.
- Guard chain on every ``tools/call``, in order: per-tool role
  (the permission matrix — member vs owner), the ``mcp.enabled``
  master switch (feature registry, DEFAULT OFF), the per-business
  rate guard, the ``odoo.link`` gate, then the connector's
  ``fields_get`` handshake BEFORE any data read (through
  ``connect_business`` — the same precondition order the sync
  enforces; one client, two callers: sync + MCP, never a fork).
- An ``AuditEvent`` per tool call (actor, business, tool, outcome)
  — written only AFTER authorization, so a denied actor leaves no
  trace rows (the route-matrix invariant).
- Designed errors only: every failure leaves as a JSON-RPC error
  object or an isError tool result with a human message — never a
  traceback. The server never sees a raw provider key (Odoo
  credentials resolve inside the connector's settings layer).
"""
from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.orm import Session

from app import mcp_tools
from app.feature_switches import is_feature_enabled
from app.models import MembershipRole
from app.odoo_client import (
    OdooAuthError,
    OdooClient,
    OdooContractError,
    OdooError,
    OdooUnavailableError,
)
from app.odoo_service import OdooLinkDisabledError, connect_business
from app.odoo_settings import (
    OdooNotConfiguredError,
    odoo_connection_config,
    odoo_link_enabled,
)
from app.plan_limits import resolve_rate_limit
from app.rate_limit import FixedWindowLimiter
from app.security import (
    AuthenticatedPrincipal,
    AuthorizationError,
    authorize_membership,
)
from app.services import _audit as _service_audit

logger = logging.getLogger(__name__)

SERVER_NAME = "hasso-mcp"
DEFAULT_PROTOCOL_VERSION = "2025-03-26"

# JSON-RPC 2.0 reserved codes.
ERR_PARSE = -32700
ERR_INVALID_REQUEST = -32600
ERR_METHOD_NOT_FOUND = -32601
ERR_INVALID_PARAMS = -32602
ERR_INTERNAL = -32603
# Implementation-defined server errors (the -32000..-32099 range).
ERR_MCP_DISABLED = -32001
ERR_LINK_DISABLED = -32002
ERR_NOT_CONFIGURED = -32003
ERR_CONTRACT = -32004
ERR_UNAVAILABLE = -32005
ERR_RATE_LIMITED = -32006
ERR_FORBIDDEN = -32007

MCP_FEATURE_KEY = "mcp"
AUDIT_ACTION = "mcp.tool_called"

_DEFAULT_RATE_PER_MINUTE = 120
_RATE_WINDOW_SECONDS = 60
_LIMITER = FixedWindowLimiter()

ClientFactory = Callable[[Session, UUID], OdooClient]
ToolHandler = Callable[[OdooClient, dict], dict]


@dataclass(frozen=True)
class ToolSpec:
    """One registered MCP tool: pinned schema, required role and
    handler. ``owner_only`` tools enforce the owner role per call
    (the permission matrix); v1 ships member-level reads only."""

    name: str
    description: str
    input_schema: dict
    handler: ToolHandler
    owner_only: bool = False

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": self.input_schema,
        }


_PAGINATION_PROPS = {
    "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 25},
    "offset": {"type": "integer", "minimum": 0, "default": 0},
}


def _schema(properties: dict, required: list[str] | None = None) -> dict:
    schema: dict = {
        "type": "object",
        "properties": properties,
        "additionalProperties": False,
    }
    if required:
        schema["required"] = required
    return schema


#: The v1 tool inventory: customers + invoices (list + get) and
#: the signed money totals. Schemas are pinned — a contract test
#: compares them exactly, so a schema break fails CI.
TOOL_REGISTRY: dict[str, ToolSpec] = {
    spec.name: spec
    for spec in (
        ToolSpec(
            name="customers.list",
            description=(
                "List the connected Odoo company's customers "
                "(top-level partners with customer_rank > 0), with "
                "optional substring search over name and email."
            ),
            input_schema=_schema(
                {
                    "search": {"type": "string"},
                    **_PAGINATION_PROPS,
                }
            ),
            handler=mcp_tools.list_customers,
        ),
        ToolSpec(
            name="customers.get",
            description="Get one customer by its Odoo id.",
            input_schema=_schema(
                {"customer_id": {"type": "integer", "minimum": 1}},
                required=["customer_id"],
            ),
            handler=mcp_tools.get_customer,
        ),
        ToolSpec(
            name="invoices.list",
            description=(
                "List customer documents (invoices and credit "
                "notes) of the connected Odoo company. Credit "
                "notes are external Odoo documents displayed with "
                "signed amounts; they are not Hasso credit notes."
            ),
            input_schema=_schema(
                {
                    "kind": {
                        "type": "string",
                        "enum": ["all", "invoice", "credit_note"],
                        "default": "all",
                    },
                    "state": {
                        "type": "string",
                        "enum": ["draft", "posted", "cancel"],
                    },
                    "customer_id": {"type": "integer", "minimum": 1},
                    "date_from": {"type": "string", "format": "date"},
                    "date_to": {"type": "string", "format": "date"},
                    **_PAGINATION_PROPS,
                }
            ),
            handler=mcp_tools.list_invoices,
        ),
        ToolSpec(
            name="invoices.get",
            description=(
                "Get one customer document (invoice or credit "
                "note) with its product lines, by its Odoo id."
            ),
            input_schema=_schema(
                {"invoice_id": {"type": "integer", "minimum": 1}},
                required=["invoice_id"],
            ),
            handler=mcp_tools.get_invoice,
        ),
        ToolSpec(
            name="invoices.totals",
            description=(
                "Money totals over the customer document stream, "
                "per currency. The net total uses signed amounts "
                "only: credit notes subtract from revenue."
            ),
            input_schema=_schema(
                {
                    "date_from": {"type": "string", "format": "date"},
                    "date_to": {"type": "string", "format": "date"},
                }
            ),
            handler=mcp_tools.invoice_totals,
        ),
    )
}


class McpProtocolError(Exception):
    """A designed JSON-RPC protocol error (code + human message)."""

    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _error_body(request_id: object, code: int, message: str) -> dict:
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "error": {"code": code, "message": message},
    }


def _result_body(request_id: object, result: dict) -> dict:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _rate_limit_per_minute(session: Session, *, business_id: UUID) -> int:
    """The MCP per-minute limit, resolved per plan (D6).

    Same resolution as the REST surfaces — per-business exception,
    then the ``RATE_LIMIT_MCP_TOOLS_PER_MINUTE`` env override, then
    the business's plan table, then the flat default (120). Until
    the owner sets plan numbers, every plan resolves to 120, i.e.
    the pre-D6 behaviour. A limit of 0 or less disables the guard.
    """
    return resolve_rate_limit(
        session, business_id=business_id, scope="MCP_TOOLS",
        default_limit=_DEFAULT_RATE_PER_MINUTE,
    )


def _audit_call(
    session: Session,
    *,
    principal: AuthenticatedPrincipal,
    business_id: UUID,
    tool_name: str,
    outcome: str,
) -> None:
    """One AuditEvent per tool call (flush-only; the API layer
    owns the commit). The summary names the tool + outcome only —
    no arguments, no record data, no secrets."""
    _service_audit(
        session,
        business_id=business_id,
        principal=principal,
        action=AUDIT_ACTION,
        target_type="business",
        target_id=business_id,
        summary=f"MCP tool {tool_name}: {outcome}",
    )
    session.flush()


def _default_client_factory(session: Session, business_id: UUID) -> OdooClient:
    """The production connection path: gate + handshake + scan
    report through ``connect_business`` (exactly the sync's
    precondition), then a fresh client for the reads."""
    connect_business(session, business_id=business_id)
    return OdooClient(odoo_connection_config(session, business_id=business_id))


def _open_client(
    session: Session,
    *,
    business_id: UUID,
    client_factory: ClientFactory | None,
) -> OdooClient:
    """Resolve the business's Odoo client with the handshake
    BEFORE any data read. An injected client (tests, the eval
    runner) is handshaken here — mirroring ``sync_business``,
    which handshakes injected clients itself."""
    try:
        if client_factory is not None:
            if not odoo_link_enabled(session, business_id=business_id):
                raise OdooLinkDisabledError(
                    "the Odoo link is not enabled for this business "
                    "(setting 'odoo.link' is off)"
                )
            client = client_factory(session, business_id)
            client.handshake()
            return client
        return _default_client_factory(session, business_id)
    except OdooLinkDisabledError as exc:
        raise McpProtocolError(ERR_LINK_DISABLED, str(exc)) from exc
    except OdooNotConfiguredError as exc:
        raise McpProtocolError(ERR_NOT_CONFIGURED, str(exc)) from exc
    except OdooContractError as exc:
        raise McpProtocolError(ERR_CONTRACT, str(exc)) from exc
    except (OdooAuthError, OdooUnavailableError) as exc:
        raise McpProtocolError(ERR_UNAVAILABLE, str(exc)) from exc
    except OdooError as exc:
        # Any other connector failure at connect time (e.g. the
        # instance lacks a contracted module, so fields_get faults)
        # is an availability problem with a human message — never a
        # bare internal error.
        raise McpProtocolError(ERR_UNAVAILABLE, str(exc)) from exc


def _call_tool(
    session: Session,
    *,
    principal: AuthenticatedPrincipal,
    business_id: UUID,
    params: object,
    client_factory: ClientFactory | None,
    registry: dict[str, ToolSpec],
) -> dict:
    """Execute one tools/call under the full guard chain. Returns
    the JSON-RPC result object; protocol-level refusals raise
    McpProtocolError; tool-level failures return isError results."""
    if not isinstance(params, dict):
        raise McpProtocolError(
            ERR_INVALID_PARAMS, "tools/call params must be an object"
        )
    name = params.get("name")
    if not isinstance(name, str) or not name:
        raise McpProtocolError(
            ERR_INVALID_PARAMS, "tools/call requires a tool 'name'"
        )
    spec = registry.get(name)
    if spec is None:
        raise McpProtocolError(ERR_INVALID_PARAMS, f"unknown tool '{name}'")
    arguments = params.get("arguments") or {}
    if not isinstance(arguments, dict):
        raise McpProtocolError(
            ERR_INVALID_PARAMS, f"tool '{name}': 'arguments' must be an object"
        )
    # Guard 1 — the per-tool role (permission matrix).
    if spec.owner_only:
        try:
            authorize_membership(
                session,
                principal=principal,
                business_id=business_id,
                allowed_roles={MembershipRole.OWNER},
            )
        except AuthorizationError as exc:
            raise McpProtocolError(ERR_FORBIDDEN, str(exc)) from exc
    # Guard 2 — the master switch (DEFAULT OFF; the designed
    # dormant state, not a failure).
    if not is_feature_enabled(session, business_id=business_id, feature_key=MCP_FEATURE_KEY):
        _audit_call(session, principal=principal, business_id=business_id,
                    tool_name=name, outcome="refused: mcp disabled")
        raise McpProtocolError(
            ERR_MCP_DISABLED,
            "the MCP server is not enabled for this business "
            "(setting 'mcp.enabled' is off)",
        )
    # Guard 3 — the per-business rate guard (D6: per-plan, same
    # resolution as the REST surfaces; flat 120 until the owner
    # sets plan numbers). One MCP tool call spends one unit of the
    # business's budget, like one API call.
    limit = _rate_limit_per_minute(session, business_id=business_id)
    if limit > 0:
        allowed, _retry = _LIMITER.check(
            f"mcp:{business_id}", limit, _RATE_WINDOW_SECONDS
        )
        if not allowed:
            _audit_call(session, principal=principal, business_id=business_id,
                        tool_name=name, outcome="refused: rate limited")
            raise McpProtocolError(
                ERR_RATE_LIMITED,
                f"MCP tool rate limit reached for this business "
                f"({limit} calls per minute); try again shortly",
            )
    # Guard 4 + handshake — inside _open_client (link gate first).
    try:
        client = _open_client(session, business_id=business_id,
                              client_factory=client_factory)
    except McpProtocolError as exc:
        _audit_call(session, principal=principal, business_id=business_id,
                    tool_name=name, outcome=f"refused: {exc.message}")
        raise
    # The call itself: tool-level failures are isError results.
    try:
        structured = spec.handler(client, arguments)
    except (mcp_tools.McpToolError, OdooError, ValueError) as exc:
        _audit_call(session, principal=principal, business_id=business_id,
                    tool_name=name, outcome=f"error: {exc}")
        return {
            "content": [{"type": "text", "text": str(exc)}],
            "isError": True,
        }
    _audit_call(session, principal=principal, business_id=business_id,
                tool_name=name, outcome="ok")
    return {
        "content": [
            {
                "type": "text",
                "text": json.dumps(structured, ensure_ascii=False, sort_keys=True),
            }
        ],
        "structuredContent": structured,
        "isError": False,
    }


def dispatch_rpc(
    session: Session,
    *,
    principal: AuthenticatedPrincipal,
    business_id: UUID,
    payload: object,
    server_version: str = "1.17.0",
    client_factory: ClientFactory | None = None,
    registry: dict[str, ToolSpec] | None = None,
) -> tuple[int, dict | None]:
    """Dispatch one decoded JSON-RPC payload.

    Returns ``(http_status, body)``; ``body`` is None for
    notifications (HTTP 202, no response — notifications are
    acknowledged, never executed). Membership authorization is
    the HTTP layer's job and has already passed when this runs.
    """
    tools = registry if registry is not None else TOOL_REGISTRY
    if isinstance(payload, list):
        return 200, _error_body(
            None, ERR_INVALID_REQUEST,
            "batch requests are not supported; send one request per call",
        )
    if not isinstance(payload, dict):
        return 200, _error_body(
            None, ERR_INVALID_REQUEST, "request body must be a JSON-RPC object"
        )
    method = payload.get("method")
    request_id = payload.get("id")
    if not isinstance(method, str) or not method:
        # Not a valid request object at all (a notification must at
        # least carry a method) — a designed invalid-request error.
        return 200, _error_body(
            request_id, ERR_INVALID_REQUEST, "request requires a 'method'"
        )
    if "id" not in payload:
        # A notification: acknowledged, never executed, no response.
        return 202, None
    try:
        if method == "initialize":
            requested = (payload.get("params") or {}).get("protocolVersion")
            result = {
                "protocolVersion": requested or DEFAULT_PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": SERVER_NAME, "version": server_version},
            }
            return 200, _result_body(request_id, result)
        if method == "ping":
            return 200, _result_body(request_id, {})
        if method == "tools/list":
            if not is_feature_enabled(
                session, business_id=business_id, feature_key=MCP_FEATURE_KEY
            ):
                raise McpProtocolError(
                    ERR_MCP_DISABLED,
                    "the MCP server is not enabled for this business "
                    "(setting 'mcp.enabled' is off)",
                )
            return 200, _result_body(
                request_id,
                {"tools": [spec.as_dict() for spec in tools.values()]},
            )
        if method == "tools/call":
            result = _call_tool(
                session,
                principal=principal,
                business_id=business_id,
                params=payload.get("params"),
                client_factory=client_factory,
                registry=tools,
            )
            return 200, _result_body(request_id, result)
        raise McpProtocolError(
            ERR_METHOD_NOT_FOUND, f"method '{method}' is not supported"
        )
    except McpProtocolError as exc:
        return 200, _error_body(request_id, exc.code, exc.message)
    except Exception:
        logger.exception("MCP dispatch failed")
        return 200, _error_body(
            request_id, ERR_INTERNAL, "internal error in the MCP server"
        )
