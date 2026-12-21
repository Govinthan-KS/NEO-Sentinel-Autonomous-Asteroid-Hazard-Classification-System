# NEO-Sentinel — Executive Audit Summary

**Audit Date:** 2026-12-14  
**Repository State Audited:** Local `main` at commit `51110a8` (2026-10-04); remote `origin/main` verified at `f413bb9` (2026-12-13); live production Hugging Face Space (`KSG20/NEO-Sentinel-Autonomous-Asteroid-Hazard-Classification-System`), DagsHub MLflow Registry, DagsHub DVC remote, and GitHub Actions run history inspected read-only.  
**Audit Scope:** Full technical, scientific, ML, MLOps, full-stack, security, privacy, and operational readiness audit (read-only; no application code modified).

---

## TL;DR

**NEO-Sentinel is NOT ready for feature expansion. It requires foundational recovery first.**

While the project has a clean visual frontend, working scheduled GitHub Actions ingestion/training execution, and an active Hugging Face Spaces FastAPI deployment, **six foundational failures undermine its scientific credibility, data governance, observability, and operational integrity**:

1. **Champion Lock-In & Invalid ML Evaluation (Confirmed):** The live `@champion` (`v18`, `Random Forest-30D-Rolling-2026-09-24`) achieved `1.0000` recall/precision/F1/ROC-AUC on a **33-row test split containing exactly 3 hazardous asteroids**. Because champion selection compares new challengers against the incumbent's stale historical metrics rather than evaluating both on a common holdout set, **no new model has been promoted in 81 days** despite daily runs, while recent runs on 3-positive splits swing erratically between `0.0000` and `1.0000` recall.
2. **Scientific Redundancy & Target Approximation (Confirmed):** Of the 6 model features, `orbiting_body_Earth` is 100% constant and `estimated_diameter_min_km` / `estimated_diameter_max_km` are exact deterministic functions of `absolute_magnitude_h` (`corr(H, log10(d_min)) = -1.00000000`, `d_max / d_min = sqrt(5)`). A trivial one-line rule (`H <= 22.0`) achieves `1.0000` recall across all 7 locally inspected datasets. The pipeline approximates NASA's deterministic PHA threshold (`H <= 22.0` and `MOID <= 0.05 AU`) using single-flyby `miss_distance_km` instead of orbital MOID.
3. **Production Telemetry & Logging Confirmed Broken (Confirmed):** Live production `GET /dashboard/summary` returns `total_predictions: 0`, `current_model_run_id: null`, `GET /dashboard/recent` returns `[]`, and `GET /dashboard/trends` returns `[]` with HTTP `200`. Database pool initialization and query failures (`OperationalError`) are silently swallowed and masked as valid zero values.
4. **DVC Historical Archive Misconception & Fragility (Confirmed — Nuanced):** Contrary to the suspicion that historical data was destroyed, **all 8 sampled historical `data.dvc` directory manifests and CSV blobs from 2026-04-21 through 2026-10-04 DO exist (HTTP 200) on DagsHub's DVC remote and are recoverable via Git commit history**. However, because ephemeral GitHub Actions runners never run `dvc pull`, every daily commit overwrites `data.dvc` with `nfiles: 1` (~15 KB), leaving a **3-month unversioned gap (2026-04-22 to 2026-07-25)**, exposing all historical blobs to total deletion if `dvc gc` is ever run, and preventing training from accumulating historical records.
5. **Broken SHAP & Statistically Invalid Anomaly Reporting (Confirmed):** `ShapBars.tsx` duplicates every feature label on both sides of the chart, hardcodes a `[-2.0, +2.0]` log-odds scale even when the live Random Forest champion outputs probability-space SHAP values, inverts signs without returning base values, and `predictor.py` returns standardized Z-scores instead of raw feature values. Meanwhile, `Predict.tsx` converts raw Isolation Forest `decision_function` scores into an arbitrary percentage `(0.5 - score) * 100`, and `trainer.py` ignores `configs/training/training.yaml`'s `anomaly_detection.contamination` due to a config key typo (`anomaly_detector`).
6. **Security, Privacy, and Quality-Gate Gaps (Confirmed):** The published Privacy Policy directly contradicts live behavior (claiming no accounts and no persistent input storage while requiring Google OAuth and logging inputs to Supabase). `/dashboard/*` endpoints are publicly accessible without authentication (contradicting `<ProtectedRoute>`), `/contact` is vulnerable to HTML injection in outbound emails, CORS is `allow_origins=["*"]`, the test suite fails during `pytest` collection with zero CI test gates, and the frontend bundles `xlsx@0.18.5` (known high-severity CVEs).

---

## Overall Project Condition

