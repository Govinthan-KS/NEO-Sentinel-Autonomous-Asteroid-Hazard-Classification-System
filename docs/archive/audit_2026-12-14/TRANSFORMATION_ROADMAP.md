# NEO-Sentinel — Dependency-Aware Transformation Roadmap

**Guiding Principle:** NEO-Sentinel is **not ready for feature expansion** until foundational data preservation, telemetry integrity, security/privacy compliance, automated testing, and scientific ML validity are repaired. Every phase below defines hard acceptance gates that must pass before proceeding.

*(No fabricated calendar deadlines are assigned; effort is estimated by engineering complexity: `small`, `medium`, `large`, or `very large`.)*

---

## Phase Dependency Overview

```mermaid
flowchart LR
    P0["Phase 0\nEmergency Triage,\nSecurity & Backup\n(Small)"] --> P1["Phase 1\nTelemetry, API Reliability\n& CI Quality Gates\n(Medium)"]
    P1 --> P2["Phase 2\nDurable Data Foundation\n& Historical Backfill\n(Medium-Large)"]
    P2 --> P3["Phase 3\nScientific ML Overhaul,\nFair Promotion & XAI Fix\n(Large)"]
    P3 --> P4["Phase 4\nAutonomous MLOps &\nPublic Transparency\n(Large)"]
    P4 --> P5["Phase 5\nAsteroid Risk Intelligence\n& Monitoring Platform\n(Very Large)"]
```

---

## Phase 0 — Emergency Triage, Security & Historical Data Preservation

**Complexity:** `small`  
**Prerequisites:** Project-owner access to Supabase Dashboard, Hugging Face Spaces settings/logs, Vercel settings, and GitHub secrets.

### Objectives
- Halt any risk of historical DVC data destruction and secure all recoverable snapshots (`2026-07-26` to present).
- Resolve live P0 security vulnerabilities and legal/privacy contradictions.
- Unblock visibility into live Supabase and Hugging Face Spaces state.

### Affected Components
- External operations: DagsHub DVC backup, Supabase Dashboard, HF Spaces secrets/logs, GitHub PAT rotation.
- Backend: `src/asteroid_classifier/api/routes.py`, `auth.py`, `schemas.py`, `main.py`, `dashboard_routes.py`.
- Frontend: `frontend/src/pages/PrivacyPolicy.tsx`, `frontend/package.json`, `frontend/src/components/ui/ExportMenu.tsx`.

### Key Work Items
1. **Export recoverable DVC history:** Write a one-off export job (or script) to pull every unique `data.dvc` commit from `2026-07-26` to `HEAD` on `origin/main` from DagsHub and store an immutable compressed archive copy; document a strict ban on `dvc gc`.
2. **Verify live Supabase & HF Spaces:** Confirm Supabase project is active, inspect `predictions` DDL + RLS policies + row counts, commit initial SQL schema migration under `db/migrations/`, and verify HF Spaces secrets (`DATABASE_URL`, `SUPABASE_URL`, `RESEND_API_KEY`, `CONTACT_DESTINATION_EMAIL`).
3. **Patch P0 security defects:**
   - Escape HTML in `/contact` (`html.escape()`) and add `EmailStr` + `max_length` validation in `ContactRequest`.
   - Restrict CORS (`allow_origins`) to explicit Vercel production + localhost dev URLs.
   - Remove `HS256` from `auth.py` asymmetric JWKS algorithm list.
   - Protect `/dashboard/recent` (require JWT auth or strip/anonymize sensitive records) and remove plaintext email/UUID logging.
   - Replace vulnerable `xlsx@0.18.5` in frontend and neutralize CSV formula prefixes (`=`, `+`, `-`, `@`).
4. **Fix Privacy Policy (`PrivacyPolicy.tsx`):** Accurately disclose Google OAuth authentication, Supabase telemetry persistence, retention rules, and Resend contact email processing.

