# NEO-Sentinel — Comprehensive Technical, Scientific & Operational Audit

**Audit Date:** 2026-12-14  
**Repository:** `NEO-Sentinel` (local clone at commit `51110a8`, `2026-10-04`; remote `origin/main` verified at `f413bb9`, `2026-12-13`)  
**Methodology:** Exhaustive read-only static source audit, Git/DVC lineage forensics, local dataset statistical analysis, isolated test/lint execution, and strictly read-only inspection of live public/authorized endpoints (GitHub API, DagsHub MLflow/DVC, Hugging Face Spaces, Supabase).

---

## Severity & Status Conventions

- **Severity:** `P0` (Critical: data loss, security/privacy, core failure) · `P1` (High: scientific validity, major functional/reliability bug) · `P2` (Medium: important operational/UX/debt improvement) · `P3` (Low: cleanup/polish).
- **Verification Status:** `Verified operational` · `Implemented but unverified` · `Partially implemented` · `Confirmed broken` · `Missing` · `Blocked by external access` · `Not applicable`.
- **Complexity:** `Small` · `Medium` · `Large` · `Very Large`.

---

## 1. Repository Reconnaissance & Stack Verification

### Actual Verified Tech Stack vs. Claimed Stack
- **Confirmed in active use:** Python `>=3.12.1,<3.13` (Poetry), NASA NeoWs `/feed` API, XGBoost, LightGBM, Random Forest, Isolation Forest, SHAP, Scikit-learn `1.8.0`, `imbalanced-learn` (SMOTE), Great Expectations, DVC `>=3.67.1`, DagsHub + MLflow, Hydra + OmegaConf, Loguru, GitHub Actions, FastAPI `0.115.0` + Uvicorn, `psycopg2-binary` (Supabase Postgres), `PyJWT[crypto]` (Supabase Auth JWKS), Resend, React `19.2.7` (note: README badge claims React 18), Vite `8.1.1`, Tailwind CSS `4.3.3`, Framer Motion `12.43.0`, Recharts, Docker, Hugging Face Spaces (`cpu-basic`), Vercel (`frontend/vercel.json`).
- **Declared/Documented but UNUSED or OBSOLETE:**
  - `evidently>=0.6.0,<2.0.0` in `pyproject.toml:17` — **0 imports** anywhere in `src/`.
  - `configs/monitoring/drift.yaml` (0 bytes), `src/asteroid_classifier/monitoring/alerts.py` (0 bytes), `src/asteroid_classifier/utils/helpers.py` (0 bytes).
  - `src/asteroid_classifier/ui/dashboard.py` (841 lines) — obsolete Streamlit UI (`streamlit` is not even installed in `pyproject.toml`).
  - `src/asteroid_classifier/models/registry.py` (183 lines) — superseded by inline promotion inside `trainer.py`; never imported by runtime code.
  - `src/asteroid_classifier/monitoring/logger.py` + `routes.py:_append_to_parquet` — dead Parquet logging gated by a nonexistent `data/logging_enabled.flag`.
  - `docker/Dockerfile` (duplicate, missing `libgomp1`) and `docker/docker-compose.yml` (obsolete Airflow setup mounting deleted `dags/`).
  - `tests/integration/test_airflow_xcom.py` — obsolete Airflow test causing `pytest` collection failure.

### Finding F-001 — Obsolete Modules, Duplicate Dockerfiles & Metadata Drift
- **Component:** Repository structure & manifests (`pyproject.toml`, `docker/`, `src/asteroid_classifier/ui/dashboard.py`, `models/registry.py`)
- **Severity:** `P3` | **Verification status:** `Confirmed broken` / `Not applicable` | **Confidence:** `High`
- **Evidence:** `pyproject.toml:8` declares `license = "MIT"`, contradicting `LICENSE` and `README.md:9` (`Apache-2.0`). `docker/Dockerfile:25-27` omits `libgomp1` present in root `Dockerfile:26-29`. `Navbar.tsx:70` links to `Govinthan-KS/NEO-Sentinel-Autonomous-Asteroid-Hazard-Classification-System` while `Footer.tsx:80` and `README.md:202` use `Govinthan-KS/Asteroid-Hazard-Classifier`. Local working tree has untracked `pipeline_flowchart.png` and gitignored diagnostic exports (`supabase_logs.csv`).
- **Root cause:** Iterative architectural pivots (Airflow -> GitHub Actions, Gradio/Streamlit -> React, repo rename, license switch) left orphaned files behind.
- **Impact:** Developer confusion, broken `pytest` collection, risk of building broken `docker/Dockerfile`.
- **Recommended remediation:** Remove obsolete Airflow/Streamlit/registry files and duplicate `docker/Dockerfile`; unify license (`Apache-2.0`) and repository URLs.
- **Dependencies:** None | **Complexity:** `Small`

---

## 2. Data Ingestion Audit

### Implemented Mechanics (`src/asteroid_classifier/data/ingestion.py`)
- **Endpoint:** `https://api.nasa.gov/neo/rest/v1/feed` (`configs/data/ingestion.yaml:2`). Only the feed endpoint is used; no Lookup, Browse, JPL SBDB, or CNEOS Sentry endpoints.
- **Window:** `start_date = utcnow - 30 days`, `end_date = utcnow` (`ingestion.py:150-156`) — **31 inclusive days** split into 5 chunks (`7+7+7+7+3` days) via `_build_chunks()` (`ingestion.py:18-36`), sleeping `1s` between chunks (`ingestion.py:180`).
- **Fields collected (`_flatten_neo`, `ingestion.py:92-124`):** `id`, `name`, `absolute_magnitude_h`, `estimated_diameter_min_km`, `estimated_diameter_max_km`, `is_potentially_hazardous`, `relative_velocity_kmph`, `miss_distance_km`, `orbiting_body`.

### Finding F-002 — Lossy Flattening, Missing Provenance & Redundant Rolling Downloads
- **Component:** `src/asteroid_classifier/data/ingestion.py` (`_flatten_neo`, `_fetch_chunk`, `ingest_nasa_neo_data`)
- **Severity:** `P1` | **Verification status:** `Partially implemented` | **Confidence:** `High`
- **Evidence:**
  - `ingestion.py:107-115`: Uses `ca = close_approaches[0]`, silently discarding additional close-approach events for the same object and dropping `close_approach_date`, `close_approach_date_full`, `epoch_date_close_approach`, `is_sentry_object`, `neo_reference_id`, and `nasa_jpl_url`.
  - No `ingested_at_utc` or source metadata columns are written to the CSV.
  - Every daily run re-downloads 30 overlapping days (~97% duplicate API traffic), and `merged_neos.update(chunk_neos)` (`ingestion.py:175`) relies on date keys without deduplicating across dates if an asteroid approaches twice.
  - `_fetch_chunk()` (`ingestion.py:63-90`) retries ALL `RequestException`s including permanent HTTP `400`/`401`/`403`/`404` (verified in pytest: 403 triggered 5 retries totaling 30s sleep) and ignores `Retry-After` / `X-RateLimit-Remaining`.
  - `element_count` (`ingestion.py:70`) is logged but never cross-checked against actual flattened records; partial/malformed records caught in `_flatten_neo` (`ingestion.py:120-124`) are silently skipped (`return None`), allowing silent partial datasets.
  - `ingest_nasa_neo_data` (`ingestion.py:151-156`) calls `datetime.now(timezone.utc)` twice (midnight race) and hardcodes `neo_rolling_{lookback_days}d_{end_date}.csv` even when custom `start_date`/`end_date` are passed.
  - `validation.py:202` and `trainer.py:579` independently recompute `today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")` — a run crossing `00:00 UTC` causes validation/training to fail with `FileNotFoundError`.
