#!/usr/bin/env python3
"""Production smoke + release-loop verification for AIBA (3A-701, Phase 2 A1).

Runs the documented production smoke against the LIVE deployments and the
repo version chain, and reports whether the deployed state may be called
"live". Nothing here changes production code or configuration. The only
write is a disposable customer in the public demo business, deleted in
the same run (owner decision 2026-11-15 authorizes synthetic-data CRUD
in the environment labelled Production; the demo business is synthetic).

Two modes:
  --repo-only   only the repo version-chain check (no network; safe in CI).
  (default)     repo chain + 11 live smoke flows + divergence verdict.

Exit 0 only when every flow passes AND the repo chain, the live web
version and the live API version agree. A divergence is reported, never
hidden: at the time of writing the known state is web 1.17.0 vs API
1.13.0, and this script exits non-zero until the API release closes it.
The first demo-session call once took ~116s on a cold serverless
instance (Firebase Admin init); that call therefore gets a 180s timeout
plus one retry, and the runbook records the observation.
"""
from __future__ import annotations

import argparse
import http.client as http_client
import os
import json
import re
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

API_BASE = os.getenv("AIBA_LIVE_API_URL", "").rstrip("/")
WEB_BASE = os.getenv("AIBA_LIVE_WEB_URL", "").rstrip("/")
DEMO_BUSINESS_NAME = "Nile Star Trading Demo"

# version field -> (relative path, extractor)
REPO_VERSION_FIELDS = (
    "frontend/package.json",
    "frontend/package-lock.json",
    "frontend/src/app/build-info.ts",
    "frontend/public/sw.js",
    "backend/pyproject.toml",
    "backend/app/main.py",
    "release-guide.ts version",
    "release-guide.ts apiVersion",
)


def _read_json_version(path: Path) -> str | None:
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("version")
    except (OSError, ValueError, AttributeError):
        return None


def _search_version(path: Path, pattern: str) -> str | None:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    match = re.search(pattern, text)
    return match.group(1) if match else None


def read_repo_versions(root: Path) -> dict[str, str | None]:
    """Read every version field the release-guide spec pins, from the repo."""
    frontend = root / "frontend"
    backend = root / "backend"
    release_guide = frontend / "src" / "app" / "release-guide.ts"
    return {
        "frontend/package.json": _read_json_version(frontend / "package.json"),
        "frontend/package-lock.json": _read_json_version(frontend / "package-lock.json"),
        "frontend/src/app/build-info.ts": _search_version(
            frontend / "src" / "app" / "build-info.ts",
            r'"version"\s*:\s*"([^"]+)"',
        ),
        "frontend/public/sw.js": _search_version(
            frontend / "public" / "sw.js",
            r"CACHE_NAME\s*=\s*'aba-shell-v([^-']+)-",
        ),
        "backend/pyproject.toml": _search_version(
            backend / "pyproject.toml", r"(?m)^version\s*=\s*\"([^\"]+)\""
        ),
        "backend/app/main.py": _search_version(
            backend / "app" / "main.py", r'(?m)^\s*version="([^"]+)"'
        ),
        "release-guide.ts version": _search_version(
            release_guide, r"RELEASE_HISTORY\s*=\s*\[\s*\{\s*version:\s*'([^']+)'"
        ),
        "release-guide.ts apiVersion": _search_version(
            release_guide, r"RELEASE_HISTORY\s*=\s*\[\s*\{\s*version:\s*'[^']+',\s*apiVersion:\s*'([^']+)'"
        ),
    }


def chain_version(versions: dict[str, str | None]) -> str | None:
    """The agreed version when every readable field agrees, else None."""
    values = {v for v in versions.values() if v is not None}
    return values.pop() if len(values) == 1 else None


def divergence_lines(repo: str | None, web: str | None, api: str | None) -> list[str]:
    """Human-readable divergences between the three version surfaces."""
    lines: list[str] = []
    if repo is None:
        lines.append("repo version chain is inconsistent (see field list)")
    if web is not None and repo is not None and web != repo:
        lines.append(f"live web {web} != repo chain {repo}")
    if api is not None and repo is not None and api != repo:
        lines.append(f"live API {api} != repo chain {repo}")
    if web is not None and api is not None and web != api:
        lines.append(f"live web {web} != live API {api}")
    return lines


# --- Page integrity (B5, 3A-723): what scripts does the served page load? ---

def sha256_b64(text: str) -> str:
    """The base64 SHA-256 of a string, as a CSP hash token carries it."""
    import base64
    import hashlib

    return base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode()


