"""Odoo XML-RPC connector core (Phase 3 task 3A-1).

The minimal client core the multi-instance connector wraps — the
D4 study's verified pattern (study section 4): XML-RPC first
(stdlib ``xmlrpc.client``, no new dependency), authenticate once
and reuse the uid, explicit field lists on every read, and a
``fields_get`` handshake at connect time that fails LOUDLY before
any data read when the instance deviates from the pinned contract
(``app.odoo_contracts``).

Safety properties, by construction:

- READ-ONLY BY DEFAULT: ``execute_kw`` enforces a read-method
  allowlist (search, search_read, read, search_count, fields_get).
  Write methods (create/write/unlink/action_*) are refused locally
  on that path. Writes exist on TWO separate entry points:
  ``execute_write`` (3C-1), whose own allowlist is exactly
  ``create`` + ``write`` — no unlink, no action_*; and
  ``execute_action`` (3C-3), whose allowlist is exactly
  ``action_post`` — the one action method the write path needs
  (posting a draft invoice), with its own key and gate. Whether
  a write may happen at all is decided per business by the write
  switch (``app.odoo_write``); the client only decides which
  methods exist, never whether a write is allowed.
- The API key lives only in memory on the config object. It is
  excluded from ``repr``, from every error message, and from the
  scan report. Connection and auth failures surface as designed
  errors (``OdooUnavailableError`` / ``OdooAuthError``), never as
  raw transport tracebacks.
- One connection = one Odoo company = one Hasso business (the
  study's proven isolation: record rules confine the API user to
  its company). The client never attempts cross-company reads.
"""
from __future__ import annotations

import json
import xmlrpc.client
from dataclasses import dataclass, field
from datetime import UTC, datetime

from app.odoo_contracts import (
    CONTRACT_VERSION,
    MODEL_CONTRACTS,
    ContractDeviation,
    compare_fields_get,
    server_version_deviation,
)

#: The only model methods this read connector may call.
READ_METHODS = frozenset(
    {"search", "search_read", "read", "search_count", "fields_get"}
)

#: The only model methods the write path may call (3C-1).
#: Deliberately small: create + write. No unlink, no action_* —
#: a delete is never a spike write, and posting a draft (3C-3)
#: is a separate capability with its own key.
WRITE_METHODS = frozenset({"create", "write"})

#: The only model methods the action path may call (3C-3).
#: Exactly one: ``action_post`` — posting a draft invoice. No
#: other action_* method exists here (no action_confirm,
#: no action_cancel, no button_validate); a new action is a new
#: capability decision, not a silent extension of this set.
ACTION_METHODS = frozenset({"action_post"})

#: The only model methods the POS confirm path may call (the
#: cashier-sale capability). Exactly one: ``action_pos_order_paid``
#: — confirming a POS order that this path itself created. No other
#: POS action exists here (no refund, no session close, no cancel):
#: a new action is a new capability decision, not a silent
#: extension of this set.
POS_CONFIRM_METHODS = frozenset({"action_pos_order_paid"})

_DEFAULT_TIMEOUT_SECONDS = 30.0


class OdooError(RuntimeError):
    """Base for designed Odoo connector errors."""


class OdooUnavailableError(OdooError):
    """The instance cannot be reached (transport failure) — a
    designed error, never a raw socket/XML-RPC traceback."""


class OdooAuthError(OdooError):
    """Authentication against the instance failed."""


class OdooContractError(OdooError):
    """The instance deviates from the pinned field contract.

    Carries the completed scan report so the caller can persist
    the documented deviation (the plan requires a deviation report,
    not a silent skip)."""

    def __init__(self, report: ScanReport) -> None:
        self.report = report
        detail = "; ".join(d.describe() for d in report.deviations)
        super().__init__(
            "Odoo instance deviates from the pinned contract "
            f"({len(report.deviations)} deviation(s)): {detail}"
        )


@dataclass(frozen=True)
class OdooConfig:
    """Connection settings for ONE Odoo instance (one company).

    ``api_key`` is the only secret; it is excluded from ``repr``
    and must never be logged or placed in an error message."""

    base_url: str
    database: str
    username: str
    api_key: str = field(repr=False)
    timeout_seconds: float = _DEFAULT_TIMEOUT_SECONDS

    @property
    def common_url(self) -> str:
        return f"{self.base_url.rstrip('/')}/xmlrpc/2/common"

    @property
    def object_url(self) -> str:
        return f"{self.base_url.rstrip('/')}/xmlrpc/2/object"


