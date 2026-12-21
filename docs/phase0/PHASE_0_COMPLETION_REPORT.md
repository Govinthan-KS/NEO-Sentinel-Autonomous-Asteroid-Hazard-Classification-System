# NEO-Sentinel — Phase 0 Completion Report: Foundational Recovery

**Report Date:** `2026-12-21`  
**Audit & Recovery Scope:** Independent verification of the `2026-12-14` technical audit against `2026-12-21` repository & live service state, safe Git reconciliation, complete historical DVC/MLflow/local dataset recovery, Supabase & Hugging Face Spaces forensic diagnosis, security/privacy verification, and production integration readiness of frozen research `Arch 3`.  
**Frozen Research Integrity Check:** `10/10` frozen `research/data/` raw & split files verified (`SHA-256`), `32/32` Stage 5 artifacts verified (`SHA-256`), `59/59` research `pytest` tests passing, zero research files modified.  
**Production Code Mutation Check:** Zero production application files modified, zero deployments or model promotions triggered, zero destructive Git operations or `dvc gc` executed.

---

## Executive Summary

Phase 0 **resolved the two biggest operational unknowns** from the December 14 audit and secured the repository's historical data before any Phase 1 code changes begin:

1. **Historical DVC Recovery Exceeded Expectations (`93.9%` Calendar Coverage Recovered):** Scanning all `1,012` MLflow runs on DagsHub uncovered **`84` MLflow-only DVC hashes** spanning the "missing 3-month Git gap" (`2026-05-01` → `2026-07-25`). **`232 / 232` (`100%`)** of all referenced `.dir` manifests and CSV blobs (`148` Git+MLflow + `84` MLflow-only) were recovered from DagsHub's DVC remote and MD5/SHA-256 verified alongside **`7` local-only CSVs** (`backups/phase0_historical_dvc_archive/`, `3.53 MB`, `1,582` unique NEOs / `152` unique PHAs, covering `229 / 244` calendar days).
2. **Supabase Telemetry Root Cause Proven Live (BLK-01 Resolved):** While Supabase Session Pooler **port `5432` timed out (`16.07s`)**, **Transaction Pooler port `6543` (`sslmode="require"`) connected cleanly in `1.29s`**, revealing **`70` real prediction rows** in `public.predictions` (`2026-07-27` → `2026-10-06`, including `9` rows logged by live champion `v18`), `5` proper indexes, and `RLS=True` (`0` PostgREST policies). Meanwhile, unescaped `?` and `%` characters in the `DATABASE_URL` password broke standard DSN parsing, and `prediction_logger.py` + `dashboard_routes.py` silently swallowed startup/query `OperationalError`s to return fake HTTP `200` zeros on HF Spaces!
3. **Hugging Face Spaces Sleep/Cold-Start Failure Confirmed Live:** On initial probe (`2026-12-21`), HF Space was **`stage = SLEEPING`** (`gcTimeout = 172,800s` = 48h inactivity sleep, `lastModified = 2026-10-04`, `sha = 51110a89ee`), causing all 5 initial HTTP requests to time out (`>15s`) before waking `~60s` later into `RUNNING`.
4. **Local & Remote Git Reconciled Cleanly (`51110a8` → `8fc04cf`):** Safely fast-forwarded `75` daily `data.dvc` commits (`0` ahead, `75` behind, ONLY `data.dvc` modified) via `git merge --ff-only origin/main`, preserving 100% of untracked `docs/`, `research/`, `data/raw/*.csv`, and `pipeline_flowchart.png`.

---

## 1. Independent Verification of the December 14 Audit vs. December 21 State

