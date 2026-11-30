"""Odoo connector tests (Phase 3 task 3A-1).

Unit coverage for the handshake, the contract comparison, the
read-only guard, the per-business settings/switch, the scan-report
persistence and the money safety rules. The transport is a fake
ServerProxy pair, so the exact call sequence is assertable: a
contract failure must happen BEFORE any data method is called.
Live acceptance against the demo instance runs through
``scripts/odoo_scan.py`` (recorded in TASKS.md).
"""
from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

import app.odoo_client as odoo_client_module
from app.models import Base, Business, BusinessSetting
from app.odoo_client import (
    OdooAuthError,
    OdooClient,
    OdooConfig,
    OdooContractError,
    OdooError,
)
from app.odoo_contracts import MODEL_CONTRACTS
from app.odoo_money import (
    OdooMoneyError,
    net_customer_total_signed,
    partition_customer_moves,
)
from app.odoo_service import OdooLinkDisabledError, connect_business
from app.odoo_settings import (
    DEFAULT_API_KEY_ENV,
    ODOO_SCAN_REPORT_KEY,
    OdooNotConfiguredError,
    odoo_connection_config,
    odoo_link_enabled,
)

FAKE_KEY = "fake-key-not-a-secret"


# ---------------------------------------------------------------------------
# Fake XML-RPC transport
# ---------------------------------------------------------------------------


def _live_fields(contract: dict[str, dict[str, str]], *, drop=(), retype=None):
    """A fields_get result satisfying the contract, with optional
    sabotage: ``drop`` removes fields, ``retype`` changes a type."""
    retype = retype or {}
    fields = {}
    for model_fields in contract.values():
        for name, ftype in model_fields.items():
            if name in drop:
                continue
            fields[name] = {"type": retype.get(name, ftype)}
    return fields


class FakeCommon:
    def __init__(self, log, *, version="19.0-20261129", uid=7):
        self._log = log
        self._version = version
        self._uid = uid

    def version(self):
        self._log.append(("common", "version"))
        return {"server_version": self._version}

    def authenticate(self, db, login, password, _context):
        self._log.append(("common", "authenticate"))
        assert password == FAKE_KEY
        return self._uid


class FakeModels:
    def __init__(self, log, fields_by_model):
        self._log = log
        self._fields = fields_by_model

    def execute_kw(self, db, uid, password, model, method, args, kwargs):
        self._log.append(("object", model, method))
        assert password == FAKE_KEY
        if method == "fields_get":
            return self._fields[model]
        if method == "action_post":
            # Odoo 19 returns False on a successful post.
            return False
        raise AssertionError(f"unexpected data call in test: {model}.{method}")


def _install_fake(monkeypatch, *, fields_by_model=None, version="19.0-20261129",
                  uid=7):
    log: list = []
    fields_by_model = fields_by_model or {
        model: _live_fields({model: fields})
        for model, fields in MODEL_CONTRACTS.items()
    }
    common = FakeCommon(log, version=version, uid=uid)
    models = FakeModels(log, fields_by_model)

    def fake_proxy(url, transport=None):
        return common if url.endswith("/common") else models

    monkeypatch.setattr(odoo_client_module.xmlrpc.client, "ServerProxy", fake_proxy)
    return log


def _client() -> OdooClient:
    return OdooClient(
        OdooConfig(
            base_url="http://odoo.example:8069",
            database="db1",
            username="api@example",
            api_key=FAKE_KEY,
        )
    )


# ---------------------------------------------------------------------------
# Handshake + contract
# ---------------------------------------------------------------------------


def test_handshake_healthy_passes_and_reports_counts(monkeypatch):
    log = _install_fake(monkeypatch)
    report = _client().handshake()
    assert report.ok
    assert report.server_version == "19.0-20261129"
    assert report.models["res.partner"]["pinned"] == len(
        MODEL_CONTRACTS["res.partner"]
    )
    assert report.models["account.move"]["live"] == len(
        MODEL_CONTRACTS["account.move"]
    )
    # Only handshake calls happened: version, authenticate, fields_get.
    assert ("common", "version") in log
    assert ("common", "authenticate") in log
    assert all(entry[-1] == "fields_get" for entry in log if entry[0] == "object")


