# NEO-Sentinel — Audit Verification Log

**Audit Date:** 2026-12-14  
**Audit Mode:** Strictly read-only inspection (no application code modified, no dependencies installed, no remote writes, no workflows triggered, no secrets or PII exposed).

---

## 1. Areas Inspected

1. **Repository Structure, Git History & Configuration:** Full tracked file inventory, ignored file inventory, commit history (non-rolling and 72 local rolling-window commits), Hydra YAML configs, Poetry manifests, Dockerfiles, and `.env.example` templates.
2. **Data Ingestion, Validation & DVC Lifecycle:** `ingestion.py`, `validation.py`, `versioning.py`, `.dvc/config`, `data.dvc` full Git history (`73` commits), local `data/raw/*.csv` (`7` files), local `.dvc/cache/`, and read-only verification of 8 sampled historical DVC directory manifests and blobs on DagsHub.
3. **Scientific Validity & ML Pipeline:** `preprocessing.py`, `trainer.py`, `evaluator.py`, `registry.py`, `predictor.py`, Hydra model configs (`xgboost.yaml`, `lightgbm.yaml`, `random_forest.yaml`), empirical collinearity & deterministic baseline (`H <= 22.0`) verification on all 7 local CSVs, and in-memory statistical inspection of the actual `2026-09-24` champion dataset (`2471162dd7...`).
4. **MLflow & DagsHub Registry:** Read-only authenticated query of registered model versions (`v1`–`v18`), `@champion` metadata/metrics/params/sanitized tags/artifacts, and latest 15 child runs (`2026-12-09` to `2026-12-13`), plus anonymous read-only visibility checks.
5. **FastAPI Backend, Telemetry & Auth:** `main.py`, `routes.py`, `dashboard_routes.py`, `auth.py`, `schemas.py`, `prediction_logger.py`, `monitoring/logger.py`, `monitoring/alerts.py`, `core/config.py`, `core/exceptions.py`, `core/logging.py`, local `logs/pipeline.log` redacted error/latency analysis, local `data/production_logs.parquet`, and redacted `supabase_logs.csv` aggregate analysis.
6. **CI/CD & Deployment:** `.github/workflows/retrain.yml`, `.github/workflows/deploy.yml`, root `Dockerfile`, `docker/Dockerfile`, `docker/docker-compose.yml`, `docker/entrypoint.sh`, `.dockerignore`, public GitHub Actions run history (`331` runs), and live read-only Hugging Face Space metadata & HTTP endpoint checks.
7. **React Frontend:** `package.json`, `vercel.json`, `App.tsx`, `lib/supabase.ts`, `context/AuthContext.tsx`, `components/auth/ProtectedRoute.tsx`, `Navbar.tsx`, `Footer.tsx`, `ShapBars.tsx`, `AnimatedGauge.tsx`, `ArchitectureFlowchart.tsx`, `ExportMenu.tsx`, `NumberInput.tsx`, `utils/toast.ts`, all pages (`Home`, `About`, `Predict`, `Dashboard`, `Login`, `Profile`, `Contact`, `PrivacyPolicy`, `TermsOfService`, `License`), and `frontend/tests/e2e.mjs`.
8. **Security, Privacy & Testing:** Credential/secret pattern scan across tracked files and Git history for sensitive files, `pytest` execution on isolated tests, `oxlint`, and TypeScript `tsc -b --noEmit`.

---

## 2. Key Files Inspected

- **Root & Config:** `pyproject.toml`, `README.md`, `.gitignore`, `.dockerignore`, `.dvc/config`, `.dvcignore`, `data.dvc`, `.env.example`, `frontend/.env.example`, `Dockerfile`, `docker/Dockerfile`, `docker/docker-compose.yml`, `docker/entrypoint.sh`, `configs/config.yaml`, `configs/api/default.yaml`, `configs/data/ingestion.yaml`, `configs/training/training.yaml`, `configs/monitoring/drift.yaml`, `configs/model/{xgboost,lightgbm,random_forest}.yaml`.
- **Workflows:** `.github/workflows/retrain.yml`, `.github/workflows/deploy.yml`.
- **Backend & ML (`src/asteroid_classifier/`):** `core/{config,exceptions,logging}.py`, `data/{ingestion,validation,versioning,preprocessing,prediction_logger}.py`, `models/{trainer,evaluator,registry,predictor}.py`, `api/{main,routes,dashboard_routes,auth,schemas}.py`, `monitoring/{alerts,logger}.py`, `ui/dashboard.py`, `utils/helpers.py`.
- **Frontend (`frontend/`):** `package.json`, `vercel.json`, `src/App.tsx`, `src/lib/supabase.ts`, `src/context/AuthContext.tsx`, `src/components/auth/ProtectedRoute.tsx`, `src/components/layout/{Navbar,Footer}.tsx`, `src/components/ui/{ShapBars,AnimatedGauge,ArchitectureFlowchart,ExportMenu,NumberInput}.tsx`, `src/utils/toast.ts`, `src/pages/{Home,About,Predict,Dashboard,Login,Profile,Contact,PrivacyPolicy,TermsOfService,License}.tsx`, `tests/e2e.mjs`.
- **Tests:** `tests/conftest.py`, `tests/integration/{test_airflow_xcom,test_api,test_pipeline}.py`, `tests/unit/{test_evaluator,test_ingestion,test_preprocessing,test_registry,test_schemas,test_trainer,test_validation}.py`, `tests/unit/data/{test_ingestion,test_validation}.py`, `src/tests/test_auth_and_rate_limit.py`.