| Dec 14 Audit Finding | Dec 21 Independent Verification Result | Delta / New Evidence |
|---|---|---|
| **Git Divergence (`51110a8` vs `f413bb9`)** | **RECONCILED** (`51110a8` → `8fc04cf`, `2026-12-20`) | `75` commits fast-forwarded safely; ONLY `data.dvc` changed across all 75 commits. Confirms zero code/deploy updates since `2026-10-04`. |
| **Champion Lock-In (`v18`, `2026-09-24`)** | **CONFIRMED WORSE (81 → 88 days)** | Live MLflow Registry still holds `18` versions with `@champion = v18` (`6135e494`, `recall=1.0, f1=1.0`) across `1,012` runs. |
| **DVC 3-Month Unarchived Gap (`Apr 22 – Jul 25`)** | **PARTIALLY OVERTURNED / RECOVERED** | `84` MLflow-only DVC hashes bridged `83` of those missing days (`May 1 – Jul 25`), plus `2` local-only days (`Apr 25`, `Apr 30`). Only `15` calendar days lack exact daily snapshots across `244` days. |
| **Supabase Telemetry Broken & Masked as Zeros** | **CONFIRMED & ROOT CAUSE PROVEN (BLK-01 Resolved)** | Port `5432` times out (`16.07s`); port `6543` (`sslmode=require`) connects in `1.29s` and holds **`70` real rows** (`2026-07-27`–`2026-10-06`). Password contains unescaped `?`/`%`. HF Space returns `total_predictions: 0` in `0.78s` because `_db_pool` failed at boot and is `None`. |
| **HF Spaces Operational Reliability** | **CONFIRMED DEGRADED (NEW LIVE FINDING)** | Space auto-sleeps after 48h (`stage=SLEEPING`, `gcTimeout=172800s`), timing out initial visitor requests (`>15s`). Once awake, `/health` returns shadowed `{"status":"ok"}` (`routes.py:44`). |
| **Cron Drift & Double Runs (`retrain.yml`)** | **CONFIRMED ONGOING** | Continued after Dec 14: zero runs on `2026-12-14`, **two runs on `2026-12-16`** (`b4ddfaf`, `22a4a44`). No `concurrency:` block. |
| **Security & Privacy Findings (`P0-03..P0-05`, `P1-07`)** | **100% CONFIRMED** | Zero secrets committed in Git history (`.env`, `.dvc/config.local`, `supabase_logs.csv` verified untracked & `0` historical commits). Confirmed open: `/contact` HTML injection (`routes.py:125-135`), unauthenticated `/dashboard/recent` (`dashboard_routes.py:160`), `PrivacyPolicy.tsx` contradictions, `xlsx@0.18.5` (`frontend/package.json:26`), wildcard CORS (`main.py:121`), `HS256` in JWKS allowlist (`auth.py:34,112`). |
| **Broken Test Suite & Frontend Build** | **100% CONFIRMED** | `pytest tests/ src/tests/ --collect-only` exits `2` (`test_airflow_xcom.py`, `test_trainer.py`); `frontend` `tsc -b --noEmit` exits `0`. |

---

## 2. Git History Reconciliation & Working Tree Safety

- Executed strictly read-only `git fetch origin --prune`, verified `HEAD...origin/main = 0 ahead / 75 behind`, verified `git diff --name-status HEAD..origin/main` touched **solely `data.dvc`**, and confirmed zero local edits to `data.dvc`.
- Executed non-destructive `git merge --ff-only origin/main`: local `main` now matches `origin/main` at `8fc04cf` (`data: rolling window update 2026-12-20`).
- Verified zero impact on untracked `docs/`, `research/`, `pipeline_flowchart.png`, and gitignored `data/raw/*.csv`.

---

## 3. Historical DVC, MLflow & Local Dataset Recovery

Implemented and ran [scripts/phase0_recover_dvc_archive.py](../../scripts/phase0_recover_dvc_archive.py) (strictly read-only against Git, DagsHub MLflow, DagsHub DVC, and `data/`). Full checksummed inventory: [HISTORICAL_ARCHIVE_MANIFEST.md](HISTORICAL_ARCHIVE_MANIFEST.md) & [HISTORICAL_ARCHIVE_MANIFEST.json](HISTORICAL_ARCHIVE_MANIFEST.json).

- **Recovered & Verified:** `232 / 232` `.dir` manifests, `232 / 232` unique non-empty CSV blobs (`100%` MD5-verified + SHA-256 hashed, `3,528,914 bytes`), plus `7` local-only CSVs (`data/raw/`), `1` empty `production_logs.parquet`, and `3` `.dvc/cache` files -> stored in `backups/phase0_historical_dvc_archive/`.
- **Coverage Breakthrough:** `229 / 244` calendar days (`93.9%`, `2026-04-21` → `2026-12-20`) covered (`144` Git+DVC, **`83` MLflow-only+DVC**, `2` local-only); only `15` single/short days missing exact daily snapshots (`Apr 22–24`, `Apr 26–29`, `May 26`, `Jun 11`, `Jun 13`, `Jul 30`, `Oct 26`, `Dec 1`, `Dec 10`, `Dec 14`).
- **Deduplicated Legacy Corpus:** `1,582` unique NEOs (`152` unique PHAs) across all recovered NeoWs rolling CSVs (consistent 9-column schema across all `232` DVC files).

