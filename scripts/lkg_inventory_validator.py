"""Backward-compatible entry point for the canonical LKG evidence validator."""
import validate_lkg_evidence as _validator

aware = _validator.aware
canonical_origin = _validator.canonical_origin
candidate_is_qualified = _validator.candidate_is_qualified
https_url = _validator.https_url
main = _validator.main
not_future = _validator.not_future
origin_of = _validator.origin_of
parsed_https = _validator.parsed_https
validate_inventory = _validator.validate_inventory

if __name__ == "__main__":
    raise SystemExit(main())