| Dimension | Assessment | Summary |
|---|---|---|
| **Core Serving Availability** | Degraded / Opaque | FastAPI on HF Spaces is live (`HTTP 200 /health`), but DB telemetry returns empty zeros, no endpoint attests the in-memory model version, and sync calls block the asyncio event loop. |
| **Data Pipeline & Persistence** | Fragile / Incomplete | Daily NASA NeoWs 30-day rolling ingestion runs green in GitHub Actions, but drops multi-approach records and dates, fails validation weakly, overwrites `data.dvc` with 1 file per commit, and has a 3-month unarchived gap. |
| **ML & Scientific Rigor** | Critically Flawed | 3-positive test sets, collinear/constant features, no calibration/CV/baseline comparison, stale-metric champion lock-in, and uncalibrated probability/SHAP/anomaly semantics. |
| **Observability & Telemetry** | Confirmed Broken | Silent DB failure cascade returns HTTP 200 zeros; no persistent pipeline/validation history; no correlation IDs; stale parquet logger never activated. |
| **CI/CD & Testing** | Weak / Unenforced | 331 workflow runs; zero automated test/lint/type gates in CI; `pytest` fails at collection (2 import errors, 6 empty test files, 2 failing tests); cron drifts by hours and double-runs on some UTC days. |
| **Security & Privacy** | Medium-High Risk | No secrets found committed in tracked Git history, but open `/dashboard/*` API, wildcard CORS, HTML injection in `/contact`, Privacy Policy contradictions, `HS256` in JWKS allowlist, and vulnerable `xlsx@0.18.5`. |
| **Frontend UX & Accuracy** | Visually Strong / Factually Misleading | Dark glassmorphic UI is clean and compiles (`tsc` 0 errors), but displays hardcoded status badges (`SYSTEM OPERATIONAL`, `SYSTEMS NOMINAL`, `v2.4.1 (STABLE)`), scientifically misleading labels (`SAFE!`, "multi-model ensemble", "peer-reviewed" for an arXiv preprint), duplicated SHAP labels, and broken/duplicate `/predict` + `/explain` calls. |

---

## What Genuinely Works

- **Scheduled NASA NeoWs Ingestion Execution:** `retrain.yml` runs on GitHub Actions (`331` total runs, daily green runs verified through `2026-12-13`), fetches 7-day chunked windows with exponential backoff retries (`ingestion.py`), and pushes `data.dvc` commits to GitHub and DagsHub.
- **DagsHub MLflow Experiment & Registry Integration:** Headless authentication works in both GitHub Actions and Hugging Face Spaces; 18 model versions are registered; `@champion` (`v18`) carries `model`, `anomaly_detector`, and `shap_summary.png` artifacts.
- **Historical DVC Blob Persistence on DagsHub (Post-2026-07-26):** Sampled historical `data.dvc` commits from `2026-07-26` to `2026-10-04` (plus `2026-04-21`) resolve to intact HTTP 200 directory manifests and CSV blobs on DagsHub.
- **FastAPI Serving & Supabase JWT Verification:** Production HF Space is `RUNNING`, `/health` returns `200`, `/dashboard/champion` returns live MLflow metadata, and `auth.py` unit tests confirm JWT verification and per-user `/predict` rate limiting work when mocked.
- **React/Vite Frontend Build & Auth Routing:** TypeScript compiles cleanly (`tsc -b --noEmit` exits 0), `oxlint` reports 0 errors (2 warnings), responsive dark UI renders cleanly, and Supabase Google OAuth flow is wired in `AuthContext.tsx` / `ProtectedRoute.tsx`.

---

## What Is Broken

- **Supabase Prediction Telemetry Pipeline (`Confirmed broken`):** Production `/dashboard/summary` returns `0` predictions (`current_model_run_id: null`), `/dashboard/recent` and `/dashboard/trends` return `[]`. Local `pipeline.log` shows repeated `OperationalError` on `init_db_pool` and all dashboard DB queries; local TCP 5432 connection to Supabase Session Pooler times out; `prediction_logger.py` omits `sslmode`, lacks connection health checks/reconnect, and swallows errors silently.
- **Champion-Challenger Selection (`Confirmed broken`):** Compares new challengers on a 3-positive test split against the incumbent's stale historical metrics (`1.0000 / 1.0000`), permanently locking `v18` since `2026-09-24` (81 days).
- **SHAP Visualization & Semantics (`Confirmed broken`):** Duplicated feature names on both sides of `ShapBars.tsx`, mismatched fixed `[-2.0, +2.0]` log-odds axis vs Random Forest probability outputs, missing base value, and Z-score feature values returned instead of raw inputs.
- **Isolation Forest Config Wiring (`Confirmed broken`):** `trainer.py:398` reads `anomaly_detector.contamination` instead of `configs/training/training.yaml`'s `anomaly_detection.contamination`.
- **Automated Test Suite (`Confirmed broken`):** `pytest tests/ src/tests/` aborts at collection (`ModuleNotFoundError: airflow`, `ImportError: train_model`); ignoring those 2 files yields 2 failures (`test_ingestion.py`, `test_registry.py`) and 6 completely empty test files.
- **Privacy Policy Compliance (`Confirmed broken`):** Public legal text explicitly states no accounts are required and no prediction inputs are persisted, directly contradicting live OAuth gating and Supabase persistence.
- **Duplicate/Shadowed `/health` & Blocking Async Handlers (`Confirmed broken`):** `routes.py:/health` shadows `main.py:/health`; synchronous MLflow HTTP calls block the asyncio event loop for ~4.4s across concurrent requests (verified in `logs/pipeline.log`).

