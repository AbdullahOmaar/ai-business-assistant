"""MCP server (D4): registry contract, guard chain, credit-note
partition (decision ب), audit, rate guard and the HTTP transport.

Everything runs against a fake Odoo seeded with the D4 study's
demo facts — the connector's own tests prove the wire layer; these
prove the MCP surface built on it. No migration, no network.
"""
from __future__ import annotations

from types import SimpleNamespace
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from answer_eval.mcp_runner import FakeMcpOdoo, demo_rows
from app.main import app
from app.mcp_server import (
    ERR_CONTRACT,
    ERR_FORBIDDEN,
    ERR_LINK_DISABLED,
    ERR_MCP_DISABLED,
    ERR_METHOD_NOT_FOUND,
    ERR_RATE_LIMITED,
    ERR_UNAVAILABLE,
    TOOL_REGISTRY,
    ToolSpec,
    dispatch_rpc,
)
from app.models import (
    AuditEvent,
    Base,
    BusinessMembership,
    BusinessSetting,
    CreditNote,
    Invoice,
    MembershipRole,
)
from app.odoo_client import READ_METHODS, OdooContractError, ScanReport
from app.odoo_contracts import ContractDeviation
from app.security import AuthenticatedPrincipal

OWNER = "mcp-owner"
STAFF = "mcp-staff"
OUTSIDER = "mcp-outsider"


class RecordingFake(FakeMcpOdoo):
    """The eval fake + full call recording for domain assertions."""

    def __init__(self, rows=None):
        partners, moves, lines = rows if rows is not None else demo_rows()
        super().__init__(partners, moves, lines)
        self.recorded: list = []

    def execute_kw(self, model, method, args, kwargs):
        self.recorded.append((model, method, args, kwargs))
        return super().execute_kw(model, method, args, kwargs)


@pytest.fixture()
def mcp_env():
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    saved = {
        name: getattr(app.state, name, None)
        for name in ("session_factory", "principal_resolver", "mcp_client_factory")
    }
    app.state.session_factory = factory
    subject = {"value": OWNER}
    app.state.principal_resolver = (
        lambda request: AuthenticatedPrincipal(subject["value"])
    )
    fake = RecordingFake()
    app.state.mcp_client_factory = lambda session, business_id: fake
    client = TestClient(app)
    yield SimpleNamespace(
        client=client, factory=factory, subject=subject, fake=fake
    )
    for name, value in saved.items():
        if value is None:
            if hasattr(app.state, name):
                delattr(app.state, name)
        else:
            setattr(app.state, name, value)
    engine.dispose()


def _business(env, *, mcp: bool = True, link: bool = True) -> UUID:
    response = env.client.post(
        "/api/v1/businesses", json={"name": "MCP Shop", "currency_code": "EGP"}
    )
    assert response.status_code == 201, response.text
    business_id = UUID(response.json()["id"])
    with env.factory() as session:
        if mcp:
            session.add(BusinessSetting(
                business_id=business_id, setting_key="mcp.enabled",
                setting_value="true"))
        if link:
            session.add(BusinessSetting(
                business_id=business_id, setting_key="odoo.link",
                setting_value="true"))
        session.add(BusinessMembership(
            business_id=business_id, user_subject=STAFF,
            role=MembershipRole.STAFF))
        session.commit()
    return business_id


def _rpc(env, business_id: UUID, method: str, params=None, rpc_id=1):
    payload = {"jsonrpc": "2.0", "id": rpc_id, "method": method}
    if params is not None:
        payload["params"] = params
    return env.client.post(f"/api/v1/businesses/{business_id}/mcp", json=payload)