---

## 4. Supabase Telemetry & Hugging Face Spaces Forensic Diagnosis

### 4.1 Supabase Telemetry Failure Chain (Fully Diagnosed)
1. **Live Database State (Verified via Port `6543`, `sslmode="require"` in `1.29s`):**
   - `public.predictions` exists with `13` columns, `5` btree indexes, `RLS enabled = True` (`forced = False`), and `0` PostgREST policies (correctly blocking direct PostgREST scraping; `supabase_logs.csv` `2026-07-30..31` confirms `493/500` entries were PostgREST `3F000: schema "pg_pgrst_no_exposed_schemas" does not exist` while Postgres checkpoints succeeded).
   - Contains **`70` real rows** spanning `2026-07-27T03:49:08Z` to `2026-10-06T06:01:08Z` (`18` hazardous, `23` anomalies, `23` `NULL` anomalies from pre-Isolation-Forest runs, `6` distinct `model_run_id`s, including `9` rows from live champion `v18` `6135e494` on `2026-10-04..06`).
2. **Why Production HF Spaces Shows `0` Predictions:**
   - **Port `5432` Timeout:** Session Pooler port `5432` timed out (`16.07s`) while Transaction Pooler port `6543` succeeded in `1.29s`.
   - **Unescaped Special Characters in `DATABASE_URL` Password (`?`, `%`):** Breaks standard `psycopg2.connect(dsn)` and `urlparse()`; `prediction_logger.py`'s manual `.split()` omits `sslmode="require"` and corrupts `dbname` if `?sslmode=require` is present.
   - **Silent Zero-Masking & No Pool Recovery:** `init_db_pool()` catches `OperationalError` and leaves `_db_pool = None` permanently; `dashboard_routes.py` returns HTTP `200` with `total_predictions: 0` / `[]` in `0.74–0.78s`.
   - **Secondary 30-Day Trends Window Effect:** Because the newest row is `2026-10-06`, `/dashboard/trends` (`INTERVAL '30 days'`) currently has `0` recent rows even once connected — `/dashboard/summary` (`70` rows) and `/dashboard/recent` (`20–50` rows) will immediately populate once port `6543` + `sslmode="require"` is configured.

### 4.2 Hugging Face Spaces Reliability Findings
- **48-Hour Inactivity Sleep (`gcTimeout = 172,800s`):** Confirmed live (`stage = SLEEPING` → `>15s` request timeouts → `~60s` cold start loading DagsHub/MLflow/XGBoost/SHAP → `RUNNING`).
- **Stale Deployment (`sha = 51110a89ee`, `2026-10-04`):** `78` days without redeploy because `v18` is locked and GitHub Actions `GITHUB_TOKEN` pushes from `retrain.yml` do not trigger `deploy.yml`.
- **Zero-Cost Mitigation (Phase 1):** Scheduled 24-hour GitHub Actions `/health` keepalive ping + threadpool execution + 60–120s MLflow TTL caching + frontend cold-start wake-up UX.

---

## 5. Security & Privacy Verification

- **No Tracked Credentials Found:** Verified `.env`, `.dvc/config.local`, and `supabase_logs.csv` are untracked and have **`0` commits across full Git history**. Tracked secret regex scan returned `0` real secrets (only placeholder string in `.env.example`).
- **Confirmed Open Vulnerabilities (Targeted in Phase 1):**
  - `P0-03`: `PrivacyPolicy.tsx` contradicts OAuth + persistent Supabase storage (`147`-day-old rows) + unauthenticated `GET /dashboard/recent`.
  - `P0-04`: Unescaped HTML interpolation in `/contact` email (`routes.py:125-135`) + unbounded `ContactRequest` strings.
  - `P0-05`: Abandoned `xlsx@0.18.5` in `frontend/package.json` + unescaped CSV formula prefixes.
  - `P0-06`: Unescaped `?`/`%` characters in `DATABASE_URL` password.
  - `P1-07`: Wildcard CORS (`main.py:121`), `HS256` in JWKS allowlist (`auth.py:34,112`), missing `SUPABASE_URL` check in `docker/entrypoint.sh`, proxy-IP guest rate-limit sharing.
  - `P2-03` / `P2-04`: Plaintext user ID/email logging in `routes.py`, raw exception strings in HTTP 500/400 responses, `root` container user, and local `supabase_logs.csv` diagnostic dump.

