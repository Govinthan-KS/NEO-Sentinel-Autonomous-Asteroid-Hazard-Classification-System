> [!NOTE]
> **ARCHIVED DOCUMENT — EXECUTED IN PHASE 1 (`2026-12-21`)**  
> This execution plan guided Phase 1 implementation on branch `phase-1/production-foundation-repair` (with approved architectural overrides such as transaction-pooled `SET LOCAL statement_timeout`, fail-closed private `user_id` prediction history, `/ready` + `/health/dependencies` separation, meaningful scheduled health monitoring instead of artificial keepalive traffic, and Google Drive off-machine backup packaging).  
> For actual implemented behavior and verification evidence, see **[docs/phase1/PHASE_1_COMPLETION_REPORT.md](../../phase1/PHASE_1_COMPLETION_REPORT.md)**, **[docs/RISK_REGISTER.md](../../RISK_REGISTER.md)**, and **[docs/README.md](../../README.md)**.

---

# NEO-Sentinel — Actionable Phase 1 Implementation Plan

**Prepared:** `2026-12-21` (Following completion of Phase 0 Foundational Recovery)  
**Goal:** Restore reliable production telemetry, eliminate all remaining P0 security & privacy defects, resolve Hugging Face Spaces cold-start reliability, repair automated tests & CI quality gates, and clean up dead code — **at zero additional recurring cost**, while preserving the dark glassmorphic frontend visual identity and keeping all `research/` and `docs/research/` artifacts 100% frozen.

---

## 0. Mandatory Pre-Phase-1 Owner Actions (External Configuration — Cannot Be Done Locally)

Before deploying Phase 1 code, the project owner must perform 5 brief configuration actions in external dashboards:

1. **Supabase / Hugging Face Spaces `DATABASE_URL` Cutover (`P0-01`, `P0-06`):**
   - Switch `DATABASE_URL` in **HF Spaces → Settings → Repository Secrets** (and local `.env`) from Session Pooler port **`5432`** to Transaction Pooler port **`6543`** with `?sslmode=require`.
   - Rotate (or RFC 3986 percent-encode) the database password so it contains no unescaped `?` or `%` characters.
2. **Verify Remaining HF Spaces Repository Secrets (`BLK-02`):**
   - Confirm `SUPABASE_URL`, `RESEND_API_KEY`, `CONTACT_DESTINATION_EMAIL`, `CORS_ALLOWED_ORIGINS` (exact Vercel production URL), `DAGSHUB_TOKEN`, `DAGSHUB_REPO_OWNER`, `DAGSHUB_REPO_NAME`, `MLFLOW_TRACKING_URI`, and `NASA_API_KEY` are populated in HF Spaces Secrets.
3. **Approve Telemetry Privacy & Retention Policy (`P0-03`):**
   - Confirm whether `/dashboard/recent` should require JWT authentication (recommended) and confirm retention window (e.g., 90-day or 30-day scheduled cleanup vs. anonymized aggregate retention) so `PrivacyPolicy.tsx` matches reality verbatim.
4. **Mirror Phase 0 Historical Backup Off-Machine (`P0-02`):**
   - Upload a compressed copy of `backups/phase0_historical_dvc_archive/` (`~3.8 MB`) to a private GitHub Release or free Cloudflare R2 bucket, and enforce a strict team rule prohibiting `dvc gc`.
5. **Rotate Expired Local `GITHUB_TOKEN` & Check Vercel Env Vars (`BLK-03`, `BLK-04`):**
   - Remove/rotate the expired `GITHUB_TOKEN` in local `.env` and confirm Vercel production env vars (`VITE_API_BASE_URL`, `VITE_SUPABASE_URL`, `VITE_SUPABASE_ANON_KEY`).

---

## 1. Workstream A — Supabase Telemetry Recovery & Schema Governance (`P0-01`, `P0-06`)

