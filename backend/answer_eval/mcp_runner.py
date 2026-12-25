"""MCP golden-set runner for EVL-043 (Phase 2 task D4).

Drives golden cases through the REAL MCP endpoint
(``POST /api/v1/businesses/{id}/mcp``) — principal, membership,
master switch, rate guard, audit and dispatch all live — against
a fake Odoo client seeded with the D4 study's verified demo
facts (``hasso_demo``: 4 customers, 9 invoices + 4 credit notes,
INV/2026/00002 = 46,250 with its two product lines). No network,
no live instance, no provider key: the fake replaces only the
transport, exactly like the connector tests' fakes. The LIVE
acceptance against the real demo instance is a separate,
manually verified step (its evidence rides in the D4 PR body);
this runner is the deterministic CI gate at a 100% threshold.

Scoring per case (all must hold):
- the JSON-RPC result's ``isError`` equals the expected flag;
- every ``contains`` substring appears in the tool result text;
- no ``not_contains`` substring appears in it.
"""
from __future__ import annotations

import json
from contextlib import contextmanager
from pathlib import Path
from uuid import UUID

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from answer_eval import runner as chat_runner
from answer_eval import seed
from app.main import app
from app.models import (
    Base, BusinessMembership, BusinessSetting, MembershipRole,
    PlatformPlan, PlatformPlanFeature, PlatformPlanLimit,
)
from app.odoo_client import ScanReport
from app.security import AuthenticatedPrincipal

#: Default regression-gate threshold: every golden case must pass.
DEFAULT_THRESHOLD = 100

_GOLDEN_PATH = Path(__file__).resolve().parent / "golden_mcp.json"


# -- the fake Odoo transport, seeded with the study's facts -------


def _partner(row_id, name, *, rank, email=None, parent=False, **extra):
    row = {
        "id": row_id, "name": name, "email": email, "phone": None,
        "street": None, "street2": None, "city": None, "zip": None,
        "state_id": False, "country_id": False, "comment": None,
        "active": True, "vat": None, "company_id": [1, "YourCompany"],
        "parent_id": parent, "child_ids": [], "type": "contact",
        "ref": None, "customer_rank": rank, "supplier_rank": 0,
        "is_company": True, "company_type": "company",
        "create_date": "2026-11-01 09:00:00",
        "write_date": "2026-11-20 09:00:00",
    }
    row.update(extra)
    return row


def _move(row_id, name, move_type, *, partner, total, date="2026-11-28",
          untaxed=None, tax=0.0, signed_total=None, lines=(), currency=(1, "USD")):
    return {
        "id": row_id, "name": name, "move_type": move_type,
        "state": "posted", "payment_state": "not_paid",
        "partner_id": [partner[0], partner[1]],
        "invoice_date": date, "invoice_date_due": "2026-11-30",
        "currency_id": list(currency),
        "amount_untaxed": total if untaxed is None else untaxed,
        "amount_tax": tax, "amount_total": total,
        "amount_untaxed_signed": (total if untaxed is None else untaxed)
        if signed_total is None else signed_total + tax,
        "amount_tax_signed": tax if signed_total is None else 0.0,
        "amount_total_signed": total if signed_total is None else signed_total,
        "amount_residual": total, "narration": None,
        "invoice_origin": None, "ref": None,
        "company_id": [1, "YourCompany"],
        "invoice_line_ids": list(lines), "reversed_entry_id": False,
        "create_date": "2026-11-28 10:00:00",
        "write_date": "2026-11-28 10:00:00",
    }