def parse_page_scripts(html: str) -> dict[str, list[str]]:
    """Split a page's <script> tags into external srcs and inline bodies."""
    external: list[str] = []
    inline: list[str] = []
    for tag in re.finditer(r"<script\b[^>]*>(.*?)</script>", html, re.S | re.I):
        src = re.search(r'\bsrc=["\']([^"\']+)["\']', tag.group(0), re.I)
        if src:
            external.append(src.group(1))
        else:
            inline.append(tag.group(1))
    return {"external": external, "inline": inline}


def check_page_scripts(html: str, csp: str | None) -> tuple[bool, list[str]]:
    """Verify the served page's script inventory (B5 page integrity).

    Fails on: any script loaded from another origin; any external
    script that is not a same-origin hashed bundle (the Angular build
    emits name-<HASH>.js); any inline script whose SHA-256 is not
    pinned in the CSP; a missing CSP; or a script-src that allows
    'unsafe-inline' or a wildcard. A CSP hash that matches no served
    inline script is reported as an informational note only — the live
    CSP lags the repo until the next web deploy, so an orphan hash is
    not a live failure.
    """
    notes: list[str] = []
    scripts = parse_page_scripts(html)
    ok = True
    for src in scripts["external"]:
        if re.match(r"https?://", src, re.I):
            notes.append(f"third-party script src: {src}")
            ok = False
        elif not re.match(r"^[A-Za-z0-9_.-]+-[A-Z0-9]{8}\.js$", src):
            notes.append(f"external script is not a hashed bundle: {src}")
            ok = False
    if csp is None:
        notes.append("no Content-Security-Policy header")
        return False, notes
    script_src = ""
    match = re.search(r"script-src\s+([^;]+)", csp)
    if match:
        script_src = match.group(1)
    if "'unsafe-inline'" in script_src or "*" in script_src:
        notes.append("script-src allows 'unsafe-inline' or a wildcard")
        ok = False
    pinned = set(re.findall(r"'sha256-([^']+)'", script_src))
    for body in scripts["inline"]:
        digest = sha256_b64(body)
        if digest not in pinned:
            notes.append("inline script not pinned by a CSP sha256 hash")
            ok = False
    served = {sha256_b64(body) for body in scripts["inline"]}
    for token in sorted(pinned - served):
        notes.append(f"orphan CSP hash (matches no served inline script): sha256-{token[:12]}…")
    if not notes:
        notes.append(
            f"{len(scripts['external'])} same-origin hashed script(s), "
            f"{len(scripts['inline'])} inline script(s) pinned by CSP"
        )
    return ok, notes


@dataclass
class Flow:
    name: str
    ok: bool
    seconds: float
    detail: str


@dataclass
class SmokeResult:
    flows: list[Flow] = field(default_factory=list)
    web_version: str | None = None
    web_commit: str | None = None
    api_version: str | None = None
    api_commit: str | None = None

    def passed(self) -> bool:
        return all(f.ok for f in self.flows)


def http(
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    body: dict | None = None,
    timeout: float = 120.0,
    retries: int = 2,
) -> tuple[int, dict[str, str], str, float]:
    """One HTTP call; returns (status, headers, text, seconds).

    Non-2xx statuses are returned, not raised (the caller decides what
    they mean). Transport failures (URLError, RemoteDisconnected,
    IncompleteRead, socket errors — OSError and http_client.HTTPException)
    retry twice by default: a cold serverless instance dropped connections
    outright in the first live runs, and a single dropped connection is
    not evidence the deployment is down. If every attempt fails, the call
    returns status 0 (never raises) so the caller records it as a failed
    flow and the run still reaches its verdict — a smoke script must never
    crash before printing what it did observe.
    """
    payload = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=payload, method=method)
    for key, value in (headers or {}).items():
        request.add_header(key, value)
    if payload is not None:
        request.add_header("Content-Type", "application/json")
    attempt = 0
    while True:
        started = time.monotonic()
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return (
                    response.status,
                    {k.lower(): v for k, v in response.headers.items()},
                    response.read().decode("utf-8", "replace"),
                    time.monotonic() - started,
                )
        except urllib.error.HTTPError as exc:
            return (
                exc.code,
                {k.lower(): v for k, v in exc.headers.items()},
                exc.read().decode("utf-8", "replace"),
                time.monotonic() - started,
            )
        except (OSError, http_client.HTTPException):
            # URLError, RemoteDisconnected, IncompleteRead, timeouts.
            attempt += 1
            if attempt > retries:
                return (0, {}, "", time.monotonic() - started)
            time.sleep(2.0)