@dataclass(frozen=True)
class ScanReport:
    """The per-instance scan record produced by every handshake:
    server version, per-model pinned/live field counts, and every
    deviation found. Contains no credentials."""

    instance_url: str
    database: str
    server_version: str
    contract_version: str
    scanned_at: str
    models: dict[str, dict[str, int]]
    deviations: tuple[ContractDeviation, ...]

    @property
    def ok(self) -> bool:
        return not self.deviations

    def as_dict(self) -> dict[str, object]:
        return {
            "instance_url": self.instance_url,
            "database": self.database,
            "server_version": self.server_version,
            "contract_version": self.contract_version,
            "scanned_at": self.scanned_at,
            "status": "ok" if self.ok else "deviation",
            "models": self.models,
            "deviations": [d.as_dict() for d in self.deviations],
        }

    def to_json(self) -> str:
        return json.dumps(self.as_dict(), ensure_ascii=False, sort_keys=True)


class _TimeoutTransport(xmlrpc.client.Transport):
    """XML-RPC transport carrying the configured timeout."""

    def __init__(self, timeout: float) -> None:
        super().__init__()
        self._timeout = timeout

    def make_connection(self, host):
        connection = super().make_connection(host)
        connection.timeout = self._timeout
        return connection


class OdooClient:
    """XML-RPC client for one Odoo instance.

    Reads go through ``execute_kw`` (read-only allowlist); writes
    go through ``execute_write`` (create/write only) and actions
    through ``execute_action`` (``action_post`` only) — both gated
    per business by the write switch in ``app.odoo_write``. The
    client never decides whether a write is allowed, only which
    methods exist."""

    def __init__(self, config: OdooConfig) -> None:
        self._config = config
        self._uid: int | None = None
        transport = _TimeoutTransport(config.timeout_seconds)
        self._common = xmlrpc.client.ServerProxy(
            config.common_url, transport=transport
        )
        # A second proxy needs its own transport instance (a
        # Transport holds per-connection state).
        self._models = xmlrpc.client.ServerProxy(
            config.object_url,
            transport=_TimeoutTransport(config.timeout_seconds),
        )

    # -- transport-level calls ------------------------------------

    def server_version(self) -> str:
        try:
            info = self._common.version()
        except (xmlrpc.client.Error, OSError) as exc:
            raise OdooUnavailableError(
                "Odoo instance is unreachable "
                f"({self._config.base_url})"
            ) from exc
        return str(info.get("server_version") or "")

    def authenticate(self) -> int:
        """Authenticate once and cache the uid (study pattern)."""
        if self._uid is not None:
            return self._uid
        try:
            uid = self._common.authenticate(
                self._config.database,
                self._config.username,
                self._config.api_key,
                {},
            )
        except (xmlrpc.client.Error, OSError) as exc:
            raise OdooUnavailableError(
                "Odoo authentication could not reach the instance "
                f"({self._config.base_url})"
            ) from exc
        if not uid:
            raise OdooAuthError(
                "Odoo authentication failed for user "
                f"'{self._config.username}' on database "
                f"'{self._config.database}'"
            )
        self._uid = int(uid)
        return self._uid

    def execute_kw(
        self,
        model: str,
        method: str,
        args: list | None = None,
        kwargs: dict | None = None,
    ):
        """Call a READ method on a model. Write methods are refused
        locally: this path is read-only by construction — writes go
        through ``execute_write`` (3C-1)."""
        if method not in READ_METHODS:
            raise OdooError(
                f"method '{method}' is not available on the read-only "
                "Odoo connector"
            )
        uid = self.authenticate()
        try:
            return self._models.execute_kw(
                self._config.database,
                uid,
                self._config.api_key,
                model,
                method,
                args or [],
                kwargs or {},
            )
        except xmlrpc.client.Fault as exc:
            # A Fault can quote the request (including field names)
            # but never the password — execute_kw faults do not echo
            # credentials. Surface the fault string only.
            raise OdooError(
                f"Odoo call {model}.{method} failed: {exc.faultString}"
            ) from exc
        except OSError as exc:
            raise OdooUnavailableError(
                "Odoo instance became unreachable during "
                f"{model}.{method} ({self._config.base_url})"
            ) from exc

    def execute_write(
        self,
        model: str,
        method: str,
        args: list | None = None,
        kwargs: dict | None = None,
    ):
        """Call a WRITE method on a model (3C-1).

        The allowlist is exactly ``create`` + ``write`` — ``unlink``
        and every ``action_*`` are refused locally. This method does
        NOT decide whether the write is allowed: the caller
        (``app.odoo_write``) gates on the per-business write switch
        before any call reaches here. Field-level allowlisting (which
        fields may be written on which model) lives there too."""
        if method not in WRITE_METHODS:
            raise OdooError(
                f"method '{method}' is not available on the Odoo "
                "write connector (only 'create' and 'write')"
            )
        uid = self.authenticate()
        try:
            return self._models.execute_kw(
                self._config.database,
                uid,
                self._config.api_key,
                model,
                method,
                args or [],
                kwargs or {},
            )
        except xmlrpc.client.Fault as exc:
            raise OdooError(
                f"Odoo call {model}.{method} failed: {exc.faultString}"
            ) from exc
        except OSError as exc:
            raise OdooUnavailableError(
                "Odoo instance became unreachable during "
                f"{model}.{method} ({self._config.base_url})"
            ) from exc

    def execute_action(
        self,
        model: str,
        method: str,
        args: list | None = None,
        kwargs: dict | None = None,
    ):
        """Call an ACTION method on a model (3C-3).

        The allowlist is exactly ``action_post`` — posting a draft
        invoice. Every other ``action_*`` is refused locally, and
        so are ``create``/``write``/``unlink`` (those live on
        ``execute_write``). This method does NOT decide whether
        the action is allowed: the caller (``app.odoo_write``)
        gates on the per-business capability key and runs the
        proposal flow before any call reaches here."""
        if method not in ACTION_METHODS:
            raise OdooError(
                f"method '{method}' is not available on the Odoo "
                "action connector (only 'action_post')"
            )
        uid = self.authenticate()
        try:
            return self._models.execute_kw(
                self._config.database,
                uid,
                self._config.api_key,
                model,
                method,
                args or [],
                kwargs or {},
            )
        except xmlrpc.client.Fault as exc:
            raise OdooError(
                f"Odoo call {model}.{method} failed: {exc.faultString}"
            ) from exc
        except OSError as exc:
            raise OdooUnavailableError(
                "Odoo instance became unreachable during "
                f"{model}.{method} ({self._config.base_url})"
            ) from exc

    def execute_pos_confirm(
        self,
        model: str,
        method: str,
        args: list | None = None,
        kwargs: dict | None = None,
    ):
        """Call a POS confirmation action on a model (cashier sale).

        The allowlist is exactly ``action_pos_order_paid``. Every
        other ``action_*`` is refused locally, and so are
        ``create``/``write``/``unlink`` (those live on
        ``execute_write``). This method does NOT decide whether the
        sale is allowed: the caller (``app.odoo_write``) gates on
        the capability key and runs the proposal flow first."""
        if method not in POS_CONFIRM_METHODS:
            raise OdooError(
                f"method '{method}' is not available on the Odoo "
                "POS confirm connector (only 'action_pos_order_paid')"
            )
        uid = self.authenticate()
        try:
            return self._models.execute_kw(
                self._config.database,
                uid,
                self._config.api_key,
                model,
                method,
                args or [],
                kwargs or {},
            )
        except xmlrpc.client.Fault as exc:
            raise OdooError(
                f"Odoo call {model}.{method} failed: {exc.faultString}"
            ) from exc
        except OSError as exc:
            raise OdooUnavailableError(
                "Odoo instance became unreachable during "
                f"{model}.{method} ({self._config.base_url})"
            ) from exc

    def fields_get(self, model: str) -> dict[str, dict[str, object]]:
        """Live field map for one model (type attribute only — the
        handshake compares types, and the full attribute set is
        heavy)."""
        return self.execute_kw(
            model, "fields_get", [], {"attributes": ["type"]}
        )

    # -- the handshake ---------------------------------------------

    def handshake(
        self,
        *,
        contract: dict[str, dict[str, str]] | None = None,
    ) -> ScanReport:
        """Version scan + ``fields_get`` comparison against the
        pinned contract. Performs NO data read: only version,
        authenticate and fields_get calls happen here. Returns the
        scan report on success; raises ``OdooContractError``
        (carrying the report) on ANY deviation."""
        pinned = contract if contract is not None else MODEL_CONTRACTS
        version = self.server_version()
        self.authenticate()
        deviations: list[ContractDeviation] = []
        version_deviation = server_version_deviation(version)
        if version_deviation is not None:
            deviations.append(version_deviation)
        models: dict[str, dict[str, int]] = {}
        for model in pinned:
            live_fields = self.fields_get(model)
            models[model] = {
                "pinned": len(pinned[model]),
                "live": len(live_fields),
            }
            deviations.extend(
                compare_fields_get(model, live_fields, contract=pinned)
            )
        report = ScanReport(
            instance_url=self._config.base_url,
            database=self._config.database,
            server_version=version,
            contract_version=CONTRACT_VERSION,
            scanned_at=datetime.now(UTC).isoformat(),
            models=models,
            deviations=tuple(deviations),
        )
        if deviations:
            raise OdooContractError(report)
        return report
