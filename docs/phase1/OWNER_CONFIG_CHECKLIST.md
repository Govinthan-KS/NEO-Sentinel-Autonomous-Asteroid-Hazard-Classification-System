# NEO-Sentinel — Phase 1 Owner Configuration & Rollout Checklist

**Created:** `2026-12-21`  
**Branch Ready Locally:** `phase-1/production-foundation-repair`  
**Important:** Phase 1 changes have been implemented and verified **locally only**. Zero commits have been pushed, zero secrets modified, zero database migrations executed, and zero services deployed. Complete Sections 1–5 in order before merging to `main`.

---

## 1. Independent Google Drive Data Preservation (`P0-02`)

1. Locate the locally generated archival ZIP and SHA-256 sidecar:
   - Archive: `backups/NEO-Sentinel_Historical_DVC_GoogleDrive_Backup_2026-12-21.zip` (`1,863,981 bytes`, `478` files)
   - Sidecar: `backups/NEO-Sentinel_Historical_DVC_GoogleDrive_Backup_2026-12-21.zip.sha256`
   - Expected SHA-256: `f26005db3a3a7b45b5919db874dca739d7becbb00ca42949d6ad435518bd8da6`
2. Upload both files to an **owner-controlled Google Drive** folder (private backup storage, zero recurring cost).
3. Verify the uploaded file checksum matches `f26005db3a3a7b45b5919db874dca739d7becbb00ca42949d6ad435518bd8da6`.
4. Confirm team operational rule: **NEVER run `dvc gc`** against DagsHub (`84` May–Jul 2026 dataset snapshots exist in DagsHub remote only by MLflow hash reference, outside `main` Git history).
5. Retain DagsHub (`https://dagshub.com/Govinthan-KS/asteroid-hazard-classifier.dvc`) as the primary DVC remote.

---

## 2. Supabase Credentials & Database Migrations (`P0-01`, `P0-03`, `P0-06`)

> **CRITICAL:** Apply migrations in strict numerical order (`0001` -> `0002`, and optionally `0003` only after privacy sign-off). Until `0002` is applied, `GET /dashboard/recent` intentionally fails closed with **HTTP `503 privacy_migration_required`** to guarantee cross-user isolation.

1. **Rotate / Percent-Encode DB Password (`P0-06`):**
   - Generate a clean database password or RFC-3986 percent-encode special characters (`?` -> `%3F`, `%` -> `%25`, `@` -> `%40`).
   - Construct the Supabase **Transaction Pooler** DSN on port **`6543`**:
     ```text
     postgresql://postgres.<PROJECT_REF>:<URL_ENCODED_PASSWORD>@aws-1-ap-northeast-2.pooler.supabase.com:6543/postgres?sslmode=require
     ```
2. **Dry-Run Migrations First (non-destructive transaction rollback test):**
   - Using `psql` against your Supabase session/pooler connection (or staging DB):
     ```bash
     psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -c "BEGIN;" \
       -f db/migrations/0001_initial_predictions_baseline.sql \
       -f db/migrations/0002_add_user_id_and_rls.sql \
       -f db/migrations/0003_retention_30d_identifiable_history.sql \
       -c "ROLLBACK;"
     ```
3. **Apply Mandatory Migrations (`0001` + `0002`):**
   ```bash
   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f db/migrations/0001_initial_predictions_baseline.sql
   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f db/migrations/0002_add_user_id_and_rls.sql
   ```
   - Verify via queries in [`db/migrations/README.md`](../../db/migrations/README.md): confirm `public.predictions` has `14` columns, `6` indexes, `RLS = true`, `2` authenticated RLS policies, and existing legacy `70` rows remain `user_id IS NULL`.
4. **Owner Privacy Decision — Optional `0003` 30-Day Retention Schedule (`P0-03`):**
   - [db/migrations/0003_retention_30d_identifiable_history.sql](../../db/migrations/0003_retention_30d_identifiable_history.sql) creates `public.purge_expired_identifiable_predictions(retention_days integer DEFAULT 30)` which deletes only rows with `user_id IS NOT NULL` older than `30` days (leaving anonymous legacy rows intact).
   - Decide whether to apply `0003` and enable daily `pg_cron` execution (uncomment the `cron.schedule(...)` block in Supabase SQL Editor if approved; check if `pg_cron` extension is enabled in your Supabase project first).
   - **Rollback paths ready if needed:** [`db/migrations/rollback/0003_rollback.sql`](../../db/migrations/rollback/0003_rollback.sql) and [`db/migrations/rollback/0002_rollback.sql`](../../db/migrations/rollback/0002_rollback.sql).

---

## 3. Hugging Face Spaces Repository Secrets (`BLK-02`, `P0-01`, `P1-07`)