def test_handshake_missing_field_fails_loudly_before_any_data_read(monkeypatch):
    # The study's lesson case: a contract pinning the Odoo-19-removed
    # res.partner.mobile must fail at the handshake.
    contract = {model: dict(fields) for model, fields in MODEL_CONTRACTS.items()}
    contract["res.partner"]["mobile"] = "char"
    _install_fake(monkeypatch)  # live fields satisfy the REAL contract (no mobile)
    with pytest.raises(OdooContractError) as caught:
        _client().handshake(contract=contract)
    report = caught.value.report
    assert [d.field for d in report.deviations] == ["mobile"]
    assert report.deviations[0].kind == "missing"
    assert "mobile" in str(caught.value)


def test_handshake_type_mismatch_fails(monkeypatch):
    fields = {
        model: _live_fields({model: f}) for model, f in MODEL_CONTRACTS.items()
    }
    fields["account.move"]["amount_total"] = {"type": "float"}
    _install_fake(monkeypatch, fields_by_model=fields)
    with pytest.raises(OdooContractError) as caught:
        _client().handshake()
    deviation = caught.value.report.deviations[0]
    assert (deviation.model, deviation.field, deviation.kind) == (
        "account.move",
        "amount_total",
        "type_mismatch",
    )


def test_handshake_wrong_server_major_fails(monkeypatch):
    _install_fake(monkeypatch, version="17.0-20240101")
    with pytest.raises(OdooContractError) as caught:
        _client().handshake()
    assert caught.value.report.deviations[0].kind == "server_version"


def test_authenticate_failure_is_a_designed_error(monkeypatch):
    _install_fake(monkeypatch, uid=False)
    with pytest.raises(OdooAuthError):
        _client().authenticate()


def test_write_methods_are_refused_locally(monkeypatch):
    _install_fake(monkeypatch)
    client = _client()
    for method in ("create", "write", "unlink", "action_post"):
        with pytest.raises(OdooError, match="read-only"):
            client.execute_kw("res.partner", method, [])


def test_execute_action_allows_only_action_post(monkeypatch):
    log = _install_fake(monkeypatch)
    client = _client()
    assert client.execute_action("account.move", "action_post", [[7]]) is False
    assert ("object", "account.move", "action_post") in log
    for method in (
        "create",
        "write",
        "unlink",
        "action_confirm",
        "action_cancel",
        "button_validate",
    ):
        with pytest.raises(OdooError, match="only 'action_post'"):
            client.execute_action("account.move", method, [])


def test_config_repr_never_contains_the_key():
    config = OdooConfig(
        base_url="http://x", database="d", username="u", api_key=FAKE_KEY
    )
    assert FAKE_KEY not in repr(config)


# ---------------------------------------------------------------------------
# Settings / switch / service (sqlite, ledger-test pattern)
# ---------------------------------------------------------------------------


def _make_session(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path}/odoo.db")
    Base.metadata.create_all(
        engine,
        tables=[Business.__table__, BusinessSetting.__table__],
    )
    return sessionmaker(bind=engine)()


def _business(session, **settings: str):
    business = Business(name="B", currency_code="EGP")
    session.add(business)
    session.flush()
    for key, value in settings.items():
        session.add(
            BusinessSetting(
                business_id=business.id, setting_key=key, setting_value=value
            )
        )
    session.flush()
    return business


def _configured(session, **overrides: str):
    settings = {
        "odoo.link": "true",
        "odoo.url": "http://odoo.example:8069",
        "odoo.database": "db1",
        "odoo.username": "api@example",
    }
    settings.update(overrides)
    return _business(session, **settings)