def demo_rows() -> tuple[list[dict], list[dict], list[dict]]:
    """(partners, moves, lines) mirroring the D4 study's live
    reads on hasso_demo (sections 2-3 of d4-odoo-study.md)."""
    acme = (9, "Acme Corporation")
    openwood = (12, "OpenWood")
    lightsup = (13, "LightsUp")
    azure = (15, "Azure Interior")
    partners = [
        _partner(9, "Acme Corporation", rank=14,
                 email="info@acme.example", phone="+1-555-0109",
                 street="100 Main St", city="Pleasant Hill", zip="94523",
                 state_id=[5, "California"], country_id=[1, "United States"],
                 comment="<p>Key account</p>", vat="US123456789"),
        _partner(12, "OpenWood", rank=8, email="contact@openwood.example",
                 phone="+1-555-0112", city="Springfield"),
        _partner(13, "LightsUp", rank=2, email="hello@lightsup.example",
                 phone="+1-555-0113", city="Podgorica"),
        _partner(15, "Azure Interior", rank=6,
                 email="team@azure.example", phone="+1-555-0115",
                 city="Austin"),
        # A child contact (folds under its parent — never listed as
        # a customer) and a supplier-only partner (rank 0).
        _partner(21, "Acme Billing Contact", rank=3,
                 email="billing@acme.example", parent=[9, "Acme Corporation"],
                 is_company=False, company_type="person"),
        _partner(30, "Supply Depot", rank=0,
                 email="sales@supply.example", supplier_rank=5),
    ]
    moves = [
        _move(2, "INV/2026/00002", "out_invoice", partner=acme,
              total=46250.0, untaxed=41750.0, tax=4500.0, lines=[101, 102, 104]),
        _move(8, "INV/2026/00008", "out_invoice", partner=lightsup,
              total=750.0, date="2026-11-30", lines=[103]),
        _move(21, "INV/2026/00001", "out_invoice", partner=openwood, total=12500.0),
        _move(22, "INV/2026/00003", "out_invoice", partner=azure, total=8900.0),
        _move(23, "INV/2026/00004", "out_invoice", partner=acme, total=15200.0),
        _move(24, "INV/2026/00005", "out_invoice", partner=lightsup, total=4300.0),
        _move(25, "INV/2026/00006", "out_invoice", partner=openwood, total=26750.0),
        _move(26, "INV/2026/00007", "out_invoice", partner=azure, total=9800.0),
        _move(27, "INV/2026/00009", "out_invoice", partner=acme, total=6100.0),
        # Credit notes: UNSIGNED totals positive, the sign lives
        # only in the *_signed fields (the study's proven trap).
        _move(41, "RINV/2026/00001", "out_refund", partner=acme,
              total=20375.0, signed_total=-20375.0),
        _move(42, "RINV/2026/00002", "out_refund", partner=openwood,
              total=31750.0, signed_total=-31750.0),
        _move(43, "RINV/2026/00003", "out_refund", partner=azure,
              total=20000.0, signed_total=-20000.0),
        _move(44, "RINV/2026/00004", "out_refund", partner=lightsup,
              total=11750.0, signed_total=-11750.0),
    ]
    lines = [
        {"id": 101, "name": "Four-Person Desk",
         "product_id": [55, "[DESK-4] Four-Person Desk"], "quantity": 5.0,
         "price_unit": 2350.0, "price_subtotal": 11750.0,
         "price_total": 11750.0, "discount": 0.0, "tax_ids": [],
         "display_type": "product", "move_id": [2, "INV/2026/00002"]},
        {"id": 102, "name": "Two-Seat Sofa (Linen)\nTwo-Seater Sofa",
         "product_id": [56, "[SOFA-2] Two-Seat Sofa"], "quantity": 20.0,
         "price_unit": 1500.0, "price_subtotal": 30000.0,
         "price_total": 34500.0, "discount": 0.0, "tax_ids": [1],
         "display_type": "product", "move_id": [2, "INV/2026/00002"]},
        {"id": 103, "name": "Desk Lamp",
         "product_id": [57, "[LAMP-1] Desk Lamp"], "quantity": 15.0,
         "price_unit": 50.0, "price_subtotal": 750.0,
         "price_total": 750.0, "discount": 0.0, "tax_ids": [],
         "display_type": "product", "move_id": [8, "INV/2026/00008"]},
        {"id": 104, "name": "Furniture",
         "product_id": False, "quantity": 0.0, "price_unit": 0.0,
         "price_subtotal": 0.0, "price_total": 0.0, "discount": 0.0,
         "tax_ids": [], "display_type": "line_section",
         "move_id": [2, "INV/2026/00002"]},
    ]
    return partners, moves, lines


def _leaf_matches(row: dict, leaf: tuple) -> bool:
    field, operator, expected = leaf
    value = row.get(field)
    if isinstance(value, list) and len(value) == 2 and isinstance(value[0], int):
        value = value[0]  # many2one compares by id
    if operator == "=":
        if expected is False:
            return value in (False, None)
        return value == expected
    if operator == "!=":
        return value != expected
    if operator == ">":
        return value is not None and value > expected
    if operator == ">=":
        return value is not None and value >= expected
    if operator == "<=":
        return value is not None and value <= expected
    if operator == "in":
        return value in expected
    if operator == "ilike":
        return isinstance(value, str) and str(expected).lower() in value.lower()
    raise AssertionError(f"fake Odoo: unsupported operator {operator!r}")


