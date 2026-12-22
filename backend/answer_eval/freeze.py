"""Freeze wall-clock time for the eval (D3, 3A-963).

The golden set is pinned to NOW = 2026-06-15 10:00 UTC (12:00 Cairo),
the same instant the Reads Test Shop seed is written against. The chat
endpoint calls ``answer_read_question`` without ``now``, so the runner
freezes time by patching the ``datetime`` name inside the modules whose
answers depend on it (``assistant_reads`` for aging/windows, and
``assistant_intent`` for proposal payloads). Only ``now()`` is frozen;
``combine`` / constructors keep the real implementation, and the patch
is process-local to the runner (tests use ``monkeypatch`` instead).
"""
from __future__ import annotations

from datetime import UTC, datetime

#: The pinned instant for every golden case (12:00 Africa/Cairo).
NOW = datetime(2026, 6, 15, 10, 0, tzinfo=UTC)


class _FrozenDatetime(datetime):
    """A ``datetime`` whose ``now()`` always returns the pinned instant."""

    @classmethod
    def now(cls, tz=None):
        return NOW if tz is None else NOW.astimezone(tz)


def freeze_time() -> None:
    """Patch ``datetime`` in the answer-path modules to the pinned instant."""
    from app import assistant_intent, assistant_reads

    assistant_reads.datetime = _FrozenDatetime
    assistant_intent.datetime = _FrozenDatetime


def unfreeze_time() -> None:
    """Restore the real ``datetime`` in the answer-path modules."""
    from app import assistant_intent, assistant_reads

    assistant_reads.datetime = datetime
    assistant_intent.datetime = datetime