---

## 6. Production Integration Assessment of Frozen Research Classifier (`Arch 3`)

The completed Stage 1–5 research program validated **`Arch 3` (Physics-Gated Mondrian Selective Classifier + Missing-Critical-Feature Guard)** on `43,306` JPL SBDB NEOs and `151,438` CNEOS CAD approaches (`59/59` tests, `6/6` pre-registered hypotheses confirmed).

| Dimension | Current Production (`v18`) | Frozen Research Champion (`Arch 3`) | Production Integration Requirement (Phases 2–3) |
|---|---|---|---|
| **Data Source & Features** | NASA NeoWs 30d rolling (~150 rows); 6 redundant/constant features (`H`, `d_min`, `d_max`, `v_rel`, `miss_dist`, constant `Earth`). | **Primary `R2`:** JPL SBDB `[H, q, e, i]` (`4` non-redundant features, MOID-free). **Supporting `R1`:** CNEOS CAD `[H, dist, v_rel, v_inf]` (compatible with flyby-only mode!). | **Phase 2:** Add JPL SBDB + CNEOS CAD incremental sync (zero-cost NASA/JPL public APIs). **Phase 3:** Serve dual-mode `R2` (orbital inputs) & `R1` (flyby-only backward compatibility for legacy NeoWs inputs). |
| **Decision Output** | Forced binary `is_hazardous: bool` + uncalibrated `confidence`. | **3-Way Selective Verdict:** `Accepted Non-PHA ({0})`, `Accepted PHA ({1})`, or **`Abstain / Defer ({0, 1} / ∅)`** + calibrated `P(PHA | x)` + conformal prediction set + Layer 1 rule / Guard trigger metadata. | **Phase 3:** Additive API schema fields (`decision_verdict`, `conformal_set`, `calibrated_pha_probability`, `decision_layer`, `guard_triggered`) preserving backward compatibility; update `Predict.tsx` to display 3-way verdicts & explicit non-impact-probability disclaimer while keeping the dark UI aesthetic. |
| **Missing Inputs** | Crashes or silently misroutes `NaN`s. | Deterministic **Missing-Critical-Feature Guard** deferring unscreened objects missing `H` or `q` (`92.3%` XGBoost FN cut at `MCAR 25%`). | **Phase 3:** Allow optional nullable orbital inputs in `R2` API schema; enforce Guard deterministically before ML inference. |
| **Explainability (SHAP)** | Broken `ShapBars.tsx` (duplicated labels, Z-scores, mismatched scale). | **Two-Stage Explainability:** Layer 1 deterministic inequality trace (`78%–89%` of NEOs) + Layer 2 exact Platt-calibrated log-odds SHAP (`err < 1e-5`). | **Phase 3:** Return `explanation_stage` (`physics_gate` | `missing_feature_guard` | `layer2_calibrated_shap`), `base_value`, raw feature values, and calibrated log-odds contributions. |
| **Compute & Zero-Cost Hosting** | HF Spaces `cpu-basic` (2 vCPU, 16 GB RAM). | **`0.169 s` CPU fit**, **`0.57 ms / 1,000` NEOs inference**, `~22 ms / 1k` amortized SHAP, `586 MB` peak RSS. | **Fits comfortably inside existing `$0` HF Spaces `cpu-basic` + GitHub Actions `ubuntu-latest` + DagsHub MLflow** with zero GPU or paid compute needed! *(Skip `Arch 4` $M=10$ ensemble — confirmed null practical gain at `~10×` cost.)* |
| **Artifact Bundling** | Separate `model` + optional `anomaly_detector` (can drift out of sync). | Atomic bundle: `(gate_config, xgboost_G, platt_a_b, mondrian_q0_q1, anomaly_ecdf_calibrator)` logged together in one MLflow `pyfunc` model version. | **Phase 3:** Package `Arch 3` + Platt + Mondrian quantiles + empirical anomaly ECDF into a single atomic MLflow artifact so serving state can never desynchronize. |