def _domain_matches(row: dict, domain: list) -> bool:
    """Evaluate the prefix-notation domains mcp_tools builds."""
    tokens = list(domain)

    def parse(index: int):
        token = tokens[index]
        if token in ("|", "&"):
            left, index = parse(index + 1)
            right, index = parse(index)
            return (left or right) if token == "|" else (left and right), index
        return _leaf_matches(row, token), index + 1

    if not tokens:
        return True
    result, _next = parse(0)
    # Remaining top-level leaves are implicit ANDs.
    index = _next
    while index < len(tokens):
        value, index = parse(index)
        result = result and value
    return result


class FakeMcpOdoo:
    """In-memory Odoo for the MCP eval + acceptance-shaped tests:
    handshake + search_count/search_read/read over the demo rows."""

    def __init__(self, partners, moves, lines):
        self.partners = {row["id"]: row for row in partners}
        self.moves = {row["id"]: row for row in moves}
        self.lines = {row["id"]: row for row in lines}
        self.calls: list = []

    def handshake(self):
        self.calls.append(("handshake",))
        return ScanReport(
            instance_url="http://odoo.example:8069", database="hasso_demo",
            server_version="19.0-20261129", contract_version="eval",
            scanned_at="2026-11-30T00:00:00+00:00", models={}, deviations=(),
        )

    def _table(self, model: str) -> dict:
        return {
            "res.partner": self.partners,
            "account.move": self.moves,
            "account.move.line": self.lines,
        }[model]

    def execute_kw(self, model, method, args, kwargs):
        self.calls.append((model, method))
        table = self._table(model)
        if method == "search_count":
            domain = args[0] if args else []
            return sum(1 for row in table.values() if _domain_matches(row, domain))
        if method == "search_read":
            domain = args[0] if args else []
            fields = kwargs.get("fields") or []
            rows = [row for row in table.values() if _domain_matches(row, domain)]
            rows.sort(key=lambda row: row["id"])
            offset = kwargs.get("offset") or 0
            limit = kwargs.get("limit")
            rows = rows[offset:] if limit is None else rows[offset:offset + limit]
            return [
                {key: row.get(key) for key in ["id", *fields]} for row in rows
            ]
        if method == "read":
            ids = args[0] if args else []
            fields = (kwargs or {}).get("fields") or []
            return [
                {key: table[row_id].get(key) for key in ["id", *fields]}
                for row_id in ids
                if row_id in table
            ]
        raise AssertionError(f"fake Odoo: method {method!r} is not a read")


def load_golden_mcp(path: Path | None = None) -> list[dict]:
    """Load + validate the MCP golden set. Fail-closed, like the
    chat golden loader."""
    with (path or _GOLDEN_PATH).open(encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict) or data.get("version") != 1:
        raise ValueError("MCP golden set must be a version-1 object")
    cases = data["cases"]
    if not isinstance(cases, list) or not cases:
        raise ValueError("MCP golden set must contain a non-empty cases list")
    ids = [case["id"] for case in cases]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate MCP golden case id")
    for case in cases:
        if not isinstance(case.get("tool"), str) or not case["tool"]:
            raise ValueError(f"MCP golden case {case.get('id')}: tool required")
        if not isinstance(case.get("arguments"), dict):
            raise TypeError(f"MCP golden case {case['id']}: arguments must be an object")
        if case.get("role") not in ("owner", "staff"):
            raise ValueError(f"MCP golden case {case['id']}: role must be owner|staff")
        expects = case.get("expects")
        if not isinstance(expects, dict):
            raise TypeError(f"MCP golden case {case['id']}: expects must be an object")
        if not isinstance(expects.get("is_error"), bool):
            raise TypeError(f"MCP golden case {case['id']}: expects.is_error required")
        for key in ("contains", "not_contains"):
            values = expects.get(key, [])
            if not isinstance(values, list) or not all(
                isinstance(item, str) and item for item in values
            ):
                raise ValueError(
                    f"MCP golden case {case['id']}: expects.{key} must be strings"
                )
    return cases


