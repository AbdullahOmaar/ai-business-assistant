"""Shared optional supplier email normalization and validation."""
from email_validator import EmailNotValidError, validate_email


def normalize_supplier_email(value: object) -> str | None:
    """Return a normalized optional email; blank values are stored as NULL."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("Supplier email must be a valid email address.")
    candidate = value.strip()
    if not candidate:
        return None
    if len(candidate) > 254:
        raise ValueError("Supplier email must be 254 characters or fewer.")
    try:
        return validate_email(candidate, check_deliverability=False).normalized
    except EmailNotValidError as exc:
        raise ValueError("Supplier email must be a valid email address.") from exc