---

## 3. Diagnostic Commands Executed & Actual Results

| # | Command / Check | Purpose | Actual Outcome |
|---|---|---|---|
| 1 | `git status --short --branch`, `git log`, `git ls-files`, `git ls-remote origin` | Repo status, commit timeline, remote sync check | Local `main` at `51110a8` (`2026-10-04`), untracked `pipeline_flowchart.png`; remote `origin/main` at `f413bb9` (`2026-12-13`). 72 local rolling-window commits (`2026-07-26`–`2026-10-04`). |
| 2 | `git log -p data.dvc` + `nfiles` aggregation | Verify DVC metadata history | 73 commits touching `data.dvc` (1 commit on `2026-04-21` with `nfiles: 4`, 72 commits `2026-07-26`–`2026-10-04` with `nfiles: 1`, ~13–17 KB each). Gap: `2026-04-22` to `2026-07-25`. |
| 3 | Python analysis of `data/raw/*.csv` (7 files) | Row counts, unique IDs, class balance, nulls, feature collinearity, `H <= 22.0` baseline | 30d files: `127`–`450` rows (`15`–`19` hazardous); `orbiting_body` = 100% `Earth`; `d_max/d_min = 2.236068 = sqrt(5)` identically; `corr(H, log10(d_min)) = -1.00000000`; `H <= 22.0` achieves `1.0000` recall on 7/7 files (`F1=0.42–0.92`); `H <= 22 & dist <= 0.05 AU` achieves `1.0000` precision but `0.06–0.12` recall. |
| 4 | Python inspection of `data/production_logs.parquet` & redacted `supabase_logs.csv` | Check local telemetry logs and historical Supabase error logs | `production_logs.parquet`: `(0, 9)` (empty). `supabase_logs.csv`: 500 rows (`2026-07-30`–`2026-07-31`), 493 PostgreSQL `3F000` errors (`schema "pg_pgrst_no_exposed_schemas" does not exist`). |
| 5 | Python redacted summary of `logs/pipeline.log` | Inspect historical local API errors and latencies | Confirmed `7x init_db_pool OperationalError`, `6x dashboard OperationalError`, `14x anomaly_detector download failure`, `4.42s` synchronized event-loop stall across 4 concurrent dashboard requests, and `16s` cold start. |
| 6 | Env key presence check (`.env`, `frontend/.env`) | Compare configured env keys against `.env.example` and `entrypoint.sh` | `.env` has 15 keys vs 5 in `.env.example`; `frontend/.env` has 3 keys vs 1 in `frontend/.env.example`. `DATABASE_URL` password contains `?` (explaining manual parser in `prediction_logger.py`). All secret values redacted. |
| 7 | `git grep` secret scan & `git log -- .env ...` | Check for hardcoded secrets or committed secret files | No real credentials or `.env` / `.dvc/config.local` files found in tracked Git history. |
| 8 | `git grep` for `evidently`, `streamlit`, `gradio`, `airflow` | Verify actual usage of documented/declared dependencies | `evidently` has 0 imports in `src/`; `streamlit` only in obsolete `ui/dashboard.py`; `airflow` only in broken `test_airflow_xcom.py` and obsolete `docker/docker-compose.yml`. |
| 9 | Read-only DagsHub DVC remote GET/HEAD on 8 sampled `data.dvc` hashes | Verify whether historical DVC objects actually exist on DagsHub | **8/8 returned HTTP 200** for both `.dir` manifests and inner CSV blobs (`2026-04-21` through `2026-10-04`). |
| 10 | In-memory read-only analysis of `2026-09-24` champion CSV (`2471162dd7...`) | Establish root cause of `v18`'s `1.0000` metrics | `165` total rows, `14` hazardous; 80/20 stratified split = `132` train (`11` pos) / **`33` test (`3` pos)**. |
| 11 | Read-only MLflow query (registered versions, `@champion`, latest 15 child runs) | Verify champion state, promotion history, tags, and challenger metrics | `@champion` is `v18` (`Random Forest-30D-Rolling-2026-09-24`, all metrics `1.0`), unchanged for 81 days; `v9`–`v18` all still `stage=Production`; Dec 9–13 child runs show recall strictly quantized to `{0, 0.3333, 0.6667, 1.0}`; tags include `mlflow.user` and `mlflow.source.name`. |
| 12 | Anonymous HTTP visibility checks (GitHub, DagsHub, MLflow, DVC) | Assess public transparency & anonymous access | GitHub repo public (`HTTP 200`, renamed to `NEO-Sentinel-Autonomous-Asteroid-Hazard-Classification-System`); DagsHub repo `403`, MLflow `400`, DVC `401` (anonymous access blocked). |
| 13 | Public GitHub Actions API inspection | Verify workflow history, schedules, failures, and deploys | `331` total runs (`52` failures; last failure `2026-10-26`); daily `retrain.yml` green through `2026-12-13` with multi-hour cron drift (double run `2026-12-12`, skipped `2026-12-10`); `deploy.yml` last ran `2026-10-04` (push event). |
| 14 | Read-only Hugging Face Space metadata & public GET endpoints | Verify live production serving & telemetry status | Space `RUNNING` (`cpu-basic`, `lastModified=2026-10-04`). `/health` -> `200 {"status":"ok"}`; `/dashboard/champion` -> `200 v18`; `/dashboard/summary` -> `200 {"total_predictions":0,"hazard_rate":0.0,"anomaly_rate":0.0,"current_model_run_id":null}`; `/recent` -> `200 []`; `/trends` -> `200 []`. |
| 15 | Read-only Supabase TCP 5432 & HTTPS `/auth/v1/health` diagnostic | Inspect live Postgres schema, RLS, and row counts | Port `5432` to `pooler.supabase.com` timed out (`OperationalError: timeout expired`); HTTPS `/auth/v1/health` returned `HTTP 401` (service reachable). |