@contextmanager
def mcp_eval_client():
    """A TestClient on a fresh in-memory DB with the MCP surface
    fully wired to the fake Odoo: business created through the
    API, ``mcp.enabled`` + ``odoo.link`` settings seeded, a staff
    membership added, and ``app.state.mcp_client_factory``
    returning the fake. Yields ``(client, business_id, subject)``."""
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    previous_factory = getattr(app.state, "session_factory", None)
    previous_resolver = getattr(app.state, "principal_resolver", None)
    previous_mcp_factory = getattr(app.state, "mcp_client_factory", None)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    app.state.session_factory = factory
    subject = {"value": seed.OWNER}
    app.state.principal_resolver = lambda request: AuthenticatedPrincipal(subject["value"])
    # The MCP eval database explicitly configures its own published 14-day trial plan.
    with factory() as session:
        plan = PlatformPlan(
            plan_key="mcp-eval-default-trial", version=1,
            name_ar="خطة تقييم MCP", name_en="MCP Eval Trial",
            status="published", is_default_trial=True,
            created_by_subject="mcp-eval-admin", updated_by_subject="mcp-eval-admin",
        )
        session.add(plan)
        session.flush()
        session.add(PlatformPlanLimit(
            plan_id=plan.id, limit_key="whatsapp.trial_days", limit_value=14,
        ))
        session.add(PlatformPlanFeature(
            plan_id=plan.id, feature_key="mcp", enabled=True,
        ))
        session.commit()
    fake = FakeMcpOdoo(*demo_rows())
    app.state.mcp_client_factory = lambda session, business_id: fake
    client = TestClient(app)
    try:
        business_id = chat_runner.make_business(client, "MCP Eval Shop")
        with factory() as session:
            session.add_all([
                BusinessSetting(business_id=business_id,
                                setting_key="mcp.enabled", setting_value="true"),
                BusinessSetting(business_id=business_id,
                                setting_key="odoo.link", setting_value="true"),
                BusinessMembership(business_id=business_id,
                                   user_subject=seed.STAFF,
                                   role=MembershipRole.STAFF),
            ])
            session.commit()
        yield client, business_id, subject
    finally:
        if previous_factory is None:
            if hasattr(app.state, "session_factory"):
                del app.state.session_factory
        else:
            app.state.session_factory = previous_factory
        if previous_resolver is None:
            if hasattr(app.state, "principal_resolver"):
                del app.state.principal_resolver
        else:
            app.state.principal_resolver = previous_resolver
        if previous_mcp_factory is None:
            if hasattr(app.state, "mcp_client_factory"):
                del app.state.mcp_client_factory
        else:
            app.state.mcp_client_factory = previous_mcp_factory
        engine.dispose()


def call_tool(client: TestClient, business_id: UUID, tool: str,
              arguments: dict) -> dict:
    """Call one tool through the real MCP endpoint; returns the
    JSON-RPC result object."""
    response = client.post(
        f"/api/v1/businesses/{business_id}/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": tool, "arguments": arguments},
        },
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert "result" in payload, payload
    return payload["result"]


def score_mcp_case(case: dict, result: dict) -> list[str]:
    """Score one executed case; returns the failures (empty = pass)."""
    failures: list[str] = []
    expects = case["expects"]
    if bool(result.get("isError")) != expects["is_error"]:
        failures.append(
            f"isError is {result.get('isError')!r}, expected {expects['is_error']!r}"
        )
    content = result.get("content") or []
    text = content[0].get("text", "") if content else ""
    for needle in expects.get("contains", []):
        if needle not in text:
            failures.append(f"result is missing {needle!r}")
    for needle in expects.get("not_contains", []):
        if needle in text:
            failures.append(f"result must not contain {needle!r}")
    return failures


def run_cases(cases: list[dict], *, threshold: int = DEFAULT_THRESHOLD) -> dict:
    """Run every case and return the summary (rate + per-case results)."""
    results = []
    with mcp_eval_client() as (client, business_id, subject):
        for case in cases:
            subject["value"] = (
                seed.STAFF if case.get("role") == "staff" else seed.OWNER
            )
            try:
                result = call_tool(
                    client, business_id, case["tool"], case.get("arguments") or {}
                )
            except Exception as exc:  # noqa: BLE001 - a failed case fails the gate
                results.append({
                    "id": case["id"], "passed": False,
                    "failures": [f"MCP call failed: {exc}"], "answer": "",
                })
                continue
            failures = score_mcp_case(case, result)
            content = result.get("content") or []
            results.append({
                "id": case["id"],
                "passed": not failures,
                "failures": failures,
                "answer": content[0].get("text", "") if content else "",
            })
    passed = sum(1 for item in results if item["passed"])
    total = len(results)
    rate = (100 * passed // total) if total else 100
    return {
        "total": total,
        "passed": passed,
        "failed": total - passed,
        "rate": rate,
        "threshold": threshold,
        "gate": "PASS" if rate >= threshold else "FAIL",
        "results": results,
    }


def print_report(summary: dict) -> None:
    """Print a one-line-per-case report plus the gate verdict."""
    for item in summary["results"]:
        mark = "PASS" if item["passed"] else "FAIL"
        detail = "" if item["passed"] else " — " + "; ".join(item["failures"])
        print(f"[{mark}] {item['id']}{detail}")
    print(
        f"\nMCP EVAL GATE: {summary['gate']} — "
        f"{summary['passed']}/{summary['total']} passed "
        f"({summary['rate']}%, threshold {summary['threshold']}%)"
    )