- **Root cause:** Pipeline was designed for a stateless rolling-window demo rather than an incremental historical data warehouse.
- **Impact:** Cannot represent multiple approaches per asteroid, cannot support historical backfill/resume safely, loses close-approach dates needed for temporal splits and monitoring feeds, and is fragile across UTC midnight.
- **Recommended remediation:** Flatten all close approaches with composite key `(id, close_approach_date_full)`, retain `is_sentry_object` and ingestion timestamp, add incremental + resumable backfill CLI, retry only 429/5xx respecting `Retry-After`, verify `len(flattened) == sum(element_count)`, and pass an explicit manifest/run path between stages.
- **Dependencies:** Phase 2 storage foundation | **Complexity:** `Medium`

---

## 3. DVC, Dataset Persistence & Historical Archive Audit

### Traced Dataset Lifecycle
`ingestion.py` -> local `data/raw/neo_rolling_30d_YYYY-MM-DD.csv` (on ephemeral GHA runner) -> `validation.py` -> `versioning.py` (`dvc add data/` + `dvc push` to `https://dagshub.com/Govinthan-KS/asteroid-hazard-classifier.dvc`) -> `retrain.yml:141-155` (`git commit data.dvc` + `git push origin` + `git push --force dagshub`) -> `trainer.py` logs `data_dvc_hash` from `data.dvc`.

### Finding F-003 — Ephemeral Single-File DVC Overwrites, 3-Month Unarchived Gap & Catastrophic `dvc gc` Risk
- **Component:** `src/asteroid_classifier/data/versioning.py`, `.github/workflows/retrain.yml:128-155`, `data.dvc`, `.dvc/config`
- **Severity:** `P0` | **Verification status:** `Partially implemented` | **Confidence:** `High`
- **Evidence:**
  - `git log -p data.dvc`: 73 total commits in local history (`3afec24` on `2026-04-21` with `nfiles: 4`, then **zero commits until `2026-07-26`**, then 72 daily commits `2026-07-26`–`2026-10-04` each with `nfiles: 1`, `size: 13–17 KB`). Remote `origin/main` continued daily commits through `2026-12-13` (`f413bb9`).
  - Read-only authenticated HTTP verification of **8 sampled historical `data.dvc` hashes** on DagsHub (`2026-04-21`, `2026-07-26`, `2026-07-27`, `2026-08-29`, `2026-09-24`, `2026-09-29`, `2026-10-03`, `2026-10-04`): **all 8 returned HTTP 200** for both `.dir` manifests and inner CSV blobs!
  - `retrain.yml` never runs `dvc pull` before `ingestion.py`, so `data/` on each ephemeral runner contains only that day's 1 CSV. `dvc add data/` overwrites `data.dvc` with `nfiles: 1`.
  - `validation.py` (`Step 1.5`) runs BEFORE `versioning.py` (`Step 1.75`), so any dataset failing validation is permanently discarded when the runner terminates.
  - Because `HEAD`'s `data.dvc` only references 1 file, running `dvc gc -w -c` would **permanently delete all historical blobs** from DagsHub.
  - Every daily run uploads ~15 KB containing ~97% overlapping records from the previous 29 days.
