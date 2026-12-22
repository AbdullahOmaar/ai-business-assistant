"""Tests for the D3 answer-quality evaluation program (3A-963).

The golden set itself is data, not test code: these tests verify the
runner/scoring machinery and then execute every golden case through the
real chat endpoint on seeded synthetic data with frozen time (the same
path the CI gate runs via scripts/run_answer_eval.py). No provider key
is configured and no live provider call is made.
"""

from __future__ import annotations

import json

import pytest

from answer_eval import runner, seed

_CASES = runner.load_all_golden()


@pytest.fixture(scope="module")
def eval_session():
    """One frozen eval client + seeded businesses shared by all cases."""
    with runner.eval_client() as (client, subject):
        businesses = runner.seed_businesses(client)
        yield client, businesses, subject


def test_golden_set_schema() -> None:
    assert len(_CASES) == 55
    ar_cases = [case for case in _CASES if case["id"].startswith("EVL-AR-")]
    en_cases = [case for case in _CASES if case["id"].startswith("EVL-EN-")]
    assert len(ar_cases) == 31
    assert len(en_cases) == 24
    assert len({case["id"] for case in _CASES}) == 55
    # Wave A EVL-042 (3A-974): four multi-turn cases carry turns.
    turn_cases = [case for case in _CASES if "turns" in case]
    assert len(turn_cases) == 4
    for case in _CASES:
        assert case["seed"] in ("reads", "empty")
        assert case["role"] in ("owner", "staff")
        expects_list = (
            [turn["expects"] for turn in case["turns"]]
            if "turns" in case
            else [case["expects"]]
        )
        for expects in expects_list:
            assert expects["mode"] == "local-fallback"
            assert expects["contains"]
            assert expects["min_sources"] >= 0


@pytest.mark.parametrize("case", _CASES, ids=[case["id"] for case in _CASES])
def test_golden_case(eval_session, case) -> None:
    client, businesses, subject = eval_session
    subject["value"] = seed.STAFF if case["role"] == "staff" else seed.OWNER
    if "turns" in case:
        # Wave A EVL-042 (3A-974): every turn is asked with the
        # accumulated history and scored against its own expects.
        payloads = runner.ask_turns(
            client, businesses[case["seed"]],
            [turn["question"] for turn in case["turns"]],
        )
        for turn, payload in zip(case["turns"], payloads):
            failures = runner.score_case({"expects": turn["expects"]}, payload)
            assert not failures, (
                f"{case['id']} turn {turn['question']!r} failed: {'; '.join(failures)}\n"
                f"answer was: {payload.get('answer', '')!r}"
            )
        return
    payload = runner.ask(client, businesses[case["seed"]], case["question"])
    failures = runner.score_case(case, payload)
    assert not failures, (
        f"{case['id']} {case['question']!r} failed: {'; '.join(failures)}\n"
        f"answer was: {payload.get('answer', '')!r}"
    )


def test_score_case_detects_mode_mismatch() -> None:
    case = {"expects": {"mode": "local-fallback", "contains": ["x"], "min_sources": 0}}
    failures = runner.score_case(case, {"mode": "provider", "answer": "x", "sources": []})
    assert failures == ["mode is 'provider', expected 'local-fallback'"]


def test_score_case_detects_missing_substring() -> None:
    case = {"expects": {"mode": "local-fallback", "contains": ["1800.00"], "min_sources": 0}}
    failures = runner.score_case(
        case, {"mode": "local-fallback", "answer": "nothing here", "sources": []}
    )
    assert failures == ["answer is missing '1800.00'"]


def test_score_case_detects_forbidden_substring() -> None:
    case = {
        "expects": {
            "mode": "local-fallback",
            "contains": ["x"],
            "not_contains": ["INV-"],
            "min_sources": 0,
        }
    }
    failures = runner.score_case(
        case, {"mode": "local-fallback", "answer": "x INV-1", "sources": []}
    )
    assert failures == ["answer must not contain 'INV-'"]


def test_score_case_detects_missing_sources() -> None:
    case = {"expects": {"mode": "local-fallback", "contains": ["x"], "min_sources": 2}}
    failures = runner.score_case(
        case, {"mode": "local-fallback", "answer": "x", "sources": [{"kind": "invoice"}]}
    )
    assert failures == ["only 1 sources, expected at least 2"]


def test_score_case_passes_clean_payload() -> None:
    case = {"expects": {"mode": "local-fallback", "contains": ["x"], "min_sources": 1}}
    failures = runner.score_case(
        case, {"mode": "local-fallback", "answer": "x", "sources": [{"kind": "invoice"}]}
    )
    assert failures == []


def _write_golden(tmp_path, data, name="golden_ar.json"):
    path = tmp_path / name
    path.write_text(json.dumps(data), encoding="utf-8")
    return tmp_path


def _valid_golden():
    return {
        "version": 1,
        "language": "ar",
        "cases": [
            {
                "id": "EVL-AR-001",
                "question": "q",
                "seed": "reads",
                "role": "owner",
                "expects": {"mode": "local-fallback", "contains": ["x"], "min_sources": 0},
            }
        ],
    }


def test_load_golden_rejects_wrong_version(tmp_path) -> None:
    data = _valid_golden()
    data["version"] = 2
    with pytest.raises(ValueError, match="version-1"):
        runner.load_golden("ar", directory=_write_golden(tmp_path, data))


def test_load_golden_rejects_wrong_language(tmp_path) -> None:
    data = _valid_golden()
    data["language"] = "en"
    with pytest.raises(ValueError, match="language"):
        runner.load_golden("ar", directory=_write_golden(tmp_path, data))


def test_load_golden_rejects_duplicate_ids(tmp_path) -> None:
    data = _valid_golden()
    data["cases"].append(dict(data["cases"][0]))
    with pytest.raises(ValueError, match="duplicate"):
        runner.load_golden("ar", directory=_write_golden(tmp_path, data))


def test_load_golden_rejects_unknown_seed(tmp_path) -> None:
    data = _valid_golden()
    data["cases"][0]["seed"] = "live"
    with pytest.raises(ValueError, match="seed"):
        runner.load_golden("ar", directory=_write_golden(tmp_path, data))


def test_load_golden_rejects_negative_min_sources(tmp_path) -> None:
    data = _valid_golden()
    data["cases"][0]["expects"]["min_sources"] = -1
    with pytest.raises(ValueError, match="min_sources"):
        runner.load_golden("ar", directory=_write_golden(tmp_path, data))


def test_load_golden_accepts_turns(tmp_path) -> None:
    # Wave A EVL-042 (3A-974): a case may carry turns instead of a
    # single question/expects pair.
    data = _valid_golden()
    case = data["cases"][0]
    del case["question"]
    del case["expects"]
    case["turns"] = [
        {"question": "q1", "expects": {"mode": "local-fallback", "contains": ["x"], "min_sources": 0}},
        {"question": "q2", "expects": {"mode": "local-fallback", "contains": ["y"], "min_sources": 0}},
    ]
    assert len(runner.load_golden("ar", directory=_write_golden(tmp_path, data))) == 1


def test_load_golden_rejects_turns_with_question(tmp_path) -> None:
    data = _valid_golden()
    data["cases"][0]["turns"] = [
        {"question": "q2", "expects": {"mode": "local-fallback", "contains": ["y"], "min_sources": 0}},
    ]
    with pytest.raises(ValueError, match="mutually exclusive"):
        runner.load_golden("ar", directory=_write_golden(tmp_path, data))