### Acceptance Criteria
- Immutable backup of all recoverable daily snapshots (`2026-07-26`–present) verified with SHA-256 checksums.
- Supabase schema + RLS policies committed in Git and verified active.
- Zero P0 security findings remaining (verified by unit tests for HTML escaping, CORS, JWT algorithm restriction, `/dashboard/recent` auth, and `npm audit` clean of `xlsx` CVEs).
- `PrivacyPolicy.tsx` matches actual system data flows 100%.

### Decisions Requiring Project-Owner Approval
- **Telemetry Privacy Model:** Should `/dashboard/recent` be private per authenticated user (`user_id` + RLS), admin-only, or fully anonymized aggregate metrics only?
- **Data Retention Policy:** Confirm actual retention period for logged predictions (e.g., 30 days enforced via `pg_cron`/scheduled purge, or indefinite anonymized archive).

---

## Phase 1 — Telemetry Recovery, API Reliability & CI Quality Gates

**Complexity:** `medium`  
**Prerequisites:** Phase 0 complete.

### Objectives
- Restore working end-to-end prediction telemetry and eliminate silent zero-masking.
- Eliminate FastAPI event-loop blocking, add true readiness & runtime model attestation, and consolidate `/predict` + `/explain`.
- Repair the automated test suite and enforce CI checks before any deployment.
- Clean up obsolete dead code (Airflow, Streamlit, duplicate Dockerfiles).

### Affected Components
- `src/asteroid_classifier/data/prediction_logger.py`
- `src/asteroid_classifier/api/{main,routes,dashboard_routes,auth,schemas}.py`
- `docker/entrypoint.sh`, `Dockerfile`, `.env.example`, `frontend/.env.example`
- `.github/workflows/{ci.yml,retrain.yml,deploy.yml}`
- `tests/`, `src/tests/`, `frontend/src/{pages/Predict,pages/Dashboard,pages/Home,components/layout/Footer,utils/toast}.tsx`

### Key Work Items
1. **Rebuild DB telemetry layer:** Replace manual DSN splitting with `urllib.parse` / `psycopg_pool` (or SQLAlchemy pool) enforcing `sslmode="require"`, TCP keepalives, connection health checks (`pool_pre_ping`), `conn.rollback()` on errors, and `close=True` on dead connections. Return explicit degraded status (`db_healthy: false` / HTTP `503`) rather than fake HTTP `200` zeros when DB fails.
2. **Fix FastAPI concurrency & readiness:**
   - Remove duplicate `/health` route; implement `/health` (liveness) and `/ready` (readiness returning `loaded_run_id`, `loaded_version`, `anomaly_detector_loaded`, `db_healthy`).
   - Convert blocking handlers (`predict`, `explain`, `contact`, `dashboard/*`) to `def` (threadpool) or async drivers, and add TTL caching (60–120s) on `/dashboard/champion` and `/dashboard/leaderboard`.
   - Consolidate `/predict` and `/explain` into one atomic endpoint (e.g., `POST /predict?include_explanation=true` while keeping `/explain` backward-compatible) so each user action runs inference once and consumes 1 rate-limit token.
   - Sanitize `global_exception_handler` to return correlation `request_id` instead of raw exception strings.
   - Add `SUPABASE_URL`, `RESEND_API_KEY`, `CONTACT_DESTINATION_EMAIL` validation in `docker/entrypoint.sh` (non-blocking warning for optional email, hard fail for `SUPABASE_URL`) and run container as non-root `USER`.
3. **Repair tests & CI gates:**
   - Delete dead files (`ui/dashboard.py`, `models/registry.py`, `docker/Dockerfile`, `docker/docker-compose.yml`, `tests/integration/test_airflow_xcom.py`, `monitoring/logger.py` Parquet stub).
   - Move `src/tests/test_auth_and_rate_limit.py` into `tests/`, fix failing tests (`test_ingestion.py`, `test_trainer.py`, `test_registry.py` removal), and add isolated unit/integration tests for schemas, validation, telemetry error handling, SHAP, and `/ready`.
   - Add `.github/workflows/ci.yml` running `pytest`, `ruff`, `mypy`, `oxlint`, and `npm run build` on PRs and pushes; gate `deploy.yml` on CI pass; add `concurrency:` lock to `retrain.yml` and post-deploy `/ready` smoke test to `deploy.yml`.
