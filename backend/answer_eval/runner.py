"""Golden-set runner for the D3 answer-quality program (3A-963).

Drives every golden case through the real chat endpoint
(``POST /api/v1/businesses/{id}/assistant/chat``) on a seeded,
in-memory database with wall-clock time frozen to ``freeze.NOW`` and
no provider key configured — so the whole set is deterministic and
runs with no network and no live provider call.

Scoring per case (all must hold):
- the HTTP call succeeds and returns an answer;
- ``mode`` equals the expected mode (``local-fallback`` for every
  deterministic case);
- every ``contains`` substring appears in the answer;
- no ``not_contains`` substring appears in the answer;
- the number of ``sources`` is at least ``min_sources`` (when set).

A case may instead carry ``turns`` (Wave A EVL-042, 3A-974): a list of
``{question, expects}`` pairs for one multi-turn conversation. Each
turn is posted with the accumulated history (every earlier user
question + assistant answer) so the chat path must carry the
conversation context; the case passes only when every turn passes.
``question`` and ``turns`` are mutually exclusive.

The runner exits 0 only when the pass rate meets the threshold
(default 100% — a golden set is a regression gate, not a sample).
"""
from __future__ import annotations

import json
import os
from contextlib import contextmanager
from pathlib import Path
from uuid import UUID

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from answer_eval import freeze, seed
from app.main import app
from app.models import Base, PlatformPlan, PlatformPlanLimit
from app.security import AuthenticatedPrincipal

#: Default regression-gate threshold: every golden case must pass.
DEFAULT_THRESHOLD = 100

_GOLDEN_DIR = Path(__file__).resolve().parent


def _validate_expects(case_id: str, expects, path: Path) -> None:
    """Validate one ``expects`` object; fail-closed on malformed shapes."""
    if not isinstance(expects, dict):
        raise TypeError(f"golden case {case_id}: expects must be an object")
    if not isinstance(expects.get("mode"), str) or not expects["mode"]:
        raise ValueError(f"golden case {case_id}: expects.mode must be a non-empty string")
    contains = expects.get("contains")
    if (
        not isinstance(contains, list)
        or not contains
        or not all(isinstance(item, str) and item for item in contains)
    ):
        raise ValueError(
            f"golden case {case_id}: expects.contains must be a non-empty list of strings"
        )
    min_sources = expects.get("min_sources")
    if (
        not isinstance(min_sources, int)
        or isinstance(min_sources, bool)
        or min_sources < 0
    ):
        raise ValueError(
            f"golden case {case_id}: expects.min_sources must be an integer >= 0"
        )
    not_contains = expects.get("not_contains", [])
    if not isinstance(not_contains, list) or not all(
        isinstance(item, str) and item for item in not_contains
    ):
        raise ValueError(
            f"golden case {case_id}: expects.not_contains must be a list of strings"
        )


def load_golden(lang: str, directory: Path | None = None) -> list[dict]:
    """Load one language's golden set (``ar`` or ``en``), schema-validated.

    Fail-closed: any malformed file, unknown seed/role, or malformed
    expectation raises ValueError instead of silently passing or skipping.
    """
    path = (directory or _GOLDEN_DIR) / f"golden_{lang}.json"
    with path.open(encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict) or data.get("version") != 1:
        raise ValueError(f"golden set {path} must be a version-1 object")
    if data.get("language") != lang:
        raise ValueError(f"golden set {path} must declare language {lang!r}")
    cases = data["cases"]
    if not isinstance(cases, list) or not cases:
        raise ValueError(f"golden set {path} must contain a non-empty cases list")
    ids = [case["id"] for case in cases]
    if len(ids) != len(set(ids)):
        raise ValueError(f"duplicate golden case id in {path}")
    for case in cases:
        if not isinstance(case, dict):
            raise TypeError(f"golden set {path}: every case must be an object")
        case_id = case.get("id")
        if not isinstance(case_id, str) or not case_id:
            raise ValueError(f"golden set {path}: every case needs a string id")
        turns = case.get("turns")
        if turns is not None:
            if not isinstance(turns, list) or not turns:
                raise ValueError(f"golden case {case_id}: turns must be a non-empty list")
            if "question" in case or "expects" in case:
                raise ValueError(
                    f"golden case {case_id}: turns and question/expects are mutually exclusive"
                )
            for turn in turns:
                if not isinstance(turn, dict):
                    raise TypeError(f"golden case {case_id}: every turn must be an object")
                if not isinstance(turn.get("question"), str) or not turn["question"]:
                    raise ValueError(
                        f"golden case {case_id}: every turn needs a non-empty question"
                    )
                _validate_expects(case_id, turn.get("expects"), path)
        else:
            if not isinstance(case.get("question"), str) or not case["question"]:
                raise ValueError(f"golden case {case_id}: question must be a non-empty string")
            _validate_expects(case_id, case.get("expects"), path)
        if case.get("seed") not in ("reads", "empty"):
            raise ValueError(f"golden case {case_id}: seed must be 'reads' or 'empty'")
        if case.get("role") not in ("owner", "staff"):
            raise ValueError(f"golden case {case_id}: role must be 'owner' or 'staff'")
    return cases


