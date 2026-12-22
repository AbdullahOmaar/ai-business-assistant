# Backend hosting notes

The backend remains FastAPI/Python and PostgreSQL; Firebase Authentication remains the identity provider. `backend/api/index.py` is the serverless entry point for Vercel when the Vercel project root directory is set to `backend`.

## Deployment behavior

- A Vercel project must use `backend` as its Root Directory and be linked to this Git repository.
- Runtime settings such as `DATABASE_URL`, `FIREBASE_PROJECT_ID`, `FIREBASE_SERVICE_ACCOUNT_JSON`, `CORS_ALLOWED_ORIGINS`, and optional `OPENAI_API_KEY` belong in the host's encrypted environment settings, never in Git. `BYOK_MASTER_KEY` (D5, 3A-961) is a platform secret in the same store: the Fernet master key that encrypts customer BYOK keys at rest. Without it, BYOK add/rotate/verify answer a designed 503 and the platform key (or the "not configured" message) still applies — never put any key value in code, docs, logs, or tickets.
- The service can start without a database configured, but database-dependent routes and readiness checks will not be production-ready until a PostgreSQL URL is supplied.
- Do not use a transient CI PostgreSQL service as the production database. GitHub Actions' PostgreSQL service is only for tests and is discarded after the workflow.
- Serverless deployment is a compatibility option, not a claim that Firebase Hosting runs Python. Cloud Run is the Google Cloud-native option for a persistent/containerized FastAPI service, and its billing requirements must be checked before use.

## BYOK master-key rotation (D5, 3A-961)

Customer keys are Fernet-encrypted under `BYOK_MASTER_KEY`. Rotating
the master key means re-encrypting every stored key under the new
master — the plaintext key is never written anywhere during the
rotation (decrypt with the old master in memory, encrypt with the
new one, same transaction).

1. Generate the new master key: `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`. Never paste it into chat, docs, or tickets.
2. Run `backend/scripts/rotate_byok_master_key.py` with the old master in `BYOK_MASTER_KEY_OLD` and the new master in `BYOK_MASTER_KEY` (both from the secret store, never from a file). The script re-encrypts every `byok_keys` row and reports the count; it refuses to run when either variable is missing and aborts without writing anything if any row fails to decrypt under the old master. Test it on synthetic data only — never on a real customer key outside the production database it belongs to.
3. Swap the `BYOK_MASTER_KEY` platform secret to the new value and redeploy/restart the API so every instance picks it up.
4. Verify: `GET /api/v1/businesses/{business_id}/byok-keys` still lists the keys (fingerprint + last4 unchanged — rotation does not change them) and one `POST .../verify` succeeds. A failed verify after rotation means the secret swap and the re-encryption disagree — stop, compare the secret value with the one the script used, and do NOT re-run the script with the values swapped (that would double-encrypt).
5. Delete the old master from the secret store only after step 4 passes. There is no rollback after the old master is deleted: a row encrypted under the new master cannot be decrypted by the old one, and vice versa.

## Health checks

`/health` checks process liveness. `/readyz` checks required production dependencies and should be used to confirm operational readiness after secrets and a durable database are configured.