**Files to Create / Edit:**
- **Create:** `db/migrations/0001_initial_predictions.sql` — Commit the exact verified live `public.predictions` DDL, all 5 indexes (`predictions_pkey`, `idx_predictions_created_at`, `idx_predictions_hazardous`, `idx_predictions_anomaly`, `idx_predictions_model_run`), and `ALTER TABLE public.predictions ENABLE ROW LEVEL SECURITY;` (reproducing the verified Supabase schema in version control).
- **Edit:** `src/asteroid_classifier/data/prediction_logger.py`
  1. Replace brittle `.split("://")`/`.split("/")` parsing with `urllib.parse.urlparse()` (handling query strings cleanly, defaulting `sslmode="require"` when not explicitly `disable`, and falling back gracefully to component env vars if needed).
  2. Add TCP keepalives (`keepalives=1, keepalives_idle=30, keepalives_interval=10, keepalives_count=5`) and `connect_timeout=5`.
  3. Add a lightweight `check_db_health()` helper executing `SELECT 1` with dead-connection eviction (`pool.putconn(conn, close=True)` on `OperationalError`/`InterfaceError`) and lazy pool re-initialization if initial boot hit a transient timeout.
  4. Return structured boolean/status rather than silently swallowing errors; log sanitized error class + SQLSTATE (never DSN or password).
- **Edit:** `src/asteroid_classifier/api/dashboard_routes.py`
  1. Never mask DB outages as fake HTTP `200` zeros: when `_db_pool is None` or a query raises `OperationalError`, return explicit HTTP `503 Service Unavailable` with `{"error": "telemetry_unavailable", "db_healthy": false}` (or include `db_healthy: false` on `/ready`).
  2. Add `conn.rollback()` and `pool.putconn(conn, close=True)` on broken connections so stale sockets never poison the pool.
  3. Update `/dashboard/trends` to accept an optional `days: int = 30` query parameter (default `30`, max `365`) so historical data older than 30 days can be inspected cleanly without appearing broken.

**Acceptance Gate A:**
- Integration test against mocked/local Postgres confirms port `6543` + `?sslmode=require` parses cleanly, dead connections are evicted and replaced, and DB outage returns HTTP `503` (never fake `200` zeros).
- Once deployed with owner's port `6543` secret, `GET /dashboard/summary` returns `total_predictions >= 70` and a new `POST /predict` increments it by `+1`.

---

## 2. Workstream B — P0 Security & Privacy Remediation (`P0-03`, `P0-04`, `P0-05`, `P1-07`, `P2-03`, `P2-04`)

**Files to Edit:**
- `src/asteroid_classifier/api/schemas.py`:
  - Add `EmailStr` (or strict email regex) and `max_length` constraints (`name <= 100`, `subject <= 150`, `message <= 4000`) to `ContactRequest`.
- `src/asteroid_classifier/api/routes.py`:
  - Wrap `payload.name`, `payload.email`, `payload.subject`, `payload.message` in `html.escape()` before interpolating into HTML email (`P0-04`).
  - Redact raw email addresses and hash `user_id`s in Loguru request logs (`P2-03`).
  - Replace `datetime.datetime.utcnow()` with `datetime.datetime.now(datetime.timezone.utc)` (`P3-02`).
  - Remove dead `_append_to_parquet` background task (`P3-01`).
- `src/asteroid_classifier/api/auth.py`:
  - Remove `"HS256"` from `jwt.decode(..., algorithms=["ES256", "ES384", "RS256", "PS256"])` (`P1-07`).
  - Extract client IP safely for guest `/contact` rate limiting using trusted proxy header parsing (`X-Forwarded-For`) with fallback to `request.client.host`.
- `src/asteroid_classifier/api/dashboard_routes.py`:
  - Protect `GET /dashboard/recent` with `Depends(get_current_user)` (matching frontend `<ProtectedRoute>`) so arbitrary anonymous callers cannot enumerate submitted predictions (`P0-03`).
- `src/asteroid_classifier/api/main.py`:
  - Replace `allow_origins=["*"]` with env-driven `CORS_ALLOWED_ORIGINS` allowlist (defaulting to localhost dev + production Vercel origin) (`P1-07`).
  - Replace raw `str(exc)` in `global_exception_handler` with a generic error message + correlation `request_id` UUID (`P2-04`).
