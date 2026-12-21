# NEO-Sentinel — Actual Current Architecture

This document describes the **verified current architecture** established strictly from source code, configuration files, Git/DVC history, and live read-only runtime probes as of `2026-12-14`. It intentionally highlights discrepancies against `README.md` and `ArchitectureFlowchart.tsx`. Proposed architectural changes are isolated in Section 5.

---

## 1. End-to-End Pipeline Architecture (Ingestion, Validation, DVC, Training, Promotion & Deploy)

```mermaid
flowchart TD
    subgraph GHA["GitHub Actions: retrain.yml (ubuntu-latest ephemeral runner)"]
        TRIG["Cron 07:30 UTC (drifts 00:28-23:15 UTC) / workflow_dispatch"] --> PRE["Snapshot @champion run_id via MlflowClient"]
        PRE --> ING["Step 1: ingestion.py\nNASA NeoWs /feed (31d window, 5x 7d chunks)\nWrites 1 CSV: data/raw/neo_rolling_30d_TODAY.csv"]
        ING --> VAL["Step 1.5: validation.py\nGreat Expectations (ephemeral context)\nPermissive checks (mostly=0.95); no report saved"]
        VAL -->|Fail: exit 1| DROP["Raw CSV lost on ephemeral runner\nNo quarantine / no alert"]
        VAL -->|Pass| DVC["Step 1.75: versioning.py\nNO dvc pull -> dvc add data/ (nfiles=1)\ndvc push to DagsHub (3 retries)"]
        DVC --> GIT["git commit data.dvc (overwrites HEAD to 1 file)\ngit push origin + git push --force dagshub"]
        GIT --> TRN["Step 2: trainer.py\nLoads single ~140-row CSV\n80/20 split (~3 hazardous in test!)"]
        TRN --> M1["XGBoost (SMOTE)"]
        TRN --> M2["LightGBM (is_unbalance)"]
        TRN --> M3["Random Forest (balanced)"]
        M1 & M2 & M3 --> SEL["select_and_promote_champion()\nCompares today's 3-pos split vs\nstale historical @champion metrics!"]
        SEL -->|Champion v18 locked at 1.0/1.0| NOPROMO["No promotion (81 days unchanged)"]
        SEL -->|If promoted| PROMO["Register new version + @champion alias\nFit IsolationForest (typo ignores yaml)\nLog SHAP summary plot"]
        PROMO --> DET["Compare post vs pre @champion run_id"]
        NOPROMO --> DET
        DET -->|Changed| DEP["Call deploy.yml\ngit push --force space HEAD:main"]
        DET -->|Unchanged| END["Job completes GREEN"]
    end

    NASA["NASA NeoWs REST API"] --> ING
    DVC --> DHDVC["DagsHub DVC Remote\n(Content-addressed MD5 blobs;\nold blobs survive only if dvc gc never runs)"]
    TRN --> DHML["DagsHub MLflow Tracking & Registry\n(Private: 403/400 anon;\n@champion = v18 since 2026-09-24)"]
    PROMO --> DHML
    DEP --> HF["Hugging Face Spaces\nDocker Rebuild (Root Dockerfile)\nNo post-deploy verification"]
```

---

## 2. Live Serving, Explainability, Telemetry & Frontend Architecture