def load_all_golden() -> list[dict]:
    """Load both languages' golden sets, Arabic first."""
    return load_golden("ar") + load_golden("en")


@contextmanager
def eval_client():
    """A TestClient on a fresh in-memory DB with frozen time.

    Mirrors the ``reads_client`` fixture in
    ``backend/tests/test_assistant_reads.py``: the app's session
    factory is replaced with an in-memory sqlite factory, the
    principal resolver is stubbed (owner by default), no provider key
    is configured, and the assistant rate limit is raised so the whole
    set can run in one process. Yields ``(client, subject)`` where
    ``subject`` is a mutable ``{"value": ...}`` dict switching the
    caller between owner and staff.
    """
    os.environ.pop("OPENAI_API_KEY", None)
    os.environ.pop("DATABASE_URL", None)
    os.environ["RATE_LIMIT_ASSISTANT_CHAT_PER_MINUTE"] = "100000"
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    previous_factory = getattr(app.state, "session_factory", None)
    previous_resolver = getattr(app.state, "principal_resolver", None)
    app.state.session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    subject = {"value": seed.OWNER}
    app.state.principal_resolver = lambda request: AuthenticatedPrincipal(subject["value"])
    # The eval database has an explicit published 14-day onboarding plan.
    with app.state.session_factory() as session:
        plan = PlatformPlan(
            plan_key="eval-default-trial", version=1,
            name_ar="خطة تقييم", name_en="Eval Trial",
            status="published", is_default_trial=True,
            created_by_subject="eval-platform-admin", updated_by_subject="eval-platform-admin",
        )
        session.add(plan)
        session.flush()
        session.add(PlatformPlanLimit(
            plan_id=plan.id, limit_key="whatsapp.trial_days", limit_value=14,
        ))
        session.commit()
    freeze.freeze_time()
    client = TestClient(app)
    try:
        yield client, subject
    finally:
        freeze.unfreeze_time()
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
        engine.dispose()


def make_business(client: TestClient, name: str) -> UUID:
    """Create a business through the API and return its id."""
    response = client.post(
        "/api/v1/businesses", json={"name": name, "currency_code": "EGP"}
    )
    assert response.status_code == 201, response.text
    return UUID(response.json()["id"])


def seed_businesses(client: TestClient) -> dict[str, UUID]:
    """Create + seed the two eval businesses; returns {seed_name: id}."""
    businesses = {}
    reads_id = make_business(client, "Reads Eval Shop")
    with app.state.session_factory() as session:
        seed.seed_reads_shop(session, reads_id)
    businesses["reads"] = reads_id
    empty_id = make_business(client, "Empty Eval Shop")
    with app.state.session_factory() as session:
        seed.seed_empty_shop(session, empty_id)
    businesses["empty"] = empty_id
    return businesses