---

## 7. Documentation vs. Implementation Discrepancies Identified

| Document | Documented Claim | Verified Code / Live Reality | Action Taken / Planned |
|---|---|---|---|
| `NEO-Sentinel-Codebase-Audit.md` (root, gitignored) | Claims Gradio UI, Streamlit Admin Dashboard, *no* SHAP, *no* Isolation Forest, *no* API auth, AWS ECS/K8s needed. | React+Vite frontend (no Gradio/Streamlit in entrypoint), SHAP + Isolation Forest + Supabase JWT auth ARE implemented. | Cataloged as obsolete pre-React draft; superseded by `docs/README.md` & `docs/phase0/`. |
| `phase_tracking.md` (root, gitignored) | Claims Streamlit launched in `docker/entrypoint.sh` and `ci.yml` deleted; marks Phases 1–7, 9 complete. | `docker/entrypoint.sh` explicitly says `[REMOVED] Streamlit`; `ci.yml` still absent; telemetry broken. | Cataloged as legacy build log; superseded by Phase 0–1 tracking under `docs/phase0/`. |
| `README.md` (root, tracked) | Claims "multi-model ensemble", `Recall >= 0.70 / F1 >= 0.50 / ROC-AUC >= 0.80` active promotion, live Supabase telemetry, and `is_potentially_hazardous` schema in older snippets. | Benchmarks 3 candidates (serves single champion, not ensemble); `v18` locked 88 days; telemetry returns `0`; `schemas.py` uses `is_hazardous` + `confidence`. | Update `README.md` during Phase 1/3 alongside code fixes. |
| `frontend/src/pages/PrivacyPolicy.tsx` | Claims no accounts, no persistent input storage, 30-day auto-purge. | Google OAuth required; `70` rows persisted in Supabase up to `147` days old; no purge job. | Fix in Phase 1 (`Workstream B`). |
| `frontend/src/pages/Home.tsx` & `Footer.tsx` | Hardcoded `SYSTEM OPERATIONAL`, `SYSTEMS NOMINAL`, `v2.4.1 (STABLE)`, "peer-reviewed" for arXiv preprint, "multi-model ensemble". | HF Space was `SLEEPING` (`2026-12-21`); no version `2.4.1`; Mondal et al. was `arXiv:2503.15901` (published in *SN Computer Science* 2026). | Wire live `/ready` badge & remove fake version branding in Phase 1; update scientific wording & citation in Phase 3. |
| `docs/audit/*` (`2026-12-14`) | Marked Supabase `BLK-01` unverified, DVC Apr–Jul gap unarchived, `v18` locked 81 days, local repo behind `f413bb9`. | `BLK-01` resolved via port `6543` (`70` rows); `84` MLflow-only DVC hashes recovered (`229/244` days); `v18` locked 88 days; local repo reconciled to `8fc04cf`. | **Archived cleanly** into `docs/archive/audit_2026-12-14/` and superseded by `docs/phase0/` under single master index [docs/README.md](../README.md). |

---

## 8. External Operations Requiring Owner Authorization

No external service was modified during Phase 0. The following actions require owner execution/approval before Phase 1 deployment:
1. Update HF Spaces `DATABASE_URL` secret to Transaction Pooler **port `6543`** with `?sslmode=require` and rotate/percent-encode the DB password.
2. Verify HF Spaces secrets (`SUPABASE_URL`, `RESEND_API_KEY`, `CONTACT_DESTINATION_EMAIL`) and inspect HF container startup logs.
3. Approve telemetry privacy/retention model for `/dashboard/recent` and `PrivacyPolicy.tsx`.
4. Upload an off-machine copy of `backups/phase0_historical_dvc_archive/` (`~3.8 MB`) and confirm strict `dvc gc` prohibition.
5. Verify Vercel production environment variables and rotate/remove the expired local `GITHUB_TOKEN`.
6. Approve proceeding to **Phase 1 implementation** per [PHASE_1_IMPLEMENTATION_PLAN.md](PHASE_1_IMPLEMENTATION_PLAN.md).