```mermaid
sequenceDiagram
    actor User
    participant FE as React/Vite SPA (Vercel)
    participant SBAuth as Supabase Auth (Google OAuth + JWKS)
    participant API as FastAPI + Uvicorn (HF Spaces cpu-basic)
    participant MLF as DagsHub MLflow Registry
    participant PG as Supabase PostgreSQL (Session Pooler :5432)
    participant Resend as Resend Email API

    Note over API,MLF: Container Cold Start (~16s, once only, no hot-reload)
    API->>MLF: _bootstrap_dagshub() + load models:/...@champion + anomaly_detector
    API->>API: Cache shap.TreeExplainer(classifier) in memory
    API->>PG: init_db_pool(DATABASE_URL) [no sslmode, manual parse; OperationalError swallowed -> _db_pool=None]

    Note over User,SBAuth: Authentication Flow
    User->>FE: Visit /predict or /dashboard (ProtectedRoute)
    FE->>SBAuth: Google OAuth PKCE
    SBAuth-->>FE: Supabase JWT access_token

    Note over User,API: Prediction + Explanation Flow (Double Request Anti-Pattern)
    User->>FE: Click "Run Classification"
    par Parallel Requests (2/10 rate-limit tokens consumed)
        FE->>API: POST /predict (Bearer JWT)
        API->>SBAuth: PyJWKClient verify JWT (allows HS256!)
        API->>API: Sync predictor.predict() on event loop
        API-->>FE: PredictionResponse (is_hazardous, confidence, is_anomaly, anomaly_score)
        API--)PG: BackgroundTask log_prediction() [silent no-op if _db_pool=None; dead conn not closed]
    and
        FE->>API: POST /explain (Bearer JWT)
        API->>SBAuth: PyJWKClient verify JWT
        API->>API: Sync predictor.explain() -> re-runs predict() + TreeExplainer (returns Z-scores, no base_value)
        API-->>FE: ExplainResponse (explanations; anomaly fields None)
    end
    FE->>User: Render "SAFE!"/"POTENTIALLY HAZARDOUS", invalid anomaly %, broken ShapBars

    Note over User,PG: Dashboard Flow (Unauthenticated Backend Endpoints!)
    User->>FE: Open /dashboard
    FE->>API: 5 parallel GETs: /dashboard/{champion,leaderboard,summary,recent,trends}
    API->>MLF: Sync uncached MlflowClient() calls (blocks event loop ~4.4s!)
    API->>PG: Sync psycopg2 queries [on None/OperationalError -> silently returns HTTP 200 zeros/empty arrays]
    API-->>FE: champion=v18, summary={total:0, run_id:null}, recent=[], trends=[]

    Note over User,Resend: Contact Form Flow
    User->>FE: Submit /contact
    FE->>API: POST /contact (optional JWT; proxy IP rate limit)
    API->>Resend: Sync Emails.send() with unescaped HTML payload
```

---

## 3. Dataset Persistence Lifecycle (Current Reality)

```mermaid
flowchart LR
    A["Ephemeral GHA Runner\n(data/ absent; no dvc pull)"] --> B["ingestion.py writes\n1 CSV (~15 KB, ~140 rows)"]
    B --> C{"validation.py\n(Great Expectations)"}
    C -->|Fail| D["Runner exits\nRaw CSV permanently lost"]
    C -->|Pass| E["dvc add data/\nCreates data.dvc (nfiles: 1)"]
    E --> F["dvc push\nUploads MD5 .dir + CSV to DagsHub"]
    F --> G["git commit data.dvc\nHEAD now references ONLY today's 1 CSV"]
    G --> H["Historical Commits\n72 local commits (2026-07-26 -> 2026-10-04)\n+ newer remote commits -> recoverable via git checkout"]
    G --> I["Gap: 2026-04-22 -> 2026-07-25\nNo Git data.dvc commits -> unreferenced"]
    F --> J["HAZARD: Any future 'dvc gc -w -c'\nwill delete ALL non-HEAD historical blobs"]
```

---

## 4. Documented vs. Actual Architecture Discrepancies