def ask(client: TestClient, business_id: UUID, question: str) -> dict:
    """Ask one question through the chat endpoint; returns the payload."""
    response = client.post(
        f"/api/v1/businesses/{business_id}/assistant/chat",
        json={"message": question},
    )
    assert response.status_code == 200, response.text
    return response.json()


def ask_turns(client: TestClient, business_id: UUID, questions: list[str]) -> list[dict]:
    """Ask a multi-turn conversation through the chat endpoint.

    Each turn posts the accumulated history (every earlier user
    question + assistant answer) so the chat path can carry the
    conversation context; returns one payload per turn, in order.
    """
    history: list[dict] = []
    payloads = []
    for question in questions:
        response = client.post(
            f"/api/v1/businesses/{business_id}/assistant/chat",
            json={"message": question, "history": history},
        )
        assert response.status_code == 200, response.text
        payload = response.json()
        payloads.append(payload)
        history.append({"role": "user", "content": question})
        history.append({"role": "assistant", "content": payload.get("answer", "")})
    return payloads


def score_case(case: dict, payload: dict) -> list[str]:
    """Score one answered case; returns the list of failures (empty = pass)."""
    failures: list[str] = []
    answer = payload.get("answer", "")
    expects = case.get("expects", {})
    expected_mode = expects.get("mode", "local-fallback")
    if payload.get("mode") != expected_mode:
        failures.append(
            f"mode is {payload.get('mode')!r}, expected {expected_mode!r}"
        )
    for needle in expects.get("contains", []):
        if needle not in answer:
            failures.append(f"answer is missing {needle!r}")
    for needle in expects.get("not_contains", []):
        if needle in answer:
            failures.append(f"answer must not contain {needle!r}")
    min_sources = expects.get("min_sources")
    if min_sources is not None and len(payload.get("sources") or []) < min_sources:
        failures.append(
            f"only {len(payload.get('sources') or [])} sources, "
            f"expected at least {min_sources}"
        )
    return failures


def run_cases(cases: list[dict], *, threshold: int = DEFAULT_THRESHOLD) -> dict:
    """Run every case and return the summary (rate + per-case results)."""
    results = []
    with eval_client() as (client, subject):
        businesses = seed_businesses(client)
        for case in cases:
            subject["value"] = (
                seed.STAFF if case.get("role") == "staff" else seed.OWNER
            )
            business_id = businesses[case.get("seed", "reads")]
            turns = case.get("turns")
            if turns:
                # Multi-turn case (EVL-042): every turn is scored
                # against its own expects; the case passes only when
                # every turn passes.
                try:
                    payloads = ask_turns(
                        client, business_id, [turn["question"] for turn in turns]
                    )
                except Exception as exc:  # noqa: BLE001 - a failed case fails the gate
                    results.append({
                        "id": case["id"],
                        "category": case.get("category", ""),
                        "passed": False,
                        "failures": [f"chat request failed: {exc}"],
                        "answer": "",
                    })
                    continue
                failures: list[str] = []
                for turn, payload in zip(turns, payloads):
                    failures.extend(
                        score_case({"expects": turn["expects"]}, payload)
                    )
                results.append({
                    "id": case["id"],
                    "category": case.get("category", ""),
                    "passed": not failures,
                    "failures": failures,
                    "answer": payloads[-1].get("answer", "") if payloads else "",
                })
                continue
            try:
                payload = ask(client, business_id, case["question"])
            except Exception as exc:  # noqa: BLE001 - a failed case fails the gate
                results.append({
                    "id": case["id"],
                    "category": case.get("category", ""),
                    "passed": False,
                    "failures": [f"chat request failed: {exc}"],
                    "answer": "",
                })
                continue
            failures = score_case(case, payload)
            results.append({
                "id": case["id"],
                "category": case.get("category", ""),
                "passed": not failures,
                "failures": failures,
                "answer": payload.get("answer", ""),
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
        print(f"[{mark}] {item['id']} ({item['category']}){detail}")
    print(
        f"\nEVAL GATE: {summary['gate']} — "
        f"{summary['passed']}/{summary['total']} passed "
        f"({summary['rate']}%, threshold {summary['threshold']}%)"
    )
