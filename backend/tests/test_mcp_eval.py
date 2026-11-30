"""EVL-043 MCP golden set (D4): schema validation + the gate run.

Mirrors test_answer_eval.py (D3): the loader fails closed on a
malformed set, and the full golden set must pass at the 100%
threshold through the real MCP endpoint (fake Odoo transport,
study-seeded rows).
"""
from __future__ import annotations

import json

import pytest

from answer_eval.mcp_runner import load_golden_mcp, run_cases
from app.mcp_server import TOOL_REGISTRY


def test_golden_mcp_set_is_well_formed():
    cases = load_golden_mcp()
    assert len(cases) >= 8
    ids = [case["id"] for case in cases]
    assert len(ids) == len(set(ids))
    # Every golden case answers through a REAL registered tool.
    for case in cases:
        assert case["tool"] in TOOL_REGISTRY


def test_mcp_golden_set_passes_at_gate():
    summary = run_cases(load_golden_mcp())
    failures = {
        item["id"]: item["failures"]
        for item in summary["results"]
        if not item["passed"]
    }
    assert summary["gate"] == "PASS", failures
    assert summary["rate"] == 100


def test_golden_mcp_loader_rejects_bad_sets(tmp_path):
    path = tmp_path / "golden.json"
    path.write_text(json.dumps({"version": 2, "cases": []}), encoding="utf-8")
    with pytest.raises(ValueError):
        load_golden_mcp(path)
    path.write_text(
        json.dumps({
            "version": 1,
            "cases": [
                {"id": "X", "tool": "customers.list", "arguments": {},
                 "role": "owner", "expects": {"is_error": False}},
                {"id": "X", "tool": "customers.list", "arguments": {},
                 "role": "owner", "expects": {"is_error": False}},
            ],
        }),
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        load_golden_mcp(path)
