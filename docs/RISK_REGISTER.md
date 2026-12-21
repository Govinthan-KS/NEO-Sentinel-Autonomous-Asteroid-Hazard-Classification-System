# NEO-Sentinel — Canonical Risk & Blocker Register

**Last Updated:** `2026-12-21` (Post-Phase 1 Implementation on branch `phase-1/production-foundation-repair`, commit `67d3278`)  
**Supersedes:** `docs/archive/phase0_plans/RISK_REGISTER_phase0.md` and `docs/archive/audit_2026-12-14/BLOCKERS_AND_RISKS.md`  
**Governance:** Single active risk & blocker register referenced by [docs/README.md](README.md).

**Priority Levels:**
- **P0 (Critical):** Production integrity failure, security/privacy vulnerability, legal contradiction, or catastrophic data-loss risk.
- **P1 (High):** Major scientific validity, reliability, MLOps, explainability, or CI quality-gate defect.
- **P2 (Medium):** Architectural, performance, observability, or maintainability debt.
- **P3 (Low):** Cleanup, metadata consistency, minor UX polish.

---

## P0 — Critical Blockers & Risks

| ID | Phase 1 Status | Title | Current Evidence (`2026-12-21`) | Remaining Action / Target Phase |
|---|---|---|---|---|
| **P0-01** | **CODE FIXED LOCALLY; PENDING LIVE ROLLOUT & SECRET CUTOVER** | **Supabase telemetry pooler timeout & HTTP 200 zero-masking** | `prediction_logger.py` now parses Transaction Pooler port `6543` + `?sslmode=require`, enforces transaction-pool-safe `SET LOCAL statement_timeout = '5000'`, uses thread-safe `_pool_lock`, `SELECT 1` liveness + socket eviction, and lazy cooldown recovery. `dashboard_routes.py` raises explicit HTTP `503` on outage instead of returning fake zeros. Committed DDL baseline in `db/migrations/0001_initial_predictions_baseline.sql`. Live DB probe earlier confirmed `70` real rows (`user_id` absent until `0002` applied). | **Owner Pre-Rollout:** Switch HF Spaces `DATABASE_URL` to port `6543` + percent-encoded password, apply `db/migrations/0001..0002`, and deploy. |
| **P0-02** | **GDRIVE BACKUP PACKAGED LOCALLY; WORKFLOW OVERWRITE DEFERRED TO PHASE 2** | **Ephemeral DVC overwrite pattern & `dvc gc` wipe risk (`84` MLflow-only hashes)** | All `232/232` historical DVC blobs (`MD5`+`SHA-256`) + `8/8` local backups verified intact (`Phase0Blobs=232/232`, `Phase0Local=8/8`). Owner Google Drive archive packaged & checksummed (`backups/NEO-Sentinel_Historical_DVC_GoogleDrive_Backup_2026-12-21.zip`, `1,863,981 bytes`, `sha256=f26005db3a3a7b45b5919db874dca739d7becbb00ca42949d6ad435518bd8da6`). Retained DagsHub primary remote; no `dvc gc` run. | **Owner Immediate:** Upload backup ZIP to private Google Drive & verify SHA-256. Enforce strict no-`dvc gc` rule. **Phase 2:** Durable incremental snapshot + Parquet archive. |
| **P0-03** | **CODE & MIGRATIONS FIXED LOCALLY; PENDING DB MIGRATION & RETENTION SIGN-OFF** | **Privacy Policy contradiction, unauthenticated `/dashboard/recent`, & missing per-user isolation** | `dashboard_routes.py` protects `/dashboard/recent` via `Depends(get_current_user)`, scopes queries strictly to `WHERE user_id = %s`, and **fails closed (`HTTP 503 privacy_migration_required`)** until migration `0002` adds `user_id`. Migration `0002` preserves all `70` legacy unattributed rows as `user_id = NULL` (never reassigned). Migration `0003` prepares opt-in `purge_expired_identifiable_predictions(30)` retention. `PrivacyPolicy.tsx` rewritten to disclose actual auth, storage, and retention state. | **Owner Pre-Rollout:** Apply `0002`, review & explicitly approve enabling `0003` / `pg_cron` 30-day purge schedule, and deploy. |
| **P0-04** | **FIXED LOCALLY (VERIFIED BY TESTS)** | **HTML injection in `/contact` email & missing payload bounds** | `routes.py` escapes `name`, `email`, `subject`, `message` with `html.escape(quote=True)`. `schemas.py` enforces strict lengths + regex email validation. Verified by `test_contact_html_escaping` & `test_contact_request_rejects_invalid_email_and_oversized_body`. | Deploy to production. |
| **P0-05** | **FIXED LOCALLY (0 PRODUCTION VULNS IN `npm audit`)** | **Frontend `xlsx@0.18.5` CVEs & spreadsheet formula injection** | Removed `xlsx` and replaced with `write-excel-file/browser` + non-breaking `npm audit fix`. `ExportMenu.tsx` preserves `.xlsx`/`.csv`/`.json`/`.pdf` exports and neutralizes `=`, `+`, `-`, `@`, `\t`, `\r` prefixes; `npm audit --omit=dev --audit-level=high` exits `0` (`found 0 vulnerabilities`). | Deploy frontend to Vercel. |
| **P0-06** | **FIXED LOCALLY; PENDING OWNER SECRET ROTATION** | **Unescaped `?` / `%` in `DATABASE_URL` password breaks standard DSN parsers** | `parse_database_url()` cleanly unquotes RFC-3986 credentials and preserves defensive fallback if legacy unencoded `?` appears in password before host. Tested by `test_parse_database_url_percent_encoded_port_6543` & `test_parse_database_url_legacy_unescaped_qmark_fallback`. | **Owner:** Rotate or percent-encode `DATABASE_URL` password cleanly in HF Spaces & `.env`. |