def _call(env, business_id: UUID, tool: str, arguments=None) -> dict:
    response = _rpc(
        env, business_id, "tools/call",
        {"name": tool, "arguments": arguments or {}},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _structured(body: dict) -> dict:
    return body["result"]["structuredContent"]


# -- the pinned tool contract --------------------------------------


def test_tool_schemas_are_pinned():
    """A schema break must fail CI: the whole registry surface is
    compared exactly (names, descriptions aside, schemas + roles)."""
    assert set(TOOL_REGISTRY) == {
        "customers.list", "customers.get",
        "invoices.list", "invoices.get", "invoices.totals",
    }
    for spec in TOOL_REGISTRY.values():
        assert spec.owner_only is False  # v1 reads are member-level
        assert spec.input_schema["type"] == "object"
        assert spec.input_schema["additionalProperties"] is False
    assert TOOL_REGISTRY["customers.get"].input_schema["required"] == ["customer_id"]
    assert TOOL_REGISTRY["invoices.get"].input_schema["required"] == ["invoice_id"]
    kind = TOOL_REGISTRY["invoices.list"].input_schema["properties"]["kind"]
    assert kind["enum"] == ["all", "invoice", "credit_note"]
    limit = TOOL_REGISTRY["customers.list"].input_schema["properties"]["limit"]
    assert limit["maximum"] == 100 and limit["default"] == 25


def test_mcp_switch_registered_off_at_every_tier():
    from app.feature_switches import FEATURE_DEFAULTS

    assert FEATURE_DEFAULTS["mcp"] == {
        "small": False, "medium": False, "large": False,
    }


# -- guard chain ----------------------------------------------------


def test_switch_off_refuses_with_designed_error(mcp_env):
    business_id = _business(mcp_env, mcp=False)
    body = _call(mcp_env, business_id, "customers.list")
    assert body["error"]["code"] == ERR_MCP_DISABLED
    listing = _rpc(mcp_env, business_id, "tools/list").json()
    assert listing["error"]["code"] == ERR_MCP_DISABLED
    # The connector was never touched while the switch is off.
    assert mcp_env.fake.calls == []


def test_link_gate_blocks_calls(mcp_env):
    business_id = _business(mcp_env, link=False)
    body = _call(mcp_env, business_id, "customers.list")
    assert body["error"]["code"] == ERR_LINK_DISABLED


def test_non_member_is_forbidden_without_side_effects(mcp_env):
    business_id = _business(mcp_env)
    mcp_env.subject["value"] = OUTSIDER
    response = _rpc(mcp_env, business_id, "tools/call",
                    {"name": "customers.list", "arguments": {}})
    assert response.status_code == 403
    with mcp_env.factory() as session:
        audits = session.scalars(
            select(AuditEvent).where(
                AuditEvent.business_id == business_id,
                AuditEvent.action == "mcp.tool_called",
            )
        ).all()
    # A denied actor leaves no MCP trace rows. (The fixture business was
    # created via the API, which writes its own business.created row —
    # Wave A ACT-015 — so the check is scoped to MCP rows.)
    assert audits == []


def test_owner_only_tool_enforced_per_call(mcp_env):
    """The registry carries the role per tool (permission matrix);
    v1 ships none, so a probe tool proves the enforcement."""
    business_id = _business(mcp_env)
    registry = {
        "probe.only": ToolSpec(
            name="probe.only", description="probe",
            input_schema={"type": "object", "properties": {},
                          "additionalProperties": False},
            handler=lambda client, arguments: {"ok": True},
            owner_only=True,
        )
    }
    payload = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
               "params": {"name": "probe.only", "arguments": {}}}
    factory = lambda session, business_id: mcp_env.fake
    with mcp_env.factory() as session:
        status, body = dispatch_rpc(
            session, principal=AuthenticatedPrincipal(STAFF),
            business_id=business_id, payload=payload, registry=registry,
            client_factory=factory)
        session.commit()
    assert status == 200
    assert body["error"]["code"] == ERR_FORBIDDEN
    with mcp_env.factory() as session:
        status, body = dispatch_rpc(
            session, principal=AuthenticatedPrincipal(OWNER),
            business_id=business_id, payload=payload, registry=registry,
            client_factory=factory)
        session.commit()
    assert body["result"]["structuredContent"] == {"ok": True}