---

## What Is Partially Implemented

- **Data Validation (`validation.py`):** Great Expectations executes as a CI gate, but checks only 3 column existences, allows null target labels and up to 5% negative physical measurements (`mostly=0.95`), omits `d_min <= d_max`, duplicate, and class-balance checks, and discards results without persistence.
- **DVC Lineage (`versioning.py` + `retrain.yml`):** Tracks daily single-file snapshots per Git commit, but does not accumulate a consolidated dataset, skips archiving failed validations, and fails to guard against `dvc gc`.
- **Anomaly Detection (`trainer.py` + `predictor.py` + `Predict.tsx`):** Isolation Forest trains and predicts on scaled features, but is only logged when a model is promoted, trains on mixed hazardous+non-hazardous data, swallows artifact logging errors, and displays an invalid percentage formula in the UI.
- **API Authentication & Rate Limiting (`auth.py`):** Protects `/predict` and `/explain`, but leaves `/dashboard/*` completely unauthenticated, uses process-local memory for rate limits, trusts proxy IP for guest `/contact` limiting, and includes `HS256` in the JWKS allowlist.
- **Monitoring & Drift (`configs/monitoring/drift.yaml`, `monitoring/alerts.py`, `monitoring/logger.py`):** `drift.yaml` and `alerts.py` are 0-byte empty files; `evidently` is installed in `pyproject.toml` but never imported; Parquet logging is dead code gated by a nonexistent flag file.

---

## What Remains Unverified (External Access Blockers)

1. **Live Supabase PostgreSQL Tables, Row Counts & RLS Policies:** Direct TCP connection to Supabase Session Pooler port `5432` timed out from this audit environment (`OperationalError: timeout expired`), while HTTPS `/auth/v1/health` responded `HTTP 401`. No SQL migration files exist in the repository. Live table contents, RLS policies, and root cause of HF Space's `0`-row return (missing/stale `DATABASE_URL` secret on HF Spaces vs empty table vs connection failure) require Supabase Dashboard and HF Spaces runtime log inspection.
2. **Hugging Face Spaces Runtime Logs & Configured Secrets:** Cannot inspect HF Space container logs or repository secret values (`DATABASE_URL`, `SUPABASE_URL`, `RESEND_API_KEY`, `CONTACT_DESTINATION_EMAIL`).
3. **In-Memory Served Model Version on HF Spaces:** No API endpoint exposes `app.state.predictor.run_id`. Because HF Space was last deployed on `2026-10-04` (after `v18` promotion on `2026-09-24`), serving `v18` is inferred with medium-high confidence, not directly attested.
4. **Vercel Frontend Deployment Configuration & Live Browser Console:** Vercel project settings, production environment variables (`VITE_API_BASE_URL`, `VITE_SUPABASE_URL`, `VITE_SUPABASE_ANON_KEY`), and live browser console were not inspected.
5. **Post-2026-10-04 Git Commits & Detailed GitHub Actions Logs:** Local clone is at `2026-10-04` (`51110a8`); remote `origin/main` is at `2026-12-13` (`f413bb9`). Public API confirmed 331 workflow runs (52 historical failures, recent daily runs green), but downloading raw step logs requires a valid GitHub token (the local `.env` `GITHUB_TOKEN` returned `HTTP 401`).

---

## Top Critical Blockers (P0 / P1)