- **Clear Accounting of Historical Data Status:**
  1. **Exist in remote DagsHub storage (verified on 8/8 samples):** Daily rolling-30d CSV blobs referenced by Git commits from `2026-07-26` through `2026-12-13` (plus `2026-04-21`).
  2. **Referenced and recoverable:** Every daily snapshot committed to Git (`2026-07-26` onward) can be recovered today via `git checkout <sha> -- data.dvc && dvc pull` (until/unless `dvc gc` or DagsHub retention purges them).
  3. **Currently missing / unreferenced:** All daily snapshots between `2026-04-22` and `2026-07-25` (except 5 local CSVs in developer's `data/raw/` for Apr 21, 25, 30, May 1), plus any day where `retrain.yml` failed before `Step 1.75` (e.g., `2026-08-02`, `2026-10-26`, `2026-12-10`).
  4. **Reconstructible via external APIs (with caveat):** Historical close approaches can be queried retroactively from NASA NeoWs / JPL SBDB, **but** retroactive API responses reflect NASA's *current refined orbital solutions and updated PHA classifications*, NOT the exact point-in-time observations available on those historical dates.
- **Recommended remediation:** Immediately harvest and back up all recoverable DagsHub snapshots; adopt the recommended storage architecture below.
- **Dependencies:** Owner approval on storage provider | **Complexity:** `Medium`

### Storage Architecture Evaluation

| Option | Cost | Headless CI Auth | Quota & Scalability | Integrity & Recovery | Reproducibility | Operational Complexity | Verdict |
|---|---|---|---|---|---|---|---|
| **1. Repair DagsHub DVC (pull + append + push)** | Free (10 GB DagsHub limit) | Basic token (works today, occasional 502s noted in commit `19c89f5`) | 10 GB; slows as `data/` file count grows because `dvc pull` downloads everything on every CI run | High `dvc gc` accident risk; DagsHub availability coupled to MLflow | Good via `data.dvc` hash | Medium (requires `dvc pull` + cache tuning) | **Not recommended long-term** (poor scaling, 502 flakiness, coupled to DagsHub) |
| **2. Google Drive as DVC Remote** | Free 15 GB (personal) | OAuth2 refresh tokens expire/revoke; Service Accounts lack personal Drive quota unless Google Workspace Shared Drive | 15 GB personal / Workspace paid; strict API rate limits | Poor for many small files; frequent `pydrive2` / token breakage in headless GHA | Medium | High (OAuth maintenance nightmare in CI) | **Strongly NOT recommended** |
| **3. Separate Chronological Archive on Google Drive** | Free 15 GB | Same OAuth/Service Account friction | 15 GB | Good only as secondary manual cold backup, not primary pipeline store | Low (decoupled from training hash) | Medium-High | **Optional secondary backup only** |
| **4. S3-Compatible Object Storage (Cloudflare R2 / AWS S3 / Backblaze B2) + Compressed Raw Snapshots & Curated Parquet** | **R2:** \$0 (10 GB free, \$0 egress); **S3:** <\$1/mo for GB-scale | Clean scoped IAM/S3 API keys (no OAuth expiry, native in DVC & `fsspec`/`boto3`) | Practically unlimited, versioned buckets, object lock | **Highest:** S3 bucket versioning + lifecycle rules prevent accidental deletion (`dvc gc` cannot wipe versioned objects) | **Highest:** Git-committed Parquet manifest / DVC pointer + SHA-256 checksum logged in MLflow | Low-Medium (industry standard) | **RECOMMENDED ARCHITECTURE** |

**Recommended Dataset Storage Architecture:**
Use **Cloudflare R2** (zero egress, S3-compatible, 10 GB free tier) or **AWS S3** with bucket versioning enabled:
- `raw/neows/YYYY/MM/DD.json.gz` — immutable daily compressed raw NASA API responses written **before** validation.
- `quarantine/neows/YYYY/MM/DD.json.gz` — copy/tag of payloads that failed validation for forensic debugging.
- `curated/close_approaches/year=YYYY/part.parquet` and `curated/asteroids.parquet` — deduplicated, schema-enforced curated datasets.
- Track the curated dataset snapshot in Git via a lightweight `data/manifest.json` (or DVC pointed at the R2 S3 remote) recording exact SHA-256 hashes, row counts, and date ranges, and log that SHA-256 in every MLflow run.

---

## 4. Data Validation & Quality Audit

### Finding F-004 — Permissive Validation Rules, Null-Target Bypass & Non-Persistent Validation State
- **Component:** `src/asteroid_classifier/data/validation.py` (`validate_neo_data`, `_discover_latest_csv`)
- **Severity:** `P1` | **Verification status:** `Partially implemented` | **Confidence:** `High`
- **Evidence:**
  - `validation.py:85-88`: `ExpectColumnToExist` only checks 3 of 9 columns (`id`, `is_potentially_hazardous`, `absolute_magnitude_h`); `orbiting_body` and `name` are never checked.
  - `validation.py:92-104`: `ExpectColumnValuesToNotBeNull` is NOT applied to `is_potentially_hazardous`. In Great Expectations, `ExpectColumnValuesToBeInSet` ignores null values by default, so missing labels pass validation silently (then crash `df[target_col].astype(int)` in `trainer.py:595`).
  - `validation.py:109-122`: `ExpectColumnValuesToBeBetween(min_value=0, mostly=0.95)` allows up to **5% physically impossible negative values** for diameter, velocity, and miss distance! Furthermore, `preprocessing.py:26` has NO `SimpleImputer`, so NaNs that GX intentionally tolerates will crash `SMOTE` and `RandomForestClassifier`.
  - No upper bounds (`H` unbounded), no cross-field constraint (`estimated_diameter_min_km <= estimated_diameter_max_km`), no duplicate `id` check, no minimum row count, and no minimum positive-class count (a 1-row all-negative CSV passes GX!).
  - Uses ephemeral GX context (`gx.get_context()`, `validation.py:71`): zero persistence of validation outcomes, metrics, or failed row samples.
- **Root cause:** Misunderstanding of GX's `mostly` semantics and reliance on ephemeral runner stdout instead of persisted artifacts.
- **Impact:** Corrupted or degenerate datasets can pass into training; validation failures are unobservable and non-reproducible because raw CSVs are discarded.
- **Recommended remediation:** Enforce `mostly=1.0` on physical signs and non-null target, add realistic upper bounds, `d_min <= d_max`, min rows, min positives, and duplicate checks; persist validation JSON reports to Postgres/object storage; quarantine failing inputs; add explicit imputation in `preprocessing.py`.
- **Dependencies:** Phase 2 storage | **Complexity:** `Small`

---

## 5. Scientific Validity & Machine Learning Audit

### Finding F-005 — Severe Feature Redundancy, Zero-Variance Feature & Deterministic Target Approximation
- **Component:** `src/asteroid_classifier/data/preprocessing.py`, `src/asteroid_classifier/models/trainer.py`
- **Severity:** `P1` | **Verification status:** `Confirmed broken` | **Confidence:** `High`
- **Evidence:**
  - Verified feature list (`preprocessing.py:6-16`): `absolute_magnitude_h`, `estimated_diameter_min_km`, `estimated_diameter_max_km`, `relative_velocity_kmph`, `miss_distance_km`, `orbiting_body`.
  - Empirical verification across all 7 local CSVs (`data/raw/*.csv`) and the `2026-09-24` champion CSV (`2471162dd7...`):
    - `orbiting_body` = `{'Earth': N}` in **100% of rows across every dataset** (zero variance).
    - `estimated_diameter_max_km / estimated_diameter_min_km = 2.236068 = sqrt(5)` identically on every row.
    - `corr(absolute_magnitude_h, log10(estimated_diameter_min_km)) = -1.00000000` (exact deterministic NASA albedo formula `d = 1329 / sqrt(p_v) * 10^(-0.2 * H)` with `p_v = 0.25` and `0.05`).
    - Thus the 6 features collapse to **3 independent variables**: `H`, `relative_velocity_kmph`, and single-flyby `miss_distance_km`.
  - **Deterministic Baseline Proof:** NASA defines `is_potentially_hazardous_asteroid` deterministically as `H <= 22.0` AND `Earth MOID <= 0.05 AU` (~7,479,894 km).
    - A 1-line rule `H <= 22.0` achieves **Recall = 1.0000 (0 false negatives)** on **7/7 local datasets** and `F1 = 0.60–0.92` on 5/7 datasets (already passing the `0.70 / 0.50` promotion thresholds without any ML!).
    - Adding `miss_distance_km <= 7,479,894` yields **Precision = 1.0000** but **Recall = 0.06–0.12**, proving empirically that single-flyby `miss_distance_km` is an upper bound on MOID, NOT MOID itself (88%–94% of PHAs pass farther than 0.05 AU on any single flyby).
  - Live `v18` champion's MLflow `top_5_features` confirms SHAP splits `H` across the top 3 features: `num__absolute_magnitude_h, num__estimated_diameter_max_km, num__estimated_diameter_min_km`.
- **Root cause:** Direct adoption of raw NeoWs `/feed` columns without domain feature engineering or deterministic baseline benchmarking.
- **Impact:** Scientific claims are misleading — the classifier largely rediscovers `H <= 22.0` with noisy single-flyby distance while fragmenting SHAP attribution 3 ways and feeding a useless constant column.
- **Recommended remediation:** Drop constant `orbiting_body` and deterministic diameter duplicates (unless physical radar/IR measured diameters are ingested); enrich with true orbital elements from JPL SBDB; benchmark explicitly against `H <= 22.0`; clearly distinguish PHA classification, close-approach proximity, relative risk ranking, CNEOS Sentry impact probability, and hypothetical impact energy.
- **Dependencies:** Phase 2 JPL SBDB backfill | **Complexity:** `Large`

### Finding F-006 — Statistically Invalid 3-Positive Evaluation Splits, Test-Set Selection & Uncalibrated Probabilities
- **Component:** `src/asteroid_classifier/models/trainer.py:119-265, 588-607`, `evaluator.py:6-20`, `configs/training/training.yaml`
- **Severity:** `P1` | **Verification status:** `Confirmed broken` | **Confidence:** `High`
- **Evidence:**
  - Actual dataset sizes: `127`–`165` rows per 30-day rolling pull (`14`–`16` hazardous).
  - Direct in-memory audit of the `2026-09-24` `@champion v18` dataset (`raw/neo_rolling_30d_2026-09-24.csv`): **`165` rows (`14` hazardous)** -> `train_test_split(test_size=0.2, stratify=y)` -> `132` train (`11` pos) / **`33` test (`3` pos)**!
  - Live MLflow child runs (`2026-12-09` to `2026-12-13`, 15 runs): EVERY recall value is strictly an integer multiple of `1/3` (`0.0000`, `0.3333`, `0.6667`, `1.0000`), proving ongoing evaluation on **3 positive samples**.
  - On `2026-12-11`, all 3 models scored `ROC-AUC = 0.85–0.91` yet **`Recall = 0.0000`** because `evaluator.py:11` uses the uncalibrated default `0.5` decision threshold!
  - All 3 models are selected directly on `X_test, y_test` (test-set reuse / selection bias; no separate validation split or cross-validation).
  - XGBoost applies `SMOTE` (`trainer.py:167-176`) without subsequent probability calibration, distorting predicted class probabilities toward the 50/50 synthetic prior; `predictor.py:95` reports `max(proba)` as "Confidence".
  - `evaluator.py` does NOT compute or log PR-AUC, Brier score, ECE, or confusion matrix.
  - System is **NOT an ensemble** (contrary to `README.md:30` and `Home.tsx:30,87`); it benchmarks 3 standalone estimators and serves 1 winner.
  - Daily retraining on a 30-day rolling window changes ~3–5 rows/day (~0–1 hazardous object), making daily full retraining scientifically unjustified.
- **Root cause:** Operating a production-style MLOps loop on a 30-day single-file slice without historical accumulation, validation discipline, or calibration.
- **Impact:** Reported metrics (especially `v18`'s `1.0000/1.0000/1.0000`) are statistically untrustworthy; model thresholds fail catastrophically (`0.0000` recall despite `0.91` AUC).
- **Recommended remediation:** Train on accumulated multi-year dataset (≥5,000 NEOs, ≥500 PHAs), use asteroid-ID grouped + temporal splits with dedicated validation fold, calibrate probabilities (`CalibratedClassifierCV`), tune decision threshold on validation PR curve for target recall, log PR-AUC + confusion matrices + CIs, and shift retraining to weekly + drift-triggered.
- **Dependencies:** Phase 2 backfill | **Complexity:** `Large`

---

## 6. MLflow, DagsHub & Champion Lifecycle Audit

### Finding F-007 — Unfair Stale-Metric Champion Comparison Causing 81-Day Champion Lock-In
- **Component:** `src/asteroid_classifier/models/trainer.py:325-555` (`_get_current_champion_metrics`, `_do_promote`, `select_and_promote_champion`)
- **Severity:** `P1` | **Verification status:** `Confirmed broken` | **Confidence:** `High`
- **Evidence:**
  - `_get_current_champion_metrics()` (`trainer.py:325-343`) reads `mv.run_id`'s historical logged `test_recall` and `test_f1` from MLflow — it **never loads or evaluates the incumbent champion on today's test set**.
  - Live MLflow Registry confirms `@champion` is `v18` (`run_id=6135e4948c8a442f946d6ab656659e1b`, `Random Forest-30D-Rolling-2026-09-24`) with `recall=1.0`, `precision=1.0`, `f1=1.0`, `roc_auc=1.0`.
  - In `select_and_promote_champion()` (`trainer.py:511-555`), no challenger can satisfy `bm["recall"] > 1.0` or `bm["f1"] > 1.0`, and Stage 3 only triggers if the challenger ALSO scores exact `1.0000 / 1.0000`. Consequently, **0 promotions occurred between 2026-09-24 and 2026-12-14 (81 days)**.
  - `_do_promote()` (`trainer.py:374-379`) calls deprecated `transition_model_version_stage(..., stage="Production", archive_existing_versions=False)`, leaving **all 10 recent versions (`v9`–`v18`) simultaneously in `stage=Production`**.
  - `PRECISION_GUARDRAIL = 0.30` is hardcoded in `trainer.py:271` (outside Hydra YAML), while `configs/training/training.yaml:12-14` sets `recall: 0.70, f1: 0.50, roc_auc: 0.80` (vs documented production targets `0.90 / 0.85 / 0.92`), and `trainer.py:60` defines a misleading `F1_PROMOTION_GATE = 0.85` fallback.
  - `_do_promote()` registers and aliases `@champion` **before** training/logging `anomaly_detector` (`trainer.py:369-410`) and swallows any Isolation Forest exception (`trainer.py:409-410`), allowing a promoted champion to exist without an anomaly detector.
  - `dashboard_routes.py:22-71` queries MLflow `@champion` live instead of `app.state.predictor.run_id`, allowing the dashboard and serving layer to disagree whenever promotion occurs without a container restart.
- **Root cause:** Comparing metrics across non-identical 3-positive datasets and non-atomic promotion sequence.
- **Impact:** Autonomous retraining cannot adapt to new data or replace a lucky-split champion; registry stage hygiene is broken; promotion can produce partial artifacts.
- **Recommended remediation:** Evaluate incumbent `@champion` and all challengers on the exact same untouched holdout set; require minimum positive count and statistical improvement margin; log `anomaly_detector` & SHAP artifacts *before* reassigning `@champion`; archive prior versions cleanly; expose serving `loaded_run_id` via `/ready`.
- **Dependencies:** Phase 2 & F-006 | **Complexity:** `Medium`

---

## 7. Public Experiment Transparency & Privacy Audit

### Finding F-008 — Private DagsHub Experiments & PII/Path Exposure in Raw MLflow Metadata
- **Component:** DagsHub MLflow server, `src/asteroid_classifier/api/dashboard_routes.py`, `src/asteroid_classifier/models/trainer.py`
- **Severity:** `P2` | **Verification status:** `Partially implemented` | **Confidence:** `High`
- **Evidence:**
  - Anonymous read-only HTTP checks confirm DagsHub repo returns `403`, MLflow API returns `400`, and DVC returns `401` — anonymous direct inspection is currently NOT possible.
  - Authenticated sanitized inspection of `v18` MLflow tags reveals raw MLflow automatically records `mlflow.user` (account username, len=12) and `mlflow.source.name` (full 183-char runner/local filesystem path). Local runs (`run_environment=local`) would also expose local Windows paths (`C:\Users\<username>\...`).
  - `pyproject.toml:6` contains a personal email address in public Git history.
  - Meanwhile, `GET /dashboard/leaderboard` (`dashboard_routes.py:73-116`) exposes an uncached, unauthenticated subset of 20 runs with no dataset checksum, hyperparameters, confusion matrix, or downloadable verification artifacts.

### Evaluation of Public Experiment Transparency Architectures

| Option | Independent Verifiability | Privacy / PII Safety | Operational Risk | Verdict |
|---|---|---|---|---|
| **1. Direct anonymous public DagsHub/MLflow UI** | High | **Low** — exposes `mlflow.user`, `mlflow.source.name` paths, historical local runs, and DagsHub account metadata | DagsHub rate limits / accidental exposure of debug tags | **Not recommended** |
| **2. Cached, allowlisted read-only backend proxy** | Medium (depends on trusting app backend) | **High** — strict Pydantic allowlist strips all user/host/path tags | Low if TTL-cached (60–120s) + rate-limited | **Recommended (for interactive UI)** |
| **3. Sanitized public replica MLflow server** | High | High if ETL strips PII | High hosting/maintenance cost for an extra MLflow server + DB | Overkill for current scale |
| **4. Static downloadable Model Cards & Evaluation Reports + SHA-256 checksums** | **High** — users can verify Git SHA, dataset SHA-256, confusion matrices, and reproducible eval scripts independently | **Highest** — explicitly generated sanitized JSON/Markdown artifacts | Very Low (hosted in Git / GitHub Releases / R2) | **Recommended (paired with Option 2)** |

**Recommended Architecture:** **Hybrid Option 2 + Option 4** — keep the raw DagsHub MLflow server private, serve an **allowlisted, TTL-cached read-only FastAPI transparency API** for interactive exploration, and auto-publish **sanitized Model Cards + Evaluation Reports (JSON/Markdown + dataset/artifact SHA-256 checksums)** to GitHub Releases or object storage on every promotion.

---

## 8. SHAP & Anomaly Detection Audit

### Finding F-009 — Broken SHAP Rendering, Mismatched Output Space, Missing Base Value & Z-Score Leak
- **Component:** `src/asteroid_classifier/models/predictor.py:123-197`, `frontend/src/components/ui/ShapBars.tsx:12-120`, `frontend/src/pages/Predict.tsx:323-336`
- **Severity:** `P1` | **Verification status:** `Confirmed broken` | **Confidence:** `High`
- **Evidence:**
  - `predictor.py:153-188`: `shap.TreeExplainer(classifier)` runs on `preprocessor.transform(df)` and returns `transformed_features` (**standardized Z-scores**) as `feature_value` (`predictor.py:186`) instead of raw input values!
  - `predictor.py:123-193`: Never returns `explainer.expected_value` (base value), so users cannot verify `base_value + sum(shap) == output`.
  - **Model-dependent output space mismatch:** Live champion `v18` is `RandomForestClassifier`, where `TreeExplainer` outputs **probability deltas** (`[-1, +1]`). For `XGBClassifier`/`LGBMClassifier`, `TreeExplainer` outputs **log-odds**. Yet `Predict.tsx:330` unconditionally tells users *"Values represent the log-odds impact of each feature"* and `ShapBars.tsx:21` hardcodes `SCALE_MAX = 2.0`.
  - **Duplicated labels (`ShapBars.tsx:46-96`):** Both `!isPositive` and `isPositive` branches render `{feature.name}` on BOTH the left and right sides of every row!
  - **Unannounced sign inversion & misaligned bar scale (`ShapBars.tsx:17, 39, 105-110`):** Multiplies SHAP values by `-1` (so hazardous is left/negative and safe is right/positive) and scales bars up to `45%` of a `flex-1` HALF-width container (`22.5%` of chart width), misaligning bars with the `left-[5%]`..`left-[95%]` axis ticks!
  - Latency: `logs/pipeline.log` shows `POST /explain` takes `~0.81s` synchronously on the event loop, while re-running `predictor.predict()` unnecessarily (`predictor.py:132`).
- **Recommended remediation:** Return raw input values, `base_value`, and explicit `output_space` from unified `/predict`; remove duplicated labels and sign-inversion confusion in `ShapBars.tsx`; dynamically scale axis to `max(abs(values))` aligned with container geometry.
- **Dependencies:** Phase 1 & Phase 3 | **Complexity:** `Medium`

### Finding F-010 — Ignored Isolation Forest Config & Statistically Invalid Anomaly Percentage
- **Component:** `src/asteroid_classifier/models/trainer.py:391-410`, `configs/training/training.yaml:16-17`, `frontend/src/pages/Predict.tsx:314-320`
- **Severity:** `P1` | **Verification status:** `Confirmed broken` | **Confidence:** `High`
- **Evidence:**
  - `configs/training/training.yaml:16-17` defines `anomaly_detection: { contamination: 0.05 }`, whereas `trainer.py:398` reads `training_config.get("anomaly_detector", {}).get("contamination", 0.05)` — key mismatch silently ignores config!
  - Isolation Forest is trained on `X_train_transformed` (which includes hazardous asteroids), uses `random_state=42` hardcoded instead of config, is only trained if a model is promoted, and swallows logging failures (`trainer.py:409-410`).
  - `Predict.tsx:317` transforms raw `IsolationForest.decision_function()` into `Math.max(0, Math.min(100, (0.5 - prediction.anomalyScore) * 100)).toFixed(1)%`. Because `decision_function()` returns unbounded signed offset scores centered near `0` (not probabilities in `[-0.5, +0.5]`), displaying `"index 35.0%"` or `"index 51.0%"` has zero statistical meaning.
- **Recommended remediation:** Fix YAML key to `anomaly_detection`, fit/validate Isolation Forest atomically before promotion, store empirical score quantiles from training data, and expose a calibrated empirical percentile rank (e.g., `"96th percentile outlier distance"`).
- **Dependencies:** Phase 3 | **Complexity:** `Small`

---

## 9. Backend, API, Telemetry & Observability Audit

### Complete API Endpoint Inventory
| Method | Path | Handler | Auth | Rate Limit | Notes |
|---|---|---|---|---|---|
| `GET` | `/` | `main.py:165` | None | None | Redirects to `/docs` |
| `GET` | `/health` | `routes.py:44` (shadows `main.py:158`) | None | None | Liveness only (`{"status":"ok"}`); no model/DB check |
| `POST` | `/predict` | `routes.py:51` | Supabase JWT | 10/min/user (memory) | Sync inference on event loop; drops `model_alias`; logs to PG & dead Parquet in BackgroundTasks |
| `POST` | `/explain` | `routes.py:85` | Supabase JWT | 10/min/user (shared w/ `/predict`) | Sync `predict()` + SHAP on event loop; returns `is_anomaly=None`; does not log to PG |
| `POST` | `/contact` | `routes.py:108` | Optional JWT | 3/24h/user-or-IP (memory) | Sync Resend email; HTML injection; proxy IP shared across guests |
| `GET` | `/dashboard/champion` | `dashboard_routes.py:22` | **None** | **None** | Sync uncached MLflow query; returns all-null 200 on error |
| `GET` | `/dashboard/leaderboard` | `dashboard_routes.py:73` | **None** | **None** | Sync uncached MLflow search (20 runs); returns `[]` 200 on error |
| `GET` | `/dashboard/summary` | `dashboard_routes.py:118` | **None** | **None** | 5 sequential sync SQL queries; returns HTTP 200 zeros on DB error |
| `GET` | `/dashboard/recent` | `dashboard_routes.py:160` | **None** | **None** | Sync SQL (`limit` 1..50); publicly exposes all logged predictions; returns `[]` 200 on error |
| `GET` | `/dashboard/trends` | `dashboard_routes.py:215` | **None** | **None** | Sync SQL 30-day `date_trunc`; returns `[]` 200 on error |

### Finding F-011 — Broken Prediction Telemetry Pipeline & Silent Zero Masking
- **Component:** `src/asteroid_classifier/data/prediction_logger.py`, `src/asteroid_classifier/api/dashboard_routes.py`, `routes.py:18-41,75-82`
- **Severity:** `P0` | **Verification status:** `Confirmed broken` | **Confidence:** `High`
- **Evidence:**
  - Live HF Space probe (`2026-12-14`): `GET /dashboard/summary` -> `HTTP 200 {"total_predictions":0,"hazard_rate":0.0,"anomaly_rate":0.0,"current_model_run_id":null}`; `GET /dashboard/recent` -> `HTTP 200 []`; `GET /dashboard/trends` -> `HTTP 200 []`.
  - Local `logs/pipeline.log`: `7x prediction_logger.init_db_pool OperationalError`, `6x dashboard_routes OperationalError`.
  - Local diagnostic against `.env` `DATABASE_URL`: TCP port `5432` to `pooler.supabase.com` timed out (`OperationalError: timeout expired`).
  - `prediction_logger.py:19-37`: Manual string splitting (`host_path.split("/", 1)`) breaks if query parameters like `?sslmode=require` are appended (turning `dbname` into `"postgres?sslmode=require"`) or if passwords contain `@`; no `sslmode="require"` or TCP keepalives are passed to `ThreadedConnectionPool`.
  - `prediction_logger.py:61-63`: If `_db_pool is None`, `log_prediction` silently returns with zero log output.
  - `dashboard_routes.py:121-158, 164-213, 218-252`: On `_db_pool is None` OR any `psycopg2` exception, returns fake HTTP `200` zeros / `[]`; never calls `conn.rollback()` on read exceptions; returns broken/aborted connections to the pool (`pool.putconn(conn)` without `close=True`), poisoning subsequent requests.
  - `routes.py:23`: `_append_to_parquet` checks nonexistent `data/logging_enabled.flag`; `data/production_logs.parquet` has `0` rows.
- **Root cause:** Fragile pooling without SSL/keepalive/health checks combined with defensive catch-all handlers that masquerade outages as empty datasets.
- **Impact:** Production operations dashboard shows zero predictions and empty charts with no error banner; logging failures go completely unnoticed.
- **Recommended remediation:** Use `urllib.parse` + `sslmode="require"` + `psycopg_pool` (with `check`/keepalives and reconnect), close dead connections on error, surface DB failure via explicit `503`/degraded indicator, and verify live Supabase/HF Spaces `DATABASE_URL` configuration.
- **Dependencies:** Phase 0 Supabase/HF inspection | **Complexity:** `Medium`

### Finding F-012 — Event-Loop Blocking, Duplicate `/health`, Uncached MLflow Proxy & No Runtime Model Attestation
- **Component:** `src/asteroid_classifier/api/{main,routes,dashboard_routes}.py`, `models/predictor.py`
- **Severity:** `P1` | **Verification status:** `Confirmed broken` | **Confidence:** `High`
- **Evidence:**
  - `logs/pipeline.log` (`2026-08-03 13:21:09`): 4 concurrent GET requests (`/summary`, `/trends`, `/leaderboard`, `/champion`) all stalled for **4.420s–4.424s** simultaneously because synchronous `MlflowClient()` calls ran inside `async def` handlers!
  - `routes.py:44` shadows `main.py:158` `/health` (verified live: HF Space returned `{"status":"ok"}` instead of `{"status":"ok","service":"NEO-Sentinel"}`).
  - `main.py:96-107`: Hard crash during `lifespan` if DagsHub is unreachable on startup; no graceful degraded startup.
  - No endpoint exposes `app.state.predictor.run_id`; no hot-reload mechanism; `routes.py:69` passes `model_alias="champion"` which `schemas.py:19-23` silently drops.
  - No request correlation IDs (`request_id`), no structured JSON logging, no persistent pipeline/validation error ledger.
- **Recommended remediation:** Switch blocking routes to `def` or async clients, add TTL caching (60–120s) for MLflow reads, remove duplicate `/health`, add `/ready` attesting `app.state.predictor.run_id` and DB health, add request-ID middleware, and merge `/predict` + `/explain`.
- **Dependencies:** Phase 1 | **Complexity:** `Medium`

---

## 10. Supabase & Authentication Audit

### Finding F-013 — Missing Schema Migrations, Unverified Live RLS & Auth Boundary Gaps
- **Component:** `src/asteroid_classifier/api/auth.py`, `dashboard_routes.py`, `docker/entrypoint.sh`, Supabase project
- **Severity:** `P0` | **Verification status:** `Blocked by external access` (DB live state) / `Confirmed broken` (API auth boundary) | **Confidence:** `High`
- **Evidence:**
  - Zero `.sql` schema or migration files exist in the repository (`git ls-files`).
  - `prediction_logger.py:71-95` inserts into `predictions` without a `user_id` column; `dashboard_routes.py:160-213` exposes all rows publicly via unauthenticated `GET /dashboard/recent` (verified `HTTP 200` anonymously on live HF Space).
  - `auth.py:34, 112` includes symmetric `HS256` alongside asymmetric `ES256`/`RS256` when decoding against Supabase public JWKS (`signing_key.key`).
  - `docker/entrypoint.sh:19` omits `SUPABASE_URL` from `REQUIRED_VARS`, allowing container boot with broken JWT verification (`auth.py:16-17` only logs a warning).
  - `supabase_logs.csv` (gitignored local export from `2026-07-30`–`2026-07-31`) recorded 493 PostgreSQL `3F000` errors (`schema "pg_pgrst_no_exposed_schemas" does not exist`) from PostgREST; live TCP 5432 timed out during audit (Supabase Auth HTTPS returned `401`).
  - Frontend (`frontend/src/lib/supabase.ts`) correctly uses only the public `VITE_SUPABASE_ANON_KEY` (no `service_role` key exposed).
- **Recommended remediation:** Inspect Supabase Dashboard directly, commit versioned SQL DDL + RLS policies to Git, remove `HS256` from JWKS decode, require auth or anonymize `/dashboard/*`, and validate `SUPABASE_URL` in `entrypoint.sh`.
- **Dependencies:** Owner Supabase access | **Complexity:** `Medium`

---

## 11. CI/CD & Deployment Audit

### Finding F-014 — Unenforced CI Quality Gates, Missing Concurrency Control, Cron Drift & Unverified Deploys
- **Component:** `.github/workflows/retrain.yml`, `.github/workflows/deploy.yml`, `Dockerfile`, `docker/entrypoint.sh`
- **Severity:** `P1` | **Verification status:** `Partially implemented` | **Confidence:** `High`
- **Evidence:**
  - Public GitHub Actions API (`331` total runs, `52` historical failures; latest failure `2026-10-26`): recent `retrain.yml` runs are green through `2026-12-13`, proving **a green workflow does NOT mean**:
    - historical data was accumulated (overwrites `data.dvc` with 1 file),
    - a valid model was trained (recent runs scored `0.0000`–`0.6667` recall on 3 positives),
    - a champion was promoted (locked at `v18` for 81 days), or
    - production telemetry/serving is healthy (live `/dashboard/summary` returns `0`).
  - No `concurrency:` block in `retrain.yml` or `deploy.yml`.
  - GitHub cron `30 7 * * *` drifts across the entire day, running twice on `2026-12-12` (`00:40Z` and `23:15Z`) and zero times on `2026-12-10`.
  - `retrain.yml:98-115, 167-192`: If `pre-champion` transiently fails (`"none"`) and `detect-promotion` succeeds (existing `run_id`), it falsely sets `champion_promoted=true` and triggers unnecessary redeployment.
  - Neither `retrain.yml` nor `deploy.yml` runs `pytest`, `ruff`, `mypy`, `oxlint`, or `npm run build`.
  - `deploy.yml:72` force-pushes `HEAD:main` to HF Spaces with zero post-deploy health/version check and no rollback workflow; `actions/checkout@v5`, `setup-python@v5`, `cache@v5` are pinned by mutable tags instead of commit SHAs.
  - Root `Dockerfile` runs as `root` with no `HEALTHCHECK`; cold start measured at `~16s` in `logs/pipeline.log` (HF Spaces free `cpu-basic` also sleeps after 48h inactivity).
- **Recommended remediation:** Add CI test/lint/build gate workflow, add `concurrency:` locks, harden champion-change detection against transient MLflow errors, pin action SHAs, add non-root `USER` + `HEALTHCHECK` in `Dockerfile`, and add post-deploy `/ready` verification.
- **Dependencies:** Phase 1 test repairs | **Complexity:** `Medium`

---

## 12. Frontend Audit

### Finding F-015 — Hardcoded Status/Version Claims, Misleading Scientific Copy, Double Inference Calls & Error-Handling Bugs
- **Component:** `frontend/src/pages/{Home,About,Predict,Dashboard,PrivacyPolicy}.tsx`, `Footer.tsx`, `Navbar.tsx`, `ShapBars.tsx`, `utils/toast.ts`, `ExportMenu.tsx`
- **Severity:** `P1` | **Verification status:** `Partially implemented` | **Confidence:** `High`
- **Evidence:**
  - **Hardcoded fake operational status & version branding:** `Home.tsx:24` (`SYSTEM OPERATIONAL`), `Footer.tsx:26` (`SYSTEMS NOMINAL`), `Footer.tsx:102` (`v2.4.1 (STABLE)`), `Dashboard.tsx:333` (`pipeline actively trying to beat it` even if stale/failed).
  - **Scientifically & factually inaccurate terminology:**
    - `Predict.tsx:283`: `'SAFE!'` instead of `Predicted Non-Hazardous`.
    - `Predict.tsx:286`: raw uncalibrated `max(P(0), P(1))` labeled `Confidence`.
    - `Home.tsx:30,87`, `About.tsx:37`, `Footer.tsx:22`: `"multi-model ensemble"` (actually candidate benchmarking serving 1 model) and `"real-time"` (actually on-demand user inference).
    - `Home.tsx:116-124`: `"Built on peer-reviewed research"` directly above `"arXiv preprint"`.
    - `Predict.tsx:24-25`: `Apophis-like` (`H=16.9`, `d=0.31–0.68 km`) and `Chicxulub scale` (`d=10–12 km`) presets violate NASA's `H`-to-diameter relationship, triggering synthetic out-of-manifold behavior.
  - **Double backend call (`Predict.tsx:74-85`):** Fires `POST /predict` and `POST /explain` in parallel per click, doubling compute and rate-limit burn (`5 clicks/min` effective limit).
  - **Broken error handling:** `Dashboard.tsx:73` only checks `champRes.ok`, ignoring failures on the other 4 endpoints; `toast.ts:78-89` (`handleApiError`) reads `error?.response?.status` (Axios shape) instead of Fetch errors; `NumberInput.tsx` receives no `min`/`max` bounds from `Predict.tsx`.
  - **Legal contradiction:** `PrivacyPolicy.tsx:25,33,42` claims no accounts, 30-day auto-purge, and no persistent storage of simulation inputs.
  - **Minor UX/a11y:** No 404 route in `App.tsx`, mobile menu button (`Navbar.tsx:110`) lacks `aria-label`, `ExportMenu.tsx:92` leaks `ObjectURL`, `oxlint` warns on `AuthContext.tsx:22` and `Dashboard.tsx:100`.
- **Recommended remediation:** Fix scientific and legal copy, wire live `/ready` to status badges, remove hardcoded version string, unify `/predict`+`/explain` call, fix `ShapBars.tsx` and `handleApiError`, replace `xlsx@0.18.5`, add 404 route & ARIA labels.
- **Dependencies:** Phase 0 & Phase 1 | **Complexity:** `Medium`

---

## 13. Security & Privacy Audit

### Summary of Security Findings
- **Confirmed clean:** No real API keys, tokens, passwords, or `.env` / `.dvc/config.local` files were found committed in tracked Git files or Git history. Frontend exposes only `VITE_SUPABASE_ANON_KEY`.
- **Confirmed vulnerabilities (see `BLOCKERS_AND_RISKS.md` for full details):**
  - `P0` HTML injection in `/contact` email (`routes.py:125-135`, missing `html.escape()` & `EmailStr`/`max_length`).
  - `P0` Unauthenticated public access to `/dashboard/recent` (`dashboard_routes.py:160`) exposing all logged prediction inputs + contradiction with `PrivacyPolicy.tsx`.
  - `P0` Unmaintained `xlsx@0.18.5` (`frontend/package.json:26`, CVE-2023-30533, CVE-2024-22363) + unescaped CSV formula export (`ExportMenu.tsx:36`).
  - `P1` Wildcard CORS (`main.py:121-126`), `HS256` in JWKS allowlist (`auth.py:34,112`), unauthenticated uncached `/dashboard/*` DoS amplification against DagsHub, shared proxy-IP guest rate limiting (`auth.py:131`).
  - `P2` Internal exception leakage in HTTP 500/400 responses (`main.py:151`, `routes.py:106`), plaintext user UUID & contact email logging (`routes.py:59,92,145`), container running as `root`, unpinned GitHub Actions tags, expired local `GITHUB_TOKEN`, pickle-based `mlflow.sklearn.load_model` deserialization (low immediate risk since registry is private, but should verify artifact digest/provenance).

---

## 14. Testing & Maintainability Audit

### Finding F-016 — Broken Test Collection, Empty Stubs & Unverified Coverage
- **Component:** `tests/`, `src/tests/`, `frontend/tests/e2e.mjs`
- **Severity:** `P1` | **Verification status:** `Confirmed broken` | **Confidence:** `High`
- **Evidence:**
  - `pytest tests/ src/tests/` aborts during collection with **2 ImportErrors**: `tests/integration/test_airflow_xcom.py` (`No module named 'airflow'`) and `tests/unit/test_trainer.py` (`cannot import name 'train_model'`).
  - 6 of 13 test files are **0 bytes**: `tests/conftest.py`, `tests/integration/test_api.py`, `tests/integration/test_pipeline.py`, `tests/unit/test_ingestion.py`, `tests/unit/test_schemas.py`, `tests/unit/test_validation.py`.
  - Ignoring collection errors: **2 failed, 16 passed** (`test_ingestion_403_forbidden_logs_correctly` failed outdated assertion after 30s retry delay; `test_init_registry_missing_env` failed due to repo-name casing mismatch with local `.env`).
  - Zero tests exist for `predictor.py` (inference/SHAP/anomaly), `prediction_logger.py`, `dashboard_routes.py`, `versioning.py`, `routes.py:/contact`, or `trainer.py:select_and_promote_champion`.
  - `frontend/tests/e2e.mjs` only checks `/dashboard` -> `/login` redirect (not executed in CI).
  - `pyproject.toml` pins `scikit-learn==1.8.0`, `fastapi==0.115.0`, `dagshub==0.7.0`, and `poetry.lock` provides lockfile reproducibility; frontend `package-lock.json` is tracked.
- **Recommended remediation:** Delete obsolete Airflow test and dead `registry.py` tests, relocate `src/tests/`, repair `test_ingestion.py` and `test_trainer.py`, add comprehensive isolated unit/integration tests covering all critical modules, and enforce them in GitHub Actions CI.
- **Dependencies:** Phase 1 | **Complexity:** `Medium`

---

## 15. Future Transformation Readiness Assessment

| Capability Area | Existing Reusable Foundation | Missing Prerequisites | Architectural Compatibility | Scientific Validity | Engineering Complexity | Hosting / Resource Impact | Recommended Phase |
|---|---|---|---|---|---|---|---|
| **Data Foundation** (permanent archive, backfill, incremental, Parquet, lineage) | Chunked NeoWs fetcher, Hydra config, DVC remote | Object storage (R2/S3), incremental upsert, multi-approach flattening, JPL SBDB client, manifest hashing | High (clean modular `data/` package) | High (resolves 3-positive sample crisis) | Medium–Large | Minimal (R2 free tier handles GBs of Parquet/JSON) | **Phase 2** |
| **ML Intelligence** (valid target, baseline, leakage-safe CV, calibration, threshold tuning, fair promotion, SHAP/anomaly fix) | 3 tree estimators, sklearn Pipeline, TreeExplainer, IsolationForest | ≥5,000-row dataset, grouped/temporal CV, calibration, common-holdout champion re-eval, ECDF anomaly rank | Medium (requires refactoring `trainer.py` & `predictor.py`) | **Critical** (fixes current scientific invalidity) | Large | Training still fits GHA `ubuntu-latest` (2–5 min) | **Phase 3** |
| **Autonomous MLOps** (drift monitoring, perf tracking, drift-triggered retrain, hot-reload, rollback, model cards, alerts) | MLflow tracking, `evidently` dep, GHA workflows, Discord webhook env | Drift job (`drift.yaml`), Postgres pipeline ledger, atomic reload/restart, alert dispatcher, model card generator | High once DB telemetry & CI gates fixed | High | Large | Needs reliable Postgres + webhook; zero-downtime reload avoids HF cold-start drops | **Phase 4** |
| **Platform Transparency** (public experiment explorer, privacy-safe MLflow proxy, downloadable checksummed reports) | `/dashboard/leaderboard` & `/champion` routes, `ExportMenu.tsx` | Allowlisted TTL-cached proxy, static Model Card + SHA-256 generator, PII scrubbing | High | High | Medium | Caching *reduces* DagsHub load vs current uncached proxy | **Phase 4** |
| **Asteroid Intelligence** (upcoming close-approach feeds, scored rankings, catalog search, JPL SBDB, CNEOS Sentry, orbital viz, impact energy, watchlists) | Dark glassmorphic React UI, Supabase Auth, FastAPI, Resend | CNEOS CAD/Sentry/SBDB sync jobs, relational asteroid DB schema, batch scoring worker, physics energy calculator, 3D orbital canvas, RLS watchlists | Medium (requires moving beyond stateless single-inference API) | **High if strictly separated** (PHA vs Sentry impact prob vs hypothetical energy) | Very Large | **Exceeds HF Spaces free `cpu-basic` sleep limits**; likely requires always-on backend host + Postgres indexing | **Phase 5** |

### Readiness Verdict
**The repository is NOT ready for Phase 5 feature expansion.** Launching new intelligence feeds or orbital risk features on top of broken telemetry, a 3-positive locked champion, unverified Supabase schemas, vulnerable dependencies, and zero CI test gates would compound technical debt and undermine scientific trust. **Execute Phases 0–3 (Foundational Recovery) first.**