4. **Fix deceptive frontend badges & Fetch error handler:**
   - Replace hardcoded `SYSTEM OPERATIONAL` (`Home.tsx`) and `SYSTEMS NOMINAL` (`Footer.tsx`) with live `/ready` status.
   - Remove hardcoded `v2.4.1 (STABLE)` version branding (`Footer.tsx`).
   - Fix `handleApiError` (`toast.ts`) for Fetch `Error` objects and check all 5 response statuses in `Dashboard.tsx`.
   - Unify GitHub URLs, license metadata (`Apache-2.0`), and add 404 route + ARIA labels.

### Acceptance Criteria
- Live production `POST /predict` increments `/dashboard/summary.total_predictions`, populates `/dashboard/recent` and `/dashboard/trends`, and survives 24h+ idle periods without pooler disconnect failures.
- Simulated DB failure returns explicit degraded/503 status (never fake `0` predictions with `200`).
- `/ready` reports exact in-memory `loaded_run_id`; concurrent `/dashboard` load does not stall `/health` or `/predict` (>500ms).
- `pytest`, `ruff`, `oxlint`, and `tsc -b` pass 100% in GitHub Actions CI before deploy.

### Risks
- Refactoring `/predict` response schema requires synchronized frontend/backend rollout (mitigate via additive optional fields).

---

## Phase 2 — Durable Data Foundation & Historical NASA/JPL Backfill

**Complexity:** `medium` to `large`  
**Prerequisites:** Phase 0 backup complete; Phase 1 CI gates active; owner approval on storage backend.

### Objectives
- Replace ephemeral single-file DVC overwrites with an immutable, append-only raw snapshot archive and a deduplicated curated Parquet dataset.
- Perform a multi-year historical NASA NeoWs + JPL SBDB backfill to grow the corpus from ~140 rows to thousands of unique NEOs (≥500+ PHAs).
- Harden data ingestion and Great Expectations validation with persistent audit artifacts.

### Affected Components
- `src/asteroid_classifier/data/{ingestion,validation,versioning}.py`
- `configs/data/ingestion.yaml`
- `.github/workflows/retrain.yml`
- Storage backend (Object Storage e.g. Cloudflare R2 / S3 + DVC or manifest-based sync)

### Key Work Items
1. **Storage Architecture Migration:**
   - Store daily compressed raw API JSON snapshots (`raw/neows/YYYY/MM/DD.json.gz`) **before** validation (so failed/suspicious payloads are preserved in quarantine).
   - Maintain a deduplicated, schema-versioned curated Parquet dataset (`curated/close_approaches.parquet` and `curated/asteroids.parquet`) keyed by `(neo_id, close_approach_date_full)` with `ingested_at_utc` and `source_endpoint` provenance.
   - Track the curated dataset version via content hash (SHA-256 / DVC pointer) in Git and MLflow.
2. **Ingestion Overhaul:**
   - Switch daily job to **incremental ingestion** (e.g., 3-day overlap for late NASA updates + upsert deduplication) rather than blindly re-downloading 31 days.
   - Preserve **all** close approaches per object (not just `close_approaches[0]`), `close_approach_date_full`, `is_sentry_object`, `nasa_jpl_url`, and ingestion timestamp.
   - Add resumable historical backfill CLI (`--start-date`, `--end-date`, checkpoint file) respecting NASA rate limits (`X-RateLimit-Remaining`, `Retry-After`) and retrying only HTTP 429/5xx.
   - Integrate **JPL SBDB API** (`https://ssd-api.jpl.nasa.gov/sbdb.api`) to enrich asteroids with true orbital elements (`e`, `a`, `q`, `i`, `moid`, `orbit_class`, `condition_code`, `data_arc`, `n_obs_used`) while clearly separating observational vs derived fields.