def test_link_defaults_off(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    assert odoo_link_enabled(session, business_id=business.id) is False
    business2 = _business(session, **{"odoo.link": "false"})
    assert odoo_link_enabled(session, business_id=business2.id) is False
    business3 = _business(session, **{"odoo.link": "true"})
    assert odoo_link_enabled(session, business_id=business3.id) is True


def test_config_resolves_key_from_the_named_env_var(tmp_path, monkeypatch):
    session = _make_session(tmp_path)
    business = _configured(session, **{"odoo.api_key_env": "MY_ODOO_KEY"})
    monkeypatch.setenv("MY_ODOO_KEY", FAKE_KEY)
    config = odoo_connection_config(session, business_id=business.id)
    assert config.api_key == FAKE_KEY
    assert config.base_url == "http://odoo.example:8069"
    assert config.database == "db1"


def test_config_uses_the_default_env_name(tmp_path, monkeypatch):
    session = _make_session(tmp_path)
    business = _configured(session)
    monkeypatch.setenv(DEFAULT_API_KEY_ENV, FAKE_KEY)
    config = odoo_connection_config(session, business_id=business.id)
    assert config.api_key == FAKE_KEY


def test_config_missing_key_is_a_designed_error_without_secrets(
    tmp_path, monkeypatch
):
    session = _make_session(tmp_path)
    business = _configured(session)
    monkeypatch.delenv(DEFAULT_API_KEY_ENV, raising=False)
    with pytest.raises(OdooNotConfiguredError) as caught:
        odoo_connection_config(session, business_id=business.id)
    assert DEFAULT_API_KEY_ENV in str(caught.value)
    assert FAKE_KEY not in str(caught.value)


def test_connect_business_disabled_never_builds_a_client(tmp_path, monkeypatch):
    session = _make_session(tmp_path)
    business = _business(session)  # no settings at all: link OFF

    def forbidden_client(_config):
        raise AssertionError("client must not be constructed when link is off")

    monkeypatch.setattr(
        "app.odoo_service.OdooClient", forbidden_client
    )
    with pytest.raises(OdooLinkDisabledError):
        connect_business(session, business_id=business.id)


def test_connect_business_records_the_scan_report(tmp_path, monkeypatch):
    session = _make_session(tmp_path)
    business = _configured(session)
    monkeypatch.setenv(DEFAULT_API_KEY_ENV, FAKE_KEY)
    _install_fake(monkeypatch)
    report = connect_business(session, business_id=business.id)
    assert report.ok
    row = session.scalar(
        select(BusinessSetting).where(
            BusinessSetting.business_id == business.id,
            BusinessSetting.setting_key == ODOO_SCAN_REPORT_KEY,
        )
    )
    assert row is not None
    assert len(row.setting_value) <= 1000
    saved = json.loads(row.setting_value)
    assert saved["status"] == "ok"
    assert saved["server_version"] == "19.0-20261129"
    assert FAKE_KEY not in row.setting_value


def test_connect_business_records_a_deviation_report_then_raises(
    tmp_path, monkeypatch
):
    session = _make_session(tmp_path)
    business = _configured(session)
    monkeypatch.setenv(DEFAULT_API_KEY_ENV, FAKE_KEY)
    fields = {
        model: _live_fields({model: f}) for model, f in MODEL_CONTRACTS.items()
    }
    del fields["res.partner"]["phone"]
    _install_fake(monkeypatch, fields_by_model=fields)
    with pytest.raises(OdooContractError):
        connect_business(session, business_id=business.id)
    row = session.scalar(
        select(BusinessSetting).where(
            BusinessSetting.business_id == business.id,
            BusinessSetting.setting_key == ODOO_SCAN_REPORT_KEY,
        )
    )
    assert row is not None
    saved = json.loads(row.setting_value)
    assert saved["status"] == "deviation"
    assert saved["deviations"][0]["field"] == "phone"


# ---------------------------------------------------------------------------
# Money safety rules
# ---------------------------------------------------------------------------

_INVOICE = {
    "id": 1,
    "move_type": "out_invoice",
    "amount_total": 46250.0,
    "amount_total_signed": 46250.0,
}
_REFUND = {
    "id": 2,
    "move_type": "out_refund",
    # The study's trap: unsigned refund totals are POSITIVE.
    "amount_total": 20375.0,
    "amount_total_signed": -20375.0,
}


def test_partition_separates_invoices_from_refunds():
    invoices, refunds = partition_customer_moves([_INVOICE, _REFUND])
    assert invoices == [_INVOICE]
    assert refunds == [_REFUND]


def test_net_total_uses_signed_amounts_only():
    # 46,250 - 20,375 = 25,875. Reading unsigned amount_total would
    # wrongly give 66,625.
    assert net_customer_total_signed([_INVOICE, _REFUND]) == Decimal("25875.0")


def test_unknown_move_type_is_refused():
    vendor_bill = {"id": 3, "move_type": "in_invoice",
                   "amount_total_signed": 10.0}
    with pytest.raises(OdooMoneyError):
        net_customer_total_signed([vendor_bill])


def test_missing_signed_field_is_refused():
    unsigned_only = {"id": 4, "move_type": "out_invoice", "amount_total": 5.0}
    with pytest.raises(OdooMoneyError):
        net_customer_total_signed([unsigned_only])