---

## P1 — High-Priority Scientific, Reliability, MLOps & Security Risks

| ID | Phase 1 Status | Title | Current Evidence (`2026-12-21`) | Remaining Action / Target Phase |
|---|---|---|---|---|
| **P1-01** | **INTENTIONALLY DEFERRED TO PHASE 2–3** | **Tiny 3-positive rolling ML splits & invalid legacy feature formulation** | Per Phase 1 scope constraint, ML training logic (`Arch 3` excluded) was not modified. Frozen research `research/` & `docs/research/` intact (`59/59` tests, `32/32` Stage 5 SHA-256 verified). | **Phase 2–3:** Integrate JPL SBDB/CAD incremental archive + research `Arch 3` selective classifier. |
| **P1-02** | **INTENTIONALLY DEFERRED TO PHASE 3** | **Stale-metric Champion Lock-In (`v18` unchanged since `2026-09-24`)** | `ChampionMetricsResponse` & `/ready` now expose serving vs registry telemetry for visibility; challenger benchmark redesign deferred to Phase 3. | **Phase 3:** Re-evaluate champion & challengers on identical `spkid`-disjoint holdout. |
| **P1-03** | **MITIGATED LOCALLY; PENDING DEPLOY & `HF_SPACE_HOST` VAR** | **HF Spaces 48h sleep cold-starts, slow boot, & stale Oct 4 deployment** | Added `health-monitor.yml` (24h scheduled `/health` + `/ready` + `/health/dependencies` check & Discord alert on failure — meaningful health verification rather than artificial traffic), graceful degraded startup (`predictor = None` returns `503`), and frontend cold-start waking banner in `Predict.tsx`. | **Owner:** Set GitHub repo `vars.HF_SPACE_HOST` (and optional `secrets.DISCORD_WEBHOOK_URL`) and merge to deploy latest commit. |
| **P1-04** | **PRODUCTION UX HOTFIXED; FULL TWO-STAGE SHAP DEFERRED TO PHASE 3** | **SHAP UI duplication/sign inversion/fixed scale & misleading anomaly/classification wording** | Consolidated `POST /predict?include_explanation=true` single-pass inference (`predictor.py`), added `output_space` + scalar `base_value` + raw `feature_value`s, fixed `ShapBars.tsx` single label column + dynamic axis + sign alignment, switched `Predict.tsx` labels to `PREDICTED POTENTIALLY HAZARDOUS` / `PREDICTED NON-HAZARDOUS`, disclaimer against impact probability, raw Isolation Forest score display (`anomaly_detection` config typo fix deferred or kept non-intrusive per trainer constraints). | **Phase 3:** Upgrade to research-validated Platt calibrated log-odds SHAP + ECDF anomaly percentiles. *(Note: `trainer.py:398` `anomaly_detector` key mismatch only touched if clean in Phase 1 — left untouched outside lint so training logic stayed frozen.)* |
| **P1-05** | **FIXED LOCALLY; PENDING REMOTE CI RUN** | **Broken production test suite & missing CI gates** | Deleted dead Airflow/Streamlit stubs; repaired unit + integration suites (`31 passed in 11.60s`), `ruff check src tests` clean (`0` errors), frontend `tsc -b` + `oxlint` (`0` errors) + `vite build` + `npm audit` (`0` vulns). Created `ci.yml` & gated `deploy.yml` (`tests/` separate from `research/tests/`). | Merge PR to main to activate live GitHub Actions `ci.yml` gate before `deploy.yml`. |
| **P1-06** | **FIXED LOCALLY (VERIFIED BY CONCURRENCY TEST)** | **Event-loop blocking, shadowed `/health`, unbounded MLflow calls, & missing `/ready`** | Blocking handlers converted to sync `def` threadpool; removed duplicate `/health` in `routes.py`; added `_BoundedTTLCache(maxsize=32, ttl_seconds=90.0)`; added `/ready` (`loaded_model.model_version`, `run_id`, DB state) and `/health/dependencies` (`200`/`503`). Verified by concurrency & API integration tests. | Deploy to HF Spaces. |
| **P1-07** | **FIXED LOCALLY; PENDING OWNER PROXY ENV VARS** | **Wildcard CORS, `HS256` JWKS risk, `SUPABASE_URL` boot check, & `X-Forwarded-For` trust** | `auth.py` restricts JWKS decode strictly to `["ES256", "ES384", "RS256", "PS256"]` and ignores `X-Forwarded-For` unless `TRUST_PROXY_HEADERS=true` (`TRUSTED_PROXY_COUNT`). `main.py` enforces explicit `CORS_ALLOWED_ORIGINS` allowlist. `docker/entrypoint.sh` requires `SUPABASE_URL`. | **Owner:** Configure `CORS_ALLOWED_ORIGINS`, `SUPABASE_URL`, and `TRUST_PROXY_HEADERS=true` in HF Spaces Secrets. |
| **P1-08** | **DEFERRED TO PHASE 2** | **Permissive, non-persistent Great Expectations validation gate** | Unchanged in Phase 1 per ML/data-pipeline freeze boundary. | **Phase 2:** Strict `mostly=1.0` rules, cross-field constraints, persistent validation logs. |