3. **Validation Gate Overhaul:**
   - Enforce `mostly=1.0` on physical non-negativity (`>= 0`), realistic upper bounds, `estimated_diameter_min_km <= estimated_diameter_max_km`, non-null target label, minimum row count, minimum positive count, and composite key uniqueness.
   - Persist Great Expectations validation summary JSON to object storage and Postgres `pipeline_runs` ledger.

### Acceptance Criteria
- Curated dataset contains ≥5,000 unique NEOs and ≥500 PHAs across multi-year history with zero duplicate `(neo_id, close_approach_date_full)` keys.
- Re-running ingestion for the same date range is strictly idempotent (identical Parquet SHA-256 hash).
- Failed validation preserves raw snapshot in quarantine and records a structured failure row in `pipeline_runs`.
- Any historical training dataset version can be restored deterministically in one command.

### Decisions Requiring Project-Owner Approval
- **Object Storage Provider:** Recommended **Cloudflare R2** (S3-compatible, 10 GB free tier, zero egress, native DVC S3 remote support, clean IAM tokens without OAuth expiry) vs Supabase Storage vs AWS S3. (Google Drive is strongly discouraged for headless CI due to OAuth token expiry and rate limits.)
- **Backfill Depth:** Number of historical years to backfill from NASA NeoWs / JPL SBDB (e.g., 2020–2026).

---

## Phase 3 — Scientific ML Overhaul, Fair Champion Lifecycle & Explainability Fix

**Complexity:** `large`  
**Prerequisites:** Phase 2 curated dataset (≥5,000 NEOs, ≥500 PHAs) available.

### Objectives
- Establish a scientifically honest, leakage-safe ML problem formulation with rigorous baselines and calibrated probabilities.
- Eliminate Champion Lock-In via common-holdout re-evaluation and statistical promotion gates.
- Repair SHAP explanations, Isolation Forest anomaly scoring, and all misleading ML terminology in the UI.

### Affected Components
- `src/asteroid_classifier/data/preprocessing.py`
- `src/asteroid_classifier/models/{trainer,evaluator,predictor}.py`
- `configs/training/training.yaml`, `configs/model/*.yaml`
- `frontend/src/pages/{Predict,Home,About}.tsx`, `frontend/src/components/ui/ShapBars.tsx`

### Key Work Items
1. **Scientifically Valid Feature & Problem Design:**
   - Remove constant `orbiting_body` and exact collinear diameter duplicates (`d_min`, `d_max` when derived solely from `H`); include explicit `SimpleImputer` in preprocessing.
   - Define and explicitly document the exact ML task (e.g., predicting PHA status from incomplete/early non-MOID telemetry, OR multi-factor close-approach risk/prioritization ranking — strictly separated from deterministic NASA PHA definition and CNEOS Sentry impact probability).
   - Always compute and log a **deterministic baseline** (`H <= 22.0`) on the exact same split so ML lift is transparently quantified.
2. **Leakage-Safe Evaluation & Calibration:**
   - Replace single 80/20 random split with **asteroid-ID grouped + temporal split** (`GroupKFold` / temporal holdout ensuring no asteroid appears in both train and evaluation).
   - Separate validation set (for hyperparameter tuning, calibration, and recall-oriented threshold selection) from untouched test set.
   - Apply probability calibration (`CalibratedClassifierCV` isotonic/sigmoid) and return calibrated `P(hazardous)` alongside the chosen decision threshold.
   - Log PR-AUC, Brier score, Expected Calibration Error (ECE), confusion matrix, per-class counts, and bootstrap confidence intervals to MLflow.
