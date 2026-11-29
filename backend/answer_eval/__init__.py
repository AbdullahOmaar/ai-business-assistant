"""D3 (3A-963): answer-quality evaluation program.

The golden set (``golden_ar.json`` / ``golden_en.json``) scores the
assistant's deterministic answer surface through the real chat
endpoint: deterministic reads, refusals, clarifications and the free
local fallback — never a live provider call. ``runner.py`` drives the
cases; ``scripts/run_answer_eval.py`` is the CLI entry point and the
CI regression gate runs it.
"""