---

## P2 — Medium-Priority Debt & Operational Risks

| ID | Phase 1 Status | Title | Current State | Remaining Action |
|---|---|---|---|---|
| **P2-01** | **FIXED LOCALLY** | **Missing `concurrency:` in `retrain.yml`, missing workflow SHA/gate hygiene** | Added `concurrency: { group: retrain-pipeline, cancel-in-progress: false }` to `retrain.yml`; gated `deploy.yml` on `ci.yml` + post-deploy `/ready` & `/health/dependencies` verification; added `health-monitor.yml`. Note: GitHub Action tags remain standard pinned majors (`v4`/`v5`) unless owner opts for commit-SHA pinning later. | Set `vars.HF_SPACE_HOST` & merge to `main`. |
| **P2-02** | **FIXED LOCALLY (TERMINOLOGY & STATUS)** | **Double inference per click, broken toast parser, hardcoded UI badges & scientific phrasing** | `/predict?include_explanation=true` performs single inference pass; `toast.ts` parses Fetch API HTTP/JSON errors properly; `useServiceHealth.ts` drives live `/ready` indicators in `Home.tsx`/`Footer.tsx`/`Predict.tsx`; scientific wording aligned in `Home.tsx`/`About.tsx`/`Predict.tsx`/`Dashboard.tsx`. *(Full selective `Arch 3` wording remains Phase 3.)* | Deploy & test against live frontend. |
| **P2-03** | **PARTIALLY FIXED (APP LOGS REDACTED; LOCAL FILE CLEANUP & PUBLIC MLFLOW DEFERRED)** | **PII in logs & public MLflow tag/host metadata exposure** | `routes.py` & `auth.py` now log hashed/redacted user IDs & emails (`hash_identifier()`). Local `supabase_logs.csv` remains gitignored in workspace for owner inspection; public sanitized MLflow evidence/model cards belong to Phase 4. | **Owner:** Delete local `supabase_logs.csv` once no longer needed. **Phase 4:** Sanitized public MLflow proxy/replica. |
| **P2-04** | **FIXED LOCALLY** | **Raw exception leaks in API responses & root Docker container without `HEALTHCHECK`** | `main.py` assigns `X-Request-ID` correlation UUID and returns sanitized JSON `500`/`503` without internal stack/strings. `Dockerfile` runs as non-root `appuser` with `HEALTHCHECK` against `/health`. | Rebuild Docker image on HF Spaces deploy. |
| **P2-05** | **DEFERRED TO PHASE 4** | **Zero drift monitoring, validation ledger, or champion auto-archiving** | `health-monitor.yml` covers live API/DB monitoring in Phase 1; ML drift & Postgres pipeline ledger remain Phase 4. | **Phase 4:** Drift monitor + pipeline run ledger. |
| **P2-06** | **DEFERRED TO PHASE 2** | **Ingestion drops multi-approach IDs, dates & retries 4xx** | Unchanged in Phase 1 per ML/data-pipeline freeze boundary (`ingestion.py` only had unused-import cleanup). | **Phase 2:** JPL SBDB/CAD incremental ingestion. |
| **P2-07** | **FIXED LOCALLY (TEMPLATES); OWNER TOKEN REMAINS** | **Incomplete `.env.example` templates & expired local `GITHUB_TOKEN`** | Completed `.env.example` and `frontend/.env.example` with clear non-secret documentation; single `docs/README.md` index maintained. | **Owner:** Remove/rotate expired `GITHUB_TOKEN` in local `.env`. |