Update **Settings -> Variables and Secrets** in the backend Hugging Face Space before deploying:

| Secret / Variable | Required Value / Guidance |
|---|---|
| `DATABASE_URL` | Updated Transaction Pooler port **`6543`** DSN with RFC-3986 encoded password and `?sslmode=require`. |
| `SUPABASE_URL` | `https://<PROJECT_REF>.supabase.co` (**now enforced at boot by `docker/entrypoint.sh`**). |
| `CORS_ALLOWED_ORIGINS` | Comma-separated exact origins, e.g. `https://<your-vercel-app>.vercel.app,http://localhost:5173`. Do **not** leave `*` in production. |
| `TRUST_PROXY_HEADERS` | Set to `true` behind Hugging Face Space reverse proxy so rate-limiting identifies distinct client IPs rather than collapsing to one proxy IP. |
| `TRUSTED_PROXY_COUNT` | Set to `1` (adjust only if additional proxy hops sit in front of HF Spaces). |
| `DAGSHUB_USER_NAME` / `DAGSHUB_REPO_OWNER` / `DAGSHUB_REPO_NAME` / `DAGSHUB_TOKEN` | Existing DagsHub / MLflow tracking credentials. |
| `MLFLOW_TRACKING_URI` | `https://dagshub.com/Govinthan-KS/asteroid-hazard-classifier.mlflow` |
| `RESEND_API_KEY` & `CONTACT_DESTINATION_EMAIL` | Existing Resend contact form delivery secrets. |
| `NASA_API_KEY` | Existing NASA NeoWs API key (used by retraining workflow). |

---

## 4. GitHub Actions Variables, Secrets & Local Cleanup (`BLK-03`, `BLK-04`, `P1-03`)

1. **GitHub Repository Variables (Settings -> Secrets and variables -> Actions -> Variables):**
   - `HF_SPACE_HOST`: Exact backend hostname (without scheme), e.g. `govinthan-ks-asteroid-hazard-classifier.hf.space` (required by `.github/workflows/deploy.yml` post-deploy `/ready` + `/health/dependencies` check and `.github/workflows/health-monitor.yml`).
2. **GitHub Repository Secrets (Verify Existing + Optional Alerting):**
   - Confirm `HF_TOKEN` (used by `deploy.yml` sync to HF Spaces) and `NASA_API_KEY` / `DAGSHUB_TOKEN` (used by `retrain.yml`).
   - Optional (zero cost): Add `DISCORD_WEBHOOK_URL` if you want `.github/workflows/health-monitor.yml` to send alerts when `/ready` or `/health/dependencies` degrades.
3. **Vercel Frontend Environment Variables:**
   - Confirm `VITE_API_BASE_URL` points to `https://<HF_SPACE_HOST>` (no trailing slash).
   - Confirm `VITE_SUPABASE_URL` and `VITE_SUPABASE_ANON_KEY` match your Supabase project.
4. **Local Hygiene:**
   - Remove or rotate expired `GITHUB_TOKEN` in your local `.env`.
   - Delete gitignored diagnostic dump `supabase_logs.csv` in repo root once review is finished.

---

## 5. Review, Merge & Post-Rollout Verification

1. Review the local diff: `git diff main..phase-1/production-foundation-repair`
2. Open PR / merge `phase-1/production-foundation-repair` -> `main` (ONLY after completing Sections 1–4).
3. Confirm GitHub Actions `CI` (`ci.yml`) runs and passes before `Deploy to Hugging Face Spaces` (`deploy.yml`) triggers.
4. Verify live endpoints after deploy completes:
   - `GET https://<HF_SPACE_HOST>/health` -> HTTP `200`, `{"status": "ok"}`.
   - `GET https://<HF_SPACE_HOST>/ready` -> HTTP `200`, `status: "ready"`, `loaded_model.loaded: true`, `loaded_model.model_version`, `loaded_model.run_id`, `dependencies.database.healthy: true`.
   - `GET https://<HF_SPACE_HOST>/health/dependencies` -> HTTP `200`.
   - `GET https://<HF_SPACE_HOST>/dashboard/summary` -> `total_predictions >= 70`.
   - `GET https://<HF_SPACE_HOST>/dashboard/recent` (unauthenticated) -> HTTP `401 Unauthorized`.
5. Sign in via Google OAuth on the live Vercel frontend:
   - Run one test prediction on `/predict` -> verify single inference request (`?include_explanation=true`), SHAP bar signs/labels/units match output, and raw Isolation Forest score renders cleanly.
   - Open `/dashboard` -> verify summary telemetry increments `+1`, recent table shows **only your signed-in account's new prediction** (none of the 70 legacy unattributed rows or other users' predictions), and `.xlsx` / `.csv` export downloads cleanly.