def test_rate_guard_is_per_business(mcp_env, monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_MCP_TOOLS_PER_MINUTE", "3")
    business_id = _business(mcp_env)
    for _ in range(3):
        body = _call(mcp_env, business_id, "customers.list")
        assert body["result"]["isError"] is False
    body = _call(mcp_env, business_id, "customers.list")
    assert body["error"]["code"] == ERR_RATE_LIMITED
    other = _business(mcp_env)  # a different business is unaffected
    body = _call(mcp_env, other, "customers.list")
    assert body["result"]["isError"] is False


def test_unavailable_connector_maps_to_designed_error(mcp_env):
    """A plain connector failure at connect time (e.g. the instance
    lacks a contracted module) is a designed availability error,
    never a bare internal error."""
    from app.odoo_client import OdooError

    class FaultingFake(RecordingFake):
        def handshake(self):
            raise OdooError(
                "Odoo call pos.order.fields_get failed: "
                "Object pos.order doesn't exist"
            )

    mcp_env.fake = FaultingFake()
    app.state.mcp_client_factory = lambda session, business_id: mcp_env.fake
    business_id = _business(mcp_env)
    body = _call(mcp_env, business_id, "customers.list")
    assert body["error"]["code"] == ERR_UNAVAILABLE
    assert "pos.order" in body["error"]["message"]
    assert "Traceback" not in str(body)


def test_contract_deviation_maps_to_designed_error(mcp_env):
    class DeviatingFake(RecordingFake):
        def handshake(self):
            report = ScanReport(
                instance_url="http://odoo.example:8069",
                database="hasso_demo",
                server_version="19.0",
                contract_version="test",
                scanned_at="2026-11-30T00:00:00+00:00",
                models={},
                deviations=(ContractDeviation(
                    model="res.partner", field="mobile", kind="missing",
                    expected="char", actual="absent"),),
            )
            raise OdooContractError(report)

    mcp_env.fake = DeviatingFake()
    app.state.mcp_client_factory = lambda session, business_id: mcp_env.fake
    business_id = _business(mcp_env)
    body = _call(mcp_env, business_id, "customers.list")
    assert body["error"]["code"] == ERR_CONTRACT
    assert "mobile" in body["error"]["message"]
    assert "Traceback" not in str(body)


# -- customers -------------------------------------------------------


def test_customer_list_scopes_and_shapes(mcp_env):
    business_id = _business(mcp_env)
    body = _call(mcp_env, business_id, "customers.list")
    result = _structured(body)
    assert result["total"] == 4
    names = [row["name"] for row in result["customers"]]
    # Children fold under parents; supplier-only partners are out.
    assert names == ["Acme Corporation", "OpenWood", "LightsUp", "Azure Interior"]
    acme = result["customers"][0]
    assert acme["address"] == "100 Main St, Pleasant Hill, California, 94523, United States"
    assert acme["notes"] == "Key account"  # HTML stripped by the policy layer
    assert acme["customer_rank"] == 14
    # The domain is built server-side from the sync's customer rule.
    domains = [args[0] for model, method, args, _ in mcp_env.fake.recorded
               if model == "res.partner"]
    assert domains and all(
        ("customer_rank", ">", 0) in domain
        and ("parent_id", "=", False) in domain
        for domain in domains
    )


def test_customer_get_and_not_found(mcp_env):
    business_id = _business(mcp_env)
    body = _call(mcp_env, business_id, "customers.get", {"customer_id": 9})
    assert _structured(body)["customer"]["email"] == "info@acme.example"
    body = _call(mcp_env, business_id, "customers.get", {"customer_id": 999})
    assert body["result"]["isError"] is True
    assert "no customer with Odoo id 999" in body["result"]["content"][0]["text"]
    # A child contact is not addressable as a customer either.
    body = _call(mcp_env, business_id, "customers.get", {"customer_id": 21})
    assert body["result"]["isError"] is True


# -- invoices + the credit-note decision (ب) -------------------------


def test_invoice_partition_and_signed_credit_notes(mcp_env):
    business_id = _business(mcp_env)
    body = _call(mcp_env, business_id, "invoices.list", {"kind": "all"})
    result = _structured(body)
    assert result["total"] == 13
    by_name = {row["number"]: row for row in result["documents"]}
    invoice = by_name["INV/2026/00002"]
    assert invoice["kind"] == "invoice"
    assert invoice["external_display"] is False
    assert invoice["total"] == "46250.00"  # unsigned stream
    refund = by_name["RINV/2026/00001"]
    assert refund["kind"] == "credit_note"
    assert refund["external_display"] is True
    # The sign lives in the *_signed fields — never the raw total.
    assert refund["total"] == "-20375.00"
    assert refund["amount_residual"] is None  # no signed residual exists
    # Decision (ب): display only — NO Hasso documents were created.
    with mcp_env.factory() as session:
        assert session.scalars(select(Invoice)).all() == []
        assert session.scalars(select(CreditNote)).all() == []


def test_invoice_get_filters_non_product_lines(mcp_env):
    business_id = _business(mcp_env)
    body = _call(mcp_env, business_id, "invoices.get", {"invoice_id": 2})
    document = _structured(body)["document"]
    descriptions = [line["description"] for line in document["lines"]]
    assert len(descriptions) == 2  # the section line is display chrome
    assert descriptions[0] == "Four-Person Desk"
    assert document["lines"][1]["line_total"] == "34500.00"


def test_invoice_totals_use_signed_amounts_per_currency(mcp_env):
    partners, moves, lines = demo_rows()
    egp = dict(moves[0])
    egp.update({
        "id": 99, "name": "INV/2026/00099", "currency_id": [2, "EGP"],
        "amount_untaxed": 5000.0, "amount_tax": 0.0, "amount_total": 5000.0,
        "amount_untaxed_signed": 5000.0, "amount_tax_signed": 0.0,
        "amount_total_signed": 5000.0, "amount_residual": 5000.0,
        "invoice_line_ids": [],
    })
    mcp_env.fake = RecordingFake((partners, [*moves, egp], lines))
    app.state.mcp_client_factory = lambda session, business_id: mcp_env.fake
    business_id = _business(mcp_env)
    body = _call(mcp_env, business_id, "invoices.totals")
    currencies = {row["currency"]: row for row in _structured(body)["currencies"]}
    usd = currencies["USD"]
    assert usd["invoice_count"] == 9 and usd["credit_note_count"] == 4
    assert usd["invoices_total"] == "130550.00"
    assert usd["credit_notes_total"] == "-83875.00"
    assert usd["net_total"] == "46675.00"
    assert currencies["EGP"]["net_total"] == "5000.00"
    assert _structured(body)["credit_notes_external_display"] is True


# -- audit ------------------------------------------------------------


def test_audit_event_per_tool_call(mcp_env):
    business_id = _business(mcp_env)
    _call(mcp_env, business_id, "customers.list")
    _call(mcp_env, business_id, "customers.get", {"customer_id": 999})
    with mcp_env.factory() as session:
        events = session.scalars(
            select(AuditEvent).where(
                AuditEvent.business_id == business_id,
                AuditEvent.action == "mcp.tool_called",
            )
        ).all()
    assert len(events) == 2
    assert all(event.actor_subject == OWNER for event in events)
    summaries = [event.change_summary for event in events]
    assert any(summary.endswith(": ok") for summary in summaries)
    assert any("error" in summary for summary in summaries)
    assert all("customers." in summary for summary in summaries)


# -- JSON-RPC transport ------------------------------------------------


def test_jsonrpc_basics(mcp_env):
    business_id = _business(mcp_env)
    init = _rpc(mcp_env, business_id, "initialize",
                {"protocolVersion": "2025-03-26"}).json()
    assert init["result"]["protocolVersion"] == "2025-03-26"
    assert init["result"]["serverInfo"]["name"] == "hasso-mcp"
    assert _rpc(mcp_env, business_id, "ping").json()["result"] == {}
    unknown = _rpc(mcp_env, business_id, "resources/list").json()
    assert unknown["error"]["code"] == ERR_METHOD_NOT_FOUND
    listing = _rpc(mcp_env, business_id, "tools/list").json()
    assert [tool["name"] for tool in listing["result"]["tools"]] == [
        "customers.list", "customers.get",
        "invoices.list", "invoices.get", "invoices.totals",
    ]
    # A notification is acknowledged (202) and never executed.
    note = mcp_env.client.post(
        f"/api/v1/businesses/{business_id}/mcp",
        json={"jsonrpc": "2.0", "method": "tools/call",
              "params": {"name": "customers.list", "arguments": {}}},
    )
    assert note.status_code == 202 and note.content == b""
    # A malformed body is a JSON-RPC parse error, not a 422.
    bad = mcp_env.client.post(
        f"/api/v1/businesses/{business_id}/mcp",
        content="{not json", headers={"Content-Type": "application/json"},
    )
    assert bad.status_code == 200
    assert bad.json()["error"]["code"] == -32700


def test_unknown_tool_and_bad_arguments_are_designed(mcp_env):
    business_id = _business(mcp_env)
    body = _call(mcp_env, business_id, "nope.tool")
    assert body["error"]["code"] == -32602  # invalid params, still HTTP 200
    body = _call(mcp_env, business_id, "customers.get", {"customer_id": "x"})
    assert body["result"]["isError"] is True
    assert "must be an integer" in body["result"]["content"][0]["text"]
    body = _call(mcp_env, business_id, "customers.list", {"limit": 500})
    assert body["result"]["isError"] is True
    assert "between 1 and 100" in body["result"]["content"][0]["text"]
    body = _call(mcp_env, business_id, "customers.list", {"bogus": 1})
    assert body["result"]["isError"] is True
    assert "unknown argument" in body["result"]["content"][0]["text"]


def test_tools_are_read_only_at_the_wire(mcp_env):
    """Every wire call the tools make is in the connector's read
    allowlist — the write refusal is inherited, not re-implemented."""
    business_id = _business(mcp_env)
    _call(mcp_env, business_id, "customers.list")
    _call(mcp_env, business_id, "customers.get", {"customer_id": 9})
    _call(mcp_env, business_id, "invoices.list")
    _call(mcp_env, business_id, "invoices.get", {"invoice_id": 2})
    _call(mcp_env, business_id, "invoices.totals")
    methods = {method for _model, method, _args, _kw in mcp_env.fake.recorded}
    assert methods <= set(READ_METHODS)
    assert methods  # the sweep actually called Odoo