3. **Fair Champion-Challenger Promotion & Schedule Rationalization:**
   - Load incumbent `@champion` during evaluation and score **both incumbent and all challengers on the exact same untouched holdout set**.
   - Require minimum positive sample count and non-trivial improvement margin (or scheduled freshness refresh when performance is statistically tied) before promoting; archive superseded `Production` versions cleanly.
   - Re-evaluate retraining cadence: switch from unnecessary daily retraining to **weekly scheduled retraining + drift-triggered retraining** (while keeping daily data ingestion).
4. **SHAP & Anomaly Detection Repair:**
   - Fix `trainer.py:398` `anomaly_detection.contamination` config key; train and validate Isolation Forest atomically before promotion; store empirical CDF (quantiles) of training decision scores so the API returns a valid **outlier percentile rank** instead of `(0.5 - score) * 100`.
   - Fix `predictor.py:explain()` to return **raw user feature values**, `base_value`, `output_space` (`probability` via interventional/probability-normalized SHAP or explicitly labeled), and positive-class signed contributions.
   - Fix `ShapBars.tsx` (remove duplicated feature labels, remove unannounced sign inversion, use dynamic axis scaling aligned with bar widths).
   - Update `Predict.tsx` / `Home.tsx` / `About.tsx` terminology: `Predicted Non-Hazardous` (not `SAFE!`), `Calibrated PHA Probability` (not raw `Confidence`), `Multi-Model Candidate Benchmarking` (not `Ensemble`), `arXiv preprint` (not `peer-reviewed`), physically consistent quick presets.

### Acceptance Criteria
- Zero asteroid IDs shared between train, validation, and test splits.
- Champion selection verified by automated test where an older model with stale 1.0 metrics is fairly re-evaluated on current data and replaced when outperformed.
- SHAP `base_value + sum(shap_contributions)` reconstructs model output within `1e-4` across XGBoost, LightGBM, and Random Forest.
- All UI labels, presets, and anomaly percentiles are scientifically verified.

### Decisions Requiring Project-Owner Approval
- **ML Task Framing:** Confirm exact target framing for the classifier vs deterministic NASA PHA classification vs CNEOS Sentry impact risk.
- **Retraining Cadence:** Confirm shift from daily retraining to weekly + drift-triggered retraining (with daily ingestion).

---

## Phase 4 — Autonomous MLOps, Observability & Public Experiment Transparency

**Complexity:** `large`  
**Prerequisites:** Phase 1 telemetry/CI and Phase 3 ML/promotion overhaul complete.

### Objectives
- Implement real data/prediction drift monitoring, operational alerting, and persistent pipeline observability.
- Deliver privacy-safe public experiment exploration and independently verifiable model cards.
- Enable atomic model hot-reloading and one-command rollback.

### Affected Components
- `configs/monitoring/drift.yaml`, `src/asteroid_classifier/monitoring/{drift,alerts}.py`
- `src/asteroid_classifier/api/{dashboard_routes,transparency_routes,main}.py`
- `db/migrations/` (`pipeline_runs`, `validation_runs`, `drift_reports`, `model_cards`)
- `.github/workflows/retrain.yml`, `frontend/src/pages/Dashboard.tsx` (and new Transparency view)

### Key Work Items
1. **Drift Monitoring & Alerting:** Populate `drift.yaml` and wire scheduled feature/prediction drift computation (PSI/KS/Evidently) comparing rolling production/ingestion windows against training reference distributions; persist metrics to Postgres and send alerts (Discord/email webhook) on drift breaches, validation failures, or consecutive retrain failures.
2. **Public Experiment Transparency (Recommended Hybrid Architecture):**
   - Keep raw DagsHub MLflow server private (preventing username/path PII exposure).
   - Build a **cached, allowlisted read-only backend proxy** (`/api/v1/experiments/*`) returning strictly sanitized fields (run ID, algorithm, metrics, confusion matrix, dataset SHA-256, Git commit SHA, hyperparameters — stripping `mlflow.user`, `mlflow.source.name`, hostnames).
   - Auto-generate **downloadable static Model Cards & Evaluation Reports** (Markdown + JSON + SHA-256 checksums) committed or published to object storage/GitHub Releases on every promotion for independent verification.
