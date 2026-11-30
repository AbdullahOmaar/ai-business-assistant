"""Explicit confirmation guards for destructive actions (Wave A, 3A-970).

One rule, everywhere: a destructive action carries an explicit,
non-blank confirmation that the server validates BEFORE any effect,
rejecting NULL / empty / whitespace-only / wrong values explicitly —
never a silent ``(value or "")`` coalesce, never a missing body
slipping through.

The guards live in code AFTER authorization, never as
Pydantic-required fields: FastAPI validates the request body before
the endpoint runs, so a required field would turn a non-owner's 403
into a 422 and break the route/role matrix. Models keep optional
fields; the service or endpoint enforces the guard.

The helpers raise ValueError with a plain message; call sites convert
to the error type their layer uses (WorkflowError in services,
HTTPException 422 in endpoints).
"""

from __future__ import annotations


def is_blank(value: object) -> bool:
    """True when the value cannot serve as a confirmation: NULL, not a
    string, or blank after stripping."""
    return not isinstance(value, str) or not value.strip()


def require_text(value: object, *, what: str, min_length: int = 1) -> str:
    """Return the value stripped, or raise ValueError.

    ``what`` names the confirmation in the message (for example "A
    void reason"); ``min_length`` is measured after stripping, so a
    whitespace-only value fails even when it is long.
    """
    if is_blank(value):
        raise ValueError(f"{what} is required")
    text = str(value).strip()
    if len(text) < min_length:
        raise ValueError(f"{what} is required (at least {min_length} characters)")
    return text


def require_match(provided: object, *, expected: str, what: str) -> str:
    """Return the typed confirmation, or raise ValueError.

    The provided value must be present and non-blank (an explicit
    refusal, not a coalesce to "") and must equal ``expected`` exactly
    after stripping — a wrong value is refused with its own message,
    not lumped in with a blank one.
    """
    text = require_text(provided, what=what)
    if text != expected:
        raise ValueError(f"{what} does not match")
    return text