| Priority | ID | Blocker | Impact |
|---|---|---|---|
| **P0** | `B-01` | **Broken Production Telemetry & Silent Error Masking** | Zero visibility into live predictions; dashboard silently renders HTTP 200 zeros on DB failure. |
| **P0** | `B-02` | **DVC Single-File Overwrite Pattern, 3-Month Data Gap & `dvc gc` Catastrophe Risk** | Training stuck on ~140-row windows; one `dvc gc` wipes all historical snapshots; Apr 22–Jul 25 unarchived. |
| **P0** | `B-03` | **Privacy Policy Contradiction & Unauthenticated `/dashboard/recent` Exposure** | Legal/privacy mismatch; anyone can read logged prediction telemetry without authentication. |
| **P0** | `B-04` | **Email HTML Injection in `/contact` & Vulnerable Frontend Dependency (`xlsx@0.18.5`)** | Unescaped user input rendered in HTML email; known high-severity Prototype Pollution/ReDoS CVEs. |
| **P1** | `B-05` | **Scientifically Invalid ML Task & 3-Positive Evaluation Split** | Model rediscovers `H <= 22.0` on 3 redundant copies of `H`; 3-positive test set causes wild metric swings (`0.0` to `1.0`). |
| **P1** | `B-06` | **Unfair Stale-Metric Champion Lock-In** | `v18` permanently locked for 81+ days; autonomous retraining cannot self-heal or adapt. |
| **P1** | `B-07` | **Broken SHAP Chart, Misleading Output Space & Invalid Anomaly Percentage** | Users receive factually wrong explainability units, duplicated labels, Z-scores, and statistically meaningless anomaly percentages. |
| **P1** | `B-08` | **Broken Test Suite & Zero CI Quality Gates** | Regressions deploy directly to production on `push` to `main` without running a single test or build check. |

---

## Highest-Risk Technical Decisions Requiring Owner Approval

1. **Dataset Storage & Historical Backfill Strategy:** Move from ephemeral single-file DVC snapshots to **append-only Parquet + compressed raw JSON/CSV snapshots in S3-compatible object storage (Cloudflare R2 or Supabase Storage / S3)** backed by a Git-tracked manifest or DVC remote, AND immediately harvest the recoverable `2026-07-26`→present daily DVC snapshots from DagsHub before any cleanup.
2. **Scientific Problem Reformulation:** Decide whether NEO-Sentinel will:
   - (a) ingest **true orbital elements + MOID** from JPL SBDB / NeoWs Lookup API to build a genuine orbital risk/prioritization intelligence engine alongside NASA's deterministic PHA definition and CNEOS Sentry impact-risk registry, OR
   - (b) reframe the classifier honestly around predicting PHA status from incomplete early-observation telemetry (before MOID is well-constrained), benchmarked explicitly against the `H <= 22.0` deterministic baseline.
3. **Public Experiment Transparency Architecture:** Choose **Option 2 + Option 4 hybrid** — a **read-only, cached, allowlisted FastAPI proxy** exposing sanitized MLflow experiment/run metrics plus **automated static downloadable model cards / evaluation reports (JSON/Markdown + SHA-256 checksums)** — rather than making the raw DagsHub MLflow server public (which exposes `mlflow.user` and runner paths).
4. **Telemetry Database & Auth Boundary:** Decide whether prediction history is **per-user private (with `user_id` column + Supabase RLS)** or **anonymized aggregate telemetry** — and update `PrivacyPolicy.tsx` immediately to match reality.

---

## Recommended Immediate Next Steps (Foundational Recovery Order)

1. **Inspect & Recover Live External State (Owner Action):** Verify Supabase project status, `predictions` table DDL/RLS, and Hugging Face Spaces secrets/logs; rotate the expired local `GITHUB_TOKEN` and audit `.env` credentials.
2. **Preserve Recoverable DVC History Immediately:** Export all recoverable `data.dvc` commits (`2026-07-26` to present) from DagsHub into a safe append-only backup before changing DVC workflows (and prohibit `dvc gc`).
3. **Fix Security, Privacy & Telemetry Integrity (P0):** Fix `prediction_logger.py` (proper URL parsing with `urllib.parse` + `sslmode="require"` + connection health checks + explicit error surfacing instead of fake 200 zeros), require auth or anonymize `/dashboard/*`, escape HTML in `/contact`, restrict CORS, replace `xlsx@0.18.5`, and align `PrivacyPolicy.tsx`.
4. **Restore CI Quality Gates & Fix Tests:** Delete obsolete Airflow/Streamlit dead code, repair broken unit tests, add API/SHAP/validation tests, and enforce `pytest`, `ruff`, `oxlint`, and `npm run build` in GitHub Actions before deployment.
5. **Fix Scientific ML, Champion Selection & Explainability:** Accumulate multi-month/multi-year deduplicated NASA/JPL data, drop redundant/constant features, implement grouped/temporal CV + calibration + threshold optimization + common-holdout champion re-evaluation, fix `anomaly_detection` config typo, and repair `predictor.py` + `ShapBars.tsx` + `Predict.tsx` scientific terminology.
6. **Only After Steps 1–5 Pass Acceptance Gates:** Begin Phase 4–5 transformation toward autonomous drift monitoring, JPL SBDB / CNEOS Sentry integration, close-approach feeds, and interactive risk intelligence.