---

## 4. Automated Tests & Static Checks Executed

| Suite / Tool | Command | Result | Details |
|---|---|---|---|
| **Pytest (full suite)** | `.\.venv\Scripts\pytest.exe tests/ src/tests/ -v --tb=short` | **ERROR (exit 1)** | Aborted at collection with 2 import errors: `tests/integration/test_airflow_xcom.py` (`ModuleNotFoundError: No module named 'airflow'`) and `tests/unit/test_trainer.py` (`ImportError: cannot import name 'train_model'`). |
| **Pytest (excluding broken collection files)** | `.\.venv\Scripts\pytest.exe tests/ src/tests/ --ignore=tests/integration/test_airflow_xcom.py --ignore=tests/unit/test_trainer.py -v --tb=short` | **2 FAILED, 16 PASSED (exit 1)** | Failed: `tests/unit/data/test_ingestion.py::test_ingestion_403_forbidden_logs_correctly` (outdated error string assertion after 30s retry sleep) and `tests/unit/test_registry.py::test_init_registry_missing_env` (case mismatch `Asteroid-Hazard-Classifier` vs `.env` lowercase `asteroid-hazard-classifier`). Passed: `test_validation.py` (1), `test_evaluator.py` (3), `test_preprocessing.py` (2), `test_registry.py` (7), `src/tests/test_auth_and_rate_limit.py` (3). 13 warnings (Pydantic & `datetime.utcnow()`). |
| **Frontend Lint (`oxlint`)** | `cd frontend; npm run lint` | **PASS with 2 warnings (exit 0)** | 0 errors, 2 warnings (`AuthContext.tsx:22` `only-export-components`, `Dashboard.tsx:100` `exhaustive-deps`) across 35 files. |
| **Frontend Type Check (`tsc`)** | `cd frontend; npx tsc -b --noEmit` | **PASS (exit 0)** | 0 TypeScript compilation errors. |
| **Frontend Playwright E2E** | `frontend/tests/e2e.mjs` | **Not executed** | Requires running local Vite dev server; inspected statically (only tests `/dashboard` -> `/login` redirect). |

---

## 5. External Services Inspected & Verification Blockers

| Service | Inspection Status | Limitations / Blockers |
|---|---|---|
| **GitHub API (Public)** | Inspected read-only | Local `.env` `GITHUB_TOKEN` returned `HTTP 401` (expired/revoked), preventing authenticated download of detailed step logs for historical failed runs. |
| **DagsHub MLflow & DVC** | Inspected read-only | Authenticated read-only queries succeeded for MLflow Registry/runs and 8 sampled DVC remote blobs. Did not exhaustively verify all 73+ historical commits or post-`2026-10-04` Git commits (local clone is at `2026-10-04`). |
| **Hugging Face Spaces** | Inspected read-only (public endpoints + Space metadata) | Container runtime logs and configured Repository Secrets are private and inaccessible; no endpoint reports `app.state.predictor.run_id`. |
| **Supabase** | Partially blocked | HTTPS Auth health endpoint responded (`401`); direct Postgres TCP `5432` timed out from local network. Live table DDL, row count, and RLS policies could not be inspected. |
| **Vercel** | Blocked by external access | Production frontend URL, Vercel project settings, environment variables, and live browser console were not accessible from repository/local environment. |

---

## 6. Audit-Created Files

All audit deliverables were created exclusively under `docs/audit/` (no application code, configs, workflows, or dependencies were modified):
- `docs/audit/AUDIT_SUMMARY.md`
- `docs/audit/FULL_TECHNICAL_AUDIT.md`
- `docs/audit/SYSTEM_STATUS_MATRIX.md`
- `docs/audit/CURRENT_ARCHITECTURE.md`
- `docs/audit/BLOCKERS_AND_RISKS.md`
- `docs/audit/TRANSFORMATION_ROADMAP.md`
- `docs/audit/VERIFICATION_LOG.md`