---

## P3 — Low-Priority Cleanup

| ID | Phase 1 Status | Title | Current State |
|---|---|---|---|
| **P3-01** | **FIXED LOCALLY** | **Confirmed-dead modules & unused log sink** | Removed `src/asteroid_classifier/ui/dashboard.py`, `models/registry.py`, `monitoring/logger.py`, `utils/helpers.py`, `docker/Dockerfile`, `docker/docker-compose.yml`, obsolete broken tests (`test_airflow_xcom.py`, `test_registry.py`, empty stubs), and `/tmp/asteroid_api.log` sink. |
| **P3-02** | **FIXED LOCALLY** | **License mismatch, `datetime.utcnow()`, missing 404 route** | Standardized `pyproject.toml` license to `Apache-2.0`; replaced `datetime.utcnow()` in `routes.py` with `datetime.now(timezone.utc)`; added `NotFound` fallback route in `App.tsx`; unified `Navbar.tsx`/`Footer.tsx` links. |

---

## External Access Blockers Status (Updated Post-Phase 1)

| ID | System | Current Status | Remaining Owner Action |
|---|---|---|---|
| **BLK-01** | **Supabase PostgreSQL Live DB** | Ready for owner rollout — DDL verified on port `6543` (`70` rows); migrations `0001..0003` + rollbacks ready locally; **NOT applied live**. | Rotate/encode `DATABASE_URL` password, verify transaction pooler `6543`, dry-run & apply `0001` & `0002` (plus optional `0003` after sign-off). |
| **BLK-02** | **Hugging Face Spaces Secrets & Deploy** | **External UI / deploy pending** — Space remains on Oct 4 commit `51110a89ee` until owner configures secrets & merges PR. | Update HF Spaces Secrets (`DATABASE_URL`, `SUPABASE_URL`, `CORS_ALLOWED_ORIGINS`, `TRUST_PROXY_HEADERS=true`, etc.) and merge to `main`. |
| **BLK-03** | **Vercel Frontend Production Env** | **External UI pending** | Confirm `VITE_API_BASE_URL`, `VITE_SUPABASE_URL`, `VITE_SUPABASE_ANON_KEY`, trigger deploy after merge, check browser console. |
| **BLK-04** | **GitHub Actions Repository Vars & Token** | **External UI pending** | Configure `vars.HF_SPACE_HOST` (+ optional `secrets.DISCORD_WEBHOOK_URL`) and rotate local expired `GITHUB_TOKEN`. |