3. **Atomic Hot-Reload & Rollback:** Add authenticated admin/webhook reload endpoint (`POST /admin/reload-model` with atomic pointer swap) or verified HF Space restart + documented rollback CLI targeting any prior registered MLflow version.
4. **End-to-End Traceability:** Correlate `request_id`, `pipeline_run_id`, `model_version`, `model_run_id`, `dataset_sha256`, and `git_sha` across logs, Postgres tables, and MLflow runs.

### Acceptance Criteria
- Anonymous users can inspect sanitized experiment metrics, confusion matrices, dataset hashes, and download verifiable checksummed model cards without exposing any PII or credentials.
- Drift breach and validation failure trigger observable alerts and persist in Postgres.
- Promoting a new champion updates production serving and `/ready` attests the new version with zero downtime; rollback restores prior version in <2 minutes.

---

## Phase 5 — Asteroid Risk Intelligence & Monitoring Platform Expansion

**Complexity:** `very large`  
**Prerequisites:** Phases 0–4 complete and stable in production.

### Objectives
- Expand from single-object binary classification into **NEO-Sentinel | Autonomous Asteroid Risk Intelligence & Monitoring Platform** while preserving the dark, space-themed visual identity.

### Affected Components
- New data collectors: NASA/JPL CNEOS Close Approach Data (CAD) API, CNEOS Sentry Impact Risk API, JPL SBDB API.
- New backend services/routes: batch scoring job, asteroid catalog search, close-approach feed API, hypothetical impact energy physics calculator, user watchlists & alert dispatcher.
- New frontend modules: Upcoming Close-Approach Monitor, Asteroid Search & Detail Explorer, Sentry Registry view, Interactive 3D/2D Orbital Visualization, Impact Energy Estimator, User Watchlists.

### Key Work Items (Ordered by Dependency)
1. **Daily Close-Approach & CNEOS Sentry Sync:** Ingest upcoming close approaches (CAD API) and official Sentry impact probabilities (keeping official Sentry impact probability strictly distinct from ML prioritization scores).
2. **Automated Batch Scoring & Risk Prioritization Feed:** Score upcoming approaches daily with the calibrated champion + anomaly detector + transparent prioritization index; serve paginated, searchable feeds via FastAPI + Postgres indexes.
3. **Asteroid Catalog Explorer & Hypothetical Impact Energy Calculator:** Search by designation/name, view orbital elements, historical approaches, and transparent physics-based kinetic energy estimator ($E = \frac{1}{2} m v^2$ with explicit density/diameter uncertainty bands, clearly labeled as hypothetical scenario modeling).
4. **Interactive Orbital Visualization & User Watchlists:** Render heliocentric/Earth-approach geometry using orbital elements (`a, e, i, Ω, ω, M`), and allow authenticated users to bookmark asteroids and receive close-approach notifications (backed by Supabase RLS + Resend).

### Hosting & Resource Implications
- Hugging Face Spaces free `cpu-basic` (2 vCPU, 16 GB RAM, sleeps after 48h inactivity) is adequate for Phases 0–4 with caching, but **Phase 5** (scheduled batch feeds, background watchlist alerts, higher concurrent search traffic, zero cold-start SLA) will likely require migrating the API to an always-on tier (e.g., Railway, Fly.io, Render, or paid HF Space) and confirming Supabase free-tier storage/connection limits.

### Acceptance Criteria
- Clear scientific separation maintained everywhere between: (1) NASA deterministic PHA status, (2) ML prioritization score, (3) close-approach proximity, (4) official CNEOS Sentry impact probability, and (5) hypothetical impact energy.
- All new endpoints covered by automated tests, rate limits, and Supabase RLS policies.