- `frontend/src/pages/PrivacyPolicy.tsx`:
  - Rewrite legal text to accurately disclose Google OAuth via Supabase Auth, persistent prediction telemetry in Supabase PostgreSQL, Resend contact email handling, and actual retention policy (`P0-03`).
- `frontend/package.json` & `frontend/src/components/ui/ExportMenu.tsx`:
  - Uninstall vulnerable `xlsx@0.18.5` (`P0-05`); replace Excel export with sanitized CSV (neutralizing leading `=`, `+`, `-`, `@`, `\t`, `\r` formula prefixes) + JSON/PDF (`jspdf`) or patched `exceljs`; call `URL.revokeObjectURL()` after download (`P3-02`).

**Acceptance Gate B:**
- Unit tests verify: HTML tags in `/contact` are escaped; oversized `/contact` payloads fail `422`; `HS256` tokens fail `401`; `/dashboard/recent` returns `401` without Bearer token; CORS rejects untrusted origins; `npm audit` shows zero `xlsx` CVEs.

---

## 3. Workstream C — FastAPI Concurrency, Readiness Attestation & HF Spaces Reliability (`P1-03`, `P1-06`, `P2-02`, `P2-04`)

**Files to Edit:**
- `src/asteroid_classifier/api/routes.py` & `main.py` & `dashboard_routes.py`:
  - Delete duplicate `/health` route in `routes.py` (keep lean liveness `GET /health` in `main.py`).
  - Add **`GET /ready`** returning `{status, loaded_run_id, loaded_model_version, loaded_model_uri, anomaly_detector_loaded, shap_explainer_loaded, db_healthy, uptime_seconds}` so monitoring and the frontend can attest the actual in-memory served model (`P1-06`).
  - Change blocking handlers (`predict`, `explain`, `contact`, `dashboard/*`) from `async def` to `def` so FastAPI automatically dispatches blocking MLflow/psycopg2/XGBoost/SHAP work onto AnyIO's threadpool without stalling the event loop (`P1-06`).
  - Add a 60–120s in-memory TTL cache around `/dashboard/champion` and `/dashboard/leaderboard` MLflow calls so DagsHub latency (`~1.3s–4.4s`) never causes repeated blocking or rate-limit exhaustion.
  - Add optional `include_explanation: bool = True` to `POST /predict` (returning `explanations` atomically alongside prediction while keeping `POST /explain` backward-compatible) so each click runs inference **once** and uses **1** rate-limit token (`P2-02`).
- `docker/entrypoint.sh` & `Dockerfile`:
  - Add `SUPABASE_URL` to `REQUIRED_VARS` in `docker/entrypoint.sh` (`P1-07`).
  - Create non-root `USER appuser` and add Docker `HEALTHCHECK` against `http://localhost:7860/health` (`P2-04`).
