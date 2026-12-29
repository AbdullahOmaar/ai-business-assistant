#!/usr/bin/env python3
"""Verdict-before-merge gate.

Fails unless the PR body carries a verdict reference bound to the exact
current head SHA:

    verdict-record: <uuid of the اوس verdict record>
    verdict-head: <full 40-hex head SHA the verdict judged>

Any new commit moves the head and invalidates the verdict automatically:
the check fails until a new verdict is recorded for the new head.
"""
from __future__ import annotations

import os
import re
import sys

UUID_RE = re.compile(
    r"verdict-record:\s*([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12})"
)
HEAD_RE = re.compile(r"verdict-head:\s*([0-9a-fA-F]{40})")


def check(body: str, head_sha: str) -> list[str]:
    errors: list[str] = []
    record = UUID_RE.search(body or "")
    judged = HEAD_RE.search(body or "")
    if not record:
        errors.append("missing 'verdict-record: <uuid>' in PR body")
    if not judged:
        errors.append("missing 'verdict-head: <40-hex sha>' in PR body")
    elif judged.group(1).lower() != head_sha.lower():
        errors.append(
            f"verdict judged {judged.group(1).lower()} but current head is "
            f"{head_sha.lower()} -- verdict is void, new verdict required"
        )
    return errors


def main() -> int:
    body = os.environ.get("PR_BODY", "")
    head = os.environ.get("PR_HEAD_SHA", "")
    if not re.fullmatch(r"[0-9a-fA-F]{40}", head or ""):
        print("verdict-record check: PR_HEAD_SHA missing/invalid")
        return 1
    errors = check(body, head)
    for error in errors:
        print(f"verdict-record check: {error}")
    if errors:
        return 1
    print("verdict-record check: verdict present and bound to current head")
    return 0


if __name__ == "__main__":
    sys.exit(main())