def _json(text: str) -> dict | list | None:
    try:
        parsed = json.loads(text)
    except ValueError:
        return None
    return parsed if isinstance(parsed, (dict, list)) else None


def _live_access_headers() -> tuple[dict[str, str], str]:
    """Build optional Cloudflare Access headers from the runner environment.

    Credentials are never logged or persisted. Public origins need no headers;
    protected origins require both values and fail closed when only one exists.
    """
    client_id = os.getenv("CF_ACCESS_CLIENT_ID", "").strip()
    client_secret = os.getenv("CF_ACCESS_CLIENT_SECRET", "").strip()
    if not client_id and not client_secret:
        return {}, "not configured; origin is expected to be publicly reachable"
    if not client_id or not client_secret:
        return {}, "incomplete: both Cloudflare Access environment values are required"
    return {
        "CF-Access-Client-Id": client_id,
        "CF-Access-Client-Secret": client_secret,
    }, "configured"


def run_live(
    api_base: str, web_base: str, *, timeout: float = 120.0, skip_write: bool = False
) -> SmokeResult:
    """Run the 11 live smoke flows against the production deployments."""
    result = SmokeResult()
    try:
        api_base = validate_origin(api_base, "API")
        web_base = validate_origin(web_base, "Web")
    except ValueError as exc:
        result.flows.append(Flow("origin-config", False, 0.0, str(exc)))
        return result
    web_access_headers, web_access_note = _live_access_headers()
    if web_access_note.startswith("incomplete:"):
        result.flows.append(Flow("web-access-config", False, 0.0, web_access_note))
        return result

    def record(name: str, ok: bool, seconds: float, detail: str) -> None:
        result.flows.append(Flow(name, ok, seconds, detail))

    # 1. Web shell + security headers (one response carries both checks).
    status, headers, shell_html, secs = http(
        "GET", f"{web_base}/", timeout=timeout
    )
    expected_headers = {
        "content-security-policy": None,
        "x-frame-options": "DENY",
        "x-content-type-options": "nosniff",
        "referrer-policy": None,
        "permissions-policy": None,
        "strict-transport-security": None,
    }
    missing = [
        name
        for name, want in expected_headers.items()
        if name not in headers or (want is not None and headers[name] != want)
    ]
    record(
        "web-shell",
        status == 200 and not missing,
        secs,
        f"HTTP {status}" + (f"; missing/wrong headers: {', '.join(missing)}" if missing else "; security headers present"),
    )

    # 2. Page integrity: the served page's script inventory (B5).
    #    Every script src is fetched too — a missing or tampered bundle fails.
    scripts_ok, script_notes = check_page_scripts(
        shell_html, headers.get("content-security-policy")
    )
    fetched_ok = True
    if status == 200:
        for src in parse_page_scripts(shell_html)["external"]:
            if re.match(r"https?://", src, re.I):
                continue
            fetch_status, _h, _t, _s = http(
                "GET", f"{web_base}/{src.lstrip('/')}",
                headers=web_access_headers, timeout=timeout
            )
            if fetch_status != 200:
                fetched_ok = False
                script_notes.append(f"script src did not return 200: {src} (HTTP {fetch_status})")
    record(
        "web-scripts",
        status == 200 and scripts_ok and fetched_ok,
        secs,
        "; ".join(script_notes) if script_notes else f"HTTP {status}",
    )

    # 3. Live web version from the served service worker.
    status, _headers, text, secs = http(
        "GET", f"{web_base}/sw.js", headers=web_access_headers, timeout=timeout
    )
    match = re.search(r"CACHE_NAME\s*=\s*'aba-shell-v([^-']+)-([0-9a-f]+)'", text)
    if match:
        result.web_version, result.web_commit = match.group(1), match.group(2)
    record(
        "web-version",
        status == 200 and match is not None,
        secs,
        f"HTTP {status}; CACHE_NAME v{result.web_version or '?'} commit {result.web_commit or '?'}",
    )

    # 4. API liveness (process only; does not imply database readiness).
    status, _headers, text, secs = http("GET", f"{api_base}/health", timeout=timeout)
    record(
        "api-health",
        status == 200 and _json(text) == {"status": "ok"},
        secs,
        f"HTTP {status}",
    )

    # 5. Live API version.
    status, _headers, text, secs = http("GET", f"{api_base}/version", timeout=timeout)
    body = _json(text)
    if isinstance(body, dict):
        result.api_version = body.get("version")
        result.api_commit = body.get("commit")
    record(
        "api-version",
        status == 200 and isinstance(body, dict) and body.get("environment") == "production",
        secs,
        f"HTTP {status}; version {result.api_version or '?'} commit {result.api_commit or '?'}",
    )

    # 6. API readiness: a real SELECT 1 against the production database.
    status, _headers, text, secs = http("GET", f"{api_base}/readyz", timeout=timeout)
    record(
        "api-readyz",
        status == 200 and _json(text) == {"status": "ready"},
        secs,
        f"HTTP {status}",
    )

    # 7. Interactive API docs must stay gated in production (404 by design).
    docs_statuses = {}
    docs_secs = 0.0
    for path in ("/docs", "/redoc", "/openapi.json"):
        status, _headers, _text, secs = http("GET", f"{api_base}{path}", timeout=timeout)
        docs_statuses[path] = status
        docs_secs += secs
    record(
        "api-docs-gated",
        all(code == 404 for code in docs_statuses.values()),
        docs_secs,
        "; ".join(f"{path} {code}" for path, code in docs_statuses.items()),
    )

    # --skip-write is strictly read-only: it exits before the demo-session
    # POST, which itself commits a rate-limit upsert. Authenticated demo reads
    # are skipped too because they require minting that session first.
    #    180s + one retry: the first call once took ~116s on a cold
    #    serverless instance (Firebase Admin init).
    if skip_write:
        for name in ("demo-session", "demo-auth", "demo-reads", "demo-write-cycle"):
            record(name, True, 0.0, "skipped (--skip-write; no write request issued)")
        return result

    status, _headers, text, secs = http(
        "POST",
        f"{api_base}/api/v1/demo/session",
        timeout=180.0,
    )
    body = _json(text)
    custom_token = body.get("custom_token") if isinstance(body, dict) else None
    record(
        "demo-session",
        status == 200 and bool(custom_token),
        secs,
        f"HTTP {status}" + (f" in {secs:.1f}s" if secs > 10 else ""),
    )
    if not custom_token:
        return result

    # 9. Exchange the custom token and read the demo business.
    #    The Firebase web API key is a public client key, read from the
    #    live public runtime-config.json.
    id_token = None
    demo_business_id = None
    started = time.monotonic()
    status, _headers, text, _secs = http(
        "GET", f"{web_base}/runtime-config.json",
        headers=web_access_headers, timeout=timeout
    )
    config = _json(text)
    api_key = config.get("firebase", {}).get("apiKey") if isinstance(config, dict) else None
    if api_key:
        status, _headers, text, _secs = http(
            "POST",
            f"https://identitytoolkit.googleapis.com/v1/accounts:signInWithCustomToken?key={api_key}",
            body={"token": custom_token, "returnSecureToken": True},
            timeout=timeout,
        )
        exchanged = _json(text)
        id_token = exchanged.get("idToken") if isinstance(exchanged, dict) else None
    auth_headers = {"Authorization": f"Bearer {id_token}"} if id_token else {}
    if id_token:
        status, _headers, text, _secs = http(
            "GET", f"{api_base}/api/v1/businesses", headers=auth_headers, timeout=timeout
        )
        businesses = _json(text)
        if isinstance(businesses, list):
            demo = next((b for b in businesses if b.get("name") == DEMO_BUSINESS_NAME), None)
            demo_business_id = demo.get("id") if demo else None
    record(
        "demo-auth",
        bool(id_token) and bool(demo_business_id),
        time.monotonic() - started,
        f"token {'minted' if id_token else 'missing'}; demo business {'found' if demo_business_id else 'missing'}",
    )
    if not id_token or not demo_business_id:
        return result

    # 10. Authenticated workspace reads (customers + invoices).
    auth_headers = {"Authorization": f"Bearer {id_token}"}
    started = time.monotonic()
    status_c, _h, text_c, _s = http(
        "GET", f"{api_base}/api/v1/businesses/{demo_business_id}/customers",
        headers=auth_headers, timeout=timeout,
    )
    customers = _json(text_c)
    status_i, _h, text_i, _s = http(
        "GET", f"{api_base}/api/v1/businesses/{demo_business_id}/invoices",
        headers=auth_headers, timeout=timeout,
    )
    invoices = _json(text_i)
    record(
        "demo-reads",
        status_c == 200 and isinstance(customers, list)
        and status_i == 200 and isinstance(invoices, list),
        time.monotonic() - started,
        f"customers HTTP {status_c} ({len(customers) if isinstance(customers, list) else '?'} rows); "
        f"invoices HTTP {status_i} ({len(invoices) if isinstance(invoices, list) else '?'} rows)",
    )

    # 11. Synthetic write cycle inside the demo business only: create a
    #    throwaway customer, verify it reads back, delete it in a finally.
    started = time.monotonic()
    created_id = None
    try:
        stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
        status, _h, text, _s = http(
            "POST",
            f"{api_base}/api/v1/businesses/{demo_business_id}/customers",
            headers=auth_headers,
            body={"name": f"AIBA-SMOKE throwaway {stamp}"},
            timeout=timeout,
        )
        created = _json(text)
        created_id = created.get("id") if isinstance(created, dict) else None
        if status != 201 or not created_id:
            record("demo-write-cycle", False, time.monotonic() - started, f"create HTTP {status}")
            return result
        status, _h, text, _s = http(
            "GET", f"{api_base}/api/v1/businesses/{demo_business_id}/customers",
            headers=auth_headers, timeout=timeout,
        )
        rows = _json(text)
        present = isinstance(rows, list) and any(r.get("id") == created_id for r in rows)
        if not present:
            record("demo-write-cycle", False, time.monotonic() - started, "created row did not read back")
            return result
        record("demo-write-cycle", True, time.monotonic() - started, f"create 201, read back, id {created_id[:8]}…")
    finally:
        if created_id:
            status, _h, _t, _s = http(
                "DELETE",
                f"{api_base}/api/v1/businesses/{demo_business_id}/customers/{created_id}",
                headers=auth_headers,
                timeout=timeout,
            )
            if status != 204:
                result.flows[-1].ok = False
                result.flows[-1].detail += f"; cleanup DELETE returned HTTP {status} — leftover id {created_id}"
    return result