- **Hugging Face Spaces Zero-Cost Cold-Start Mitigation (`P1-03`):**
  - Add `.github/workflows/keepalive.yml` running a lightweight `curl -sf --max-time 60 https://<hf-space-host>/health` once every **24 hours** (well inside HF Spaces' 48h `gcTimeout = 172,800s` sleep timer — costing `$0` and `~5` seconds of GitHub Actions minutes/day!).
  - In `frontend/src/utils/toast.ts`, `Dashboard.tsx`, `Predict.tsx`, `Home.tsx`, `Footer.tsx`:
    - Fix `handleApiError` to parse Fetch HTTP status codes cleanly.
    - Check all 5 `Promise.all` statuses in `Dashboard.tsx` and show a clean "Telemetry Database Temporarily Unavailable" banner on `503` instead of fake zeros.
    - Replace hardcoded `SYSTEM OPERATIONAL` (`Home.tsx`), `SYSTEMS NOMINAL` (`Footer.tsx`), and `v2.4.1 (STABLE)` (`Footer.tsx`) with live `/ready` status while **preserving the exact dark glassmorphic visual design**.
    - Fix `ShapBars.tsx` duplicated labels (hotfix prior to Phase 3 full two-stage SHAP upgrade) and fix `trainer.py:398` `anomaly_detection` Hydra config key typo.

**Acceptance Gate C:**
- Concurrent load test (`10` parallel requests to `/dashboard/champion` + `/health`) completes `/health` in `< 100 ms`.
- `/ready` accurately reports loaded `run_id` and `db_healthy`.
- Frontend compiles (`tsc -b --noEmit` exit `0`), `oxlint` reports `0` errors, and visual identity is unchanged.

---

## 4. Workstream D — Test Suite Repair, CI Quality Gates & Dead Code Cleanup (`P1-05`, `P2-01`, `P3-01`, `P3-02`)

**Files to Remove (Dead / Obsolete Code — Zero Functional Dependencies):**
- `src/asteroid_classifier/ui/dashboard.py` (841-line obsolete Streamlit app; `streamlit` not in `pyproject.toml`)
- `src/asteroid_classifier/models/registry.py` (superseded by `trainer.py`)
- `src/asteroid_classifier/monitoring/logger.py` (dead Parquet logger)
- `docker/Dockerfile` & `docker/docker-compose.yml` (obsolete Airflow / missing `libgomp1` duplicate)
- `tests/integration/test_airflow_xcom.py` (fails collection with `ModuleNotFoundError: airflow`)
- `src/asteroid_classifier/utils/helpers.py` (0-byte empty file)
- Delete local diagnostic file `supabase_logs.csv` (gitignored, contains project ref) once Phase 0 review completes.

**Files to Repair / Add:**
- Move `src/tests/test_auth_and_rate_limit.py` -> `tests/unit/test_auth_and_rate_limit.py`.
- Repair `tests/unit/test_trainer.py`, `tests/unit/test_ingestion.py`, remove `tests/unit/test_registry.py` (or repurpose for active champion selection tests), and populate/remove the 6 empty test files.
- Add unit tests for: `prediction_logger.py` DSN parsing & error handling, `routes.py` HTML escaping & `/ready`, `dashboard_routes.py` auth & `503` degradation, `schemas.py` bounds, and `auth.py` `HS256` rejection.
- **Create `.github/workflows/ci.yml`** running `poetry run pytest tests/ research/tests/`, `ruff check`, `oxlint`, and `npm run build` on every push & PR.
- **Update `.github/workflows/retrain.yml` & `deploy.yml`:**
  - Add `concurrency: { group: retrain-pipeline, cancel-in-progress: false }` to `retrain.yml` (`P2-01`).
  - Gate `deploy.yml` on CI checks and add a post-deploy `/ready` smoke test.
  - Complete `.env.example` and `frontend/.env.example`, unify GitHub repo URLs (`Navbar.tsx` / `Footer.tsx`), and standardize `pyproject.toml` license to `Apache-2.0` (`P3-02`).

**Acceptance Gate D:**
- `poetry run pytest tests/ research/tests/` exits `0` (`100%` pass, including all `59` frozen research tests untouched).
- `ci.yml` passes cleanly on GitHub Actions; `retrain.yml` has concurrency protection.

---

## 5. Handoff to Phase 2 & Phase 3 (`Arch 3` Production Integration Path)

Phase 1 deliberately makes **zero premature ML architecture changes** so production telemetry, security, CI, and hosting reliability are rock-solid first:
- **Phase 2 (Durable Data Foundation — Zero Additional Cost):** Build incremental JPL SBDB + CNEOS CAD + NeoWs ingestion writing append-only compressed snapshots + deduplicated Parquet into Cloudflare R2 free tier (`10 GB`, zero egress) or Supabase Storage, tracked via SHA-256 manifest; tighten Great Expectations (`mostly=1.0`).
- **Phase 3 (`Arch 3` Production ML Upgrade):** Replace the legacy 6-feature SMOTE binary model with the research-validated **`Arch 3` Physics-Gated Mondrian Selective Classifier** (Layer 1 deterministic physics gate + Missing-Critical-Feature Guard + Layer 2 gate-specialized class-weighted XGBoost + Platt calibration + Layer 3 Mondrian conformal sets `{0}`, `{1}`, `Abstain` + exact two-stage calibrated log-odds SHAP) with fair common-holdout champion evaluation and weekly + drift-triggered retraining.