| Aspect | Documented (`README.md` / `About.tsx` / `PrivacyPolicy.tsx`) | Verified Actual Implementation |
|---|---|---|
| **ML Model Type** | "Multi-model ensemble" | Benchmarks 3 independent models (XGBoost, LightGBM, RF) and serves 1 standalone winner (`v18` Random Forest). |
| **Data Persistence** | "Content-hashed, fully reproducible dataset lineage" | Single-file daily overwrite at `HEAD` (`nfiles: 1`); 3-month gap (`2026-04-22`–`2026-07-25`); vulnerable to `dvc gc`; training never accumulates history. |
| **Telemetry & Privacy** | `PrivacyPolicy.tsx`: no accounts required, simulation inputs discarded in memory, 30-day auto-purge. `README.md`: real-time Supabase telemetry. | Google OAuth required for `/predict` & `/dashboard`; `/predict` attempts Supabase persistence; no 30-day purge job; live `/dashboard/summary` returns `0` due to DB failure masking; `/dashboard/recent` has zero auth. |
| **Model Serving & Reload** | "A newly promoted champion model becomes live on the next container restart" | Loads once at cold start only; `/dashboard/champion` queries MLflow live (not in-memory `app.state.predictor`), creating potential drift between displayed and served models. |
| **Drift Monitoring** | `evidently` in `pyproject.toml`; `configs/monitoring/drift.yaml` | `drift.yaml` and `alerts.py` are empty 0-byte files; `evidently` is never imported anywhere in `src/`. |
| **Health & Status Badges** | `Home.tsx` `SYSTEM OPERATIONAL`, `Footer.tsx` `SYSTEMS NOMINAL`, `v2.4.1 (STABLE)` | 100% hardcoded static JSX strings; `routes.py:/health` shadows `main.py:/health` and checks neither model nor DB health. |
| **Research Citation** | `Home.tsx`: "Built on peer-reviewed research / published academic study" | Cites `Mondal et al. · arXiv preprint · March 2025` (preprint, not peer-reviewed). |
| **Container & Local Dev** | `docker/` folder documented as HF Spaces Dockerfile | HF Spaces actually uses root `Dockerfile` (with `libgomp1`); `docker/Dockerfile` is an outdated duplicate missing `libgomp1`; `docker/docker-compose.yml` is obsolete Airflow. |

---

## 5. Critical Single Points of Failure & Failure Modes

1. **Silent Database Failure Masking (`prediction_logger.py` + `dashboard_routes.py`):** Any connection failure at startup or PgBouncer disconnect during runtime silently degrades telemetry to fake HTTP `200` zeros with no alert, no retry/reconnect, and no degraded health status.
2. **Event-Loop Head-of-Line Blocking (`dashboard_routes.py` + `routes.py`):** Synchronous DagsHub MLflow calls inside `async def` handlers stall the single Uvicorn worker for 3.5–4.5s per concurrent dashboard load; unauthenticated public traffic to `/dashboard/*` can exhaust DagsHub rate limits or freeze `/predict`.
3. **Champion Lock-In (`trainer.py`):** Comparing new runs against a stale historical `1.0000/1.0000` champion permanently freezes model updates without triggering any warning or workflow failure.
4. **Startup Hard Dependency on DagsHub (`main.py:96-107`):** If DagsHub is temporarily unreachable during a Hugging Face Spaces restart, `lifespan` raises an unhandled exception and crashes the container completely.
5. **Ephemeral Runner Data Loss (`retrain.yml`):** Any validation failure (`Step 1.5`) or DVC push outage (`Step 1.75`) discards the day's raw NASA snapshot permanently.
6. **Zero CI Test Gate (`deploy.yml`):** Every `push` to `main` force-pushes directly to Hugging Face Spaces without running `pytest`, `ruff`, `oxlint`, or `vite build`.

---

## 6. Separation of Current State vs. Proposed Target Architecture

The diagrams above represent **strictly what exists today**. Proposed improvements — including append-only object storage + partitioned Parquet datasets, JPL SBDB / CNEOS Sentry enrichment, common-holdout calibrated champion evaluation, async/cached FastAPI serving with runtime model attestation, privacy-safe public experiment proxy + downloadable model cards, and drift monitoring — are intentionally deferred to `docs/audit/TRANSFORMATION_ROADMAP.md` and `docs/audit/FULL_TECHNICAL_AUDIT.md`.