def validate_origin(value: str, label: str) -> str:
    parsed = urlsplit(value)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
            or parsed.query or parsed.fragment or parsed.path not in ("", "/")):
        raise ValueError(f"{label} must be an exact HTTPS origin without credentials or path.")
    host = parsed.hostname.lower().rstrip(".")
    if label == "API" and host.endswith((".vercel.app", ".pages.dev")):
        raise ValueError("Legacy Vercel and Pages preview API hosts are forbidden.")
    return f"https://{host}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AIBA production smoke + release-loop verification (3A-701).")
    parser.add_argument("--api", default=API_BASE, help="Configured persistent container API origin.")
    parser.add_argument("--web", default=WEB_BASE, help="Configured persistent production web origin.")
    parser.add_argument("--repo-root", default=None, help="Repo root (default: parent of scripts/).")
    parser.add_argument("--repo-only", action="store_true", help="Only the repo version-chain check (no network).")
    parser.add_argument("--skip-write", action="store_true", help="Strict read-only mode: skip demo-session POST, auth, demo reads, and synthetic customer writes.")
    parser.add_argument("--timeout", type=float, default=120.0, help="Per-request timeout in seconds.")
    args = parser.parse_args(argv)

    root = Path(args.repo_root) if args.repo_root else Path(__file__).resolve().parents[1]
    started = time.monotonic()
    versions = read_repo_versions(root)
    repo = chain_version(versions)

    print(f"production-smoke  repo={root}  at {datetime.now(UTC).isoformat()}")
    print("--- repo version chain ---")
    for name in REPO_VERSION_FIELDS:
        print(f"  {name}: {versions.get(name) or 'MISSING'}")
    print(f"  chain: {repo or 'INCONSISTENT'}")
    if args.repo_only:
        print(f"RESULT: {'PASS' if repo else 'FAIL'} — repo chain {'consistent' if repo else 'inconsistent'}")
        return 0 if repo else 1
    if not args.api or not args.web:
        parser.error("AIBA_LIVE_API_URL and AIBA_LIVE_WEB_URL must be configured; no preview or legacy fallback is permitted.")

    result = run_live(args.api, args.web, timeout=args.timeout, skip_write=args.skip_write)
    print("--- live smoke flows ---")
    for flow in result.flows:
        mark = "PASS" if flow.ok else "FAIL"
        print(f"  {mark} {flow.name} ({flow.seconds:.1f}s) — {flow.detail}")
    print("--- divergence verdict ---")
    print(f"  repo chain: {repo or 'INCONSISTENT'}")
    print(f"  live web: {result.web_version or '?'} (commit {result.web_commit or '?'})")
    print(f"  live API: {result.api_version or '?'} (commit {result.api_commit or '?'})")
    divergences = divergence_lines(repo, result.web_version, result.api_version)
    for line in divergences:
        print(f"  DIVERGENCE: {line}")
    ok = result.passed() and not divergences
    total = time.monotonic() - started
    print(f"RESULT: {'PASS' if ok else 'FAIL'} — {len(result.flows)} flows in {total:.1f}s"
          + ("; no divergence" if not divergences else "; divergence present"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
