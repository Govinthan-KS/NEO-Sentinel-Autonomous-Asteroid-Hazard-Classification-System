import datetime
import os

# ── Headless auth kill-switch — must be set BEFORE any DagsHub/MLflow import ──
os.environ["DAGSHUB_NON_INTERACTIVE"] = "1"
_hf_token = os.environ.get("DAGSHUB_TOKEN", "")
if _hf_token:
    os.environ["DAGSHUB_USER_TOKEN"] = _hf_token

import sys  # noqa: E402
import time  # noqa: E402
import uuid  # noqa: E402
from contextlib import asynccontextmanager  # noqa: E402

import dagshub  # noqa: E402
import mlflow  # noqa: E402
from fastapi import FastAPI, Request  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from fastapi.responses import JSONResponse, RedirectResponse  # noqa: E402

# ── FIX FOR MULTIPART NAMESPACE COLLISION ──
try:
    import python_multipart.multipart

    sys.modules["multipart.multipart"] = python_multipart.multipart
except ImportError:
    pass

from asteroid_classifier.api.dashboard_routes import (  # noqa: E402
    _mlflow_cache,
    router as dashboard_router,
)
from asteroid_classifier.api.routes import router  # noqa: E402
from asteroid_classifier.api.schemas import (  # noqa: E402
    DependencyHealthResponse,
    DependencyStatus,
    LoadedModelInfo,
    ReadinessResponse,
)
from asteroid_classifier.core.config import get_config  # noqa: E402
from asteroid_classifier.core.exceptions import (  # noqa: E402
    AsteroidPipelineError,
    DatabaseTelemetryError,
    ModelNotLoadedError,
)
from asteroid_classifier.core.logging import get_logger  # noqa: E402
from asteroid_classifier.data.prediction_logger import (  # noqa: E402
    check_db_health,
    close_db_pool,
    init_db_pool,
)
from asteroid_classifier.models.predictor import AsteroidPredictor  # noqa: E402

logger = get_logger()


def get_allowed_cors_origins() -> list[str]:
    """Parse explicit CORS allowlist from environment (never defaults to '*')."""
    raw = os.getenv("CORS_ALLOWED_ORIGINS", "")
    origins = [o.strip().rstrip("/") for o in raw.split(",") if o.strip() and o.strip() != "*"]
    if not origins:
        origins = [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:3000",
        ]
    return origins


def _bootstrap_dagshub() -> None:
    """Forces headless DagsHub/MLflow authentication from environment variables."""
    os.environ["DAGSHUB_NON_INTERACTIVE"] = "1"

    token = os.getenv("DAGSHUB_TOKEN")
    repo_owner = os.getenv("DAGSHUB_REPO_OWNER")
    repo_name = os.getenv("DAGSHUB_REPO_NAME")

    missing = [
        name
        for name, val in {
            "DAGSHUB_TOKEN": token,
            "DAGSHUB_REPO_OWNER": repo_owner,
            "DAGSHUB_REPO_NAME": repo_name,
        }.items()
        if not val
    ]
    if missing:
        raise RuntimeError(
            f"[NEO-Sentinel] Missing required environment variables for headless auth: {', '.join(missing)}."
        )

    os.environ["DAGSHUB_USER_TOKEN"] = str(token)
    dagshub.init(
        repo_owner=str(repo_owner),
        repo_name=str(repo_name),
        mlflow=True,
    )
    logger.info("[NEO-Sentinel] DagsHub headless auth initialised successfully.")

    tracking_uri = os.getenv("MLFLOW_TRACKING_URI")
    if tracking_uri:
        mlflow.set_tracking_uri(tracking_uri)
        logger.info("[NEO-Sentinel] MLflow tracking URI configured.")


def _check_mlflow_health() -> DependencyStatus:
    t0 = time.monotonic()
    fresh, _ = _mlflow_cache.get("mlflow_probe")
    if fresh:
        return DependencyStatus(healthy=True, configured=bool(os.getenv("MLFLOW_TRACKING_URI")), latency_ms=0.0)
    uri = os.getenv("MLFLOW_TRACKING_URI", "")
    if not uri:
        return DependencyStatus(healthy=False, configured=False, error_type="MissingTrackingUri")
    try:
        client = mlflow.MlflowClient()
        client.get_model_version_by_alias("asteroid-hazard-classifier", "champion")
        latency_ms = round((time.monotonic() - t0) * 1000.0, 2)
        _mlflow_cache.set("mlflow_probe", True)
        return DependencyStatus(healthy=True, configured=True, latency_ms=latency_ms)
    except Exception as exc:
        return DependencyStatus(healthy=False, configured=True, error_type=type(exc).__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("[NEO-Sentinel] Initializing API Lifespan...")
    app.state.start_time = time.monotonic()
    app.state.predictor = None
    app.state.model_load_error = None

    try:
        _bootstrap_dagshub()
        cfg = get_config()
        model_uri = cfg.get("api", {}).get("model", {}).get(
            "registry_uri", "models:/asteroid-hazard-classifier@champion"
        )
        logger.info(f"[NEO-Sentinel] Loading model from registry: {model_uri}")
        app.state.predictor = AsteroidPredictor(model_uri=model_uri)
        logger.info("[NEO-Sentinel] Champion model loaded and ready to accept traffic.")
    except Exception as exc:
        app.state.model_load_error = type(exc).__name__
        logger.critical(
            f"[NEO-Sentinel] Failed to load model at startup ({type(exc).__name__}). "
            "Container staying up in degraded state so /ready can report unavailability."
        )

    db_url = os.getenv("DATABASE_URL")
    init_db_pool(db_url)

    yield
    logger.info("[NEO-Sentinel] Shutting down API...")
    close_db_pool()


app = FastAPI(title="Asteroid Hazard Classifier", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_allowed_cors_origins(),
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.middleware("http")
async def log_requests(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
    request.state.request_id = request_id
    start_time = time.time()
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    process_time = time.time() - start_time
    _noisy = ("/queue", "/run", "/info", "/heartbeat", "/upload", "/theme.css")
    if not any(request.url.path.startswith(p) for p in _noisy):
        logger.info(
            f"[{request_id}] Request {request.method} {request.url.path} "
            f"completed in {process_time:.4f}s -> {response.status_code}"
        )
    return response


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    request_id = getattr(request.state, "request_id", uuid.uuid4().hex[:12])
    logger.error(f"[{request_id}] Unhandled exception ({type(exc).__name__}): {exc}")

    if isinstance(exc, (ModelNotLoadedError, DatabaseTelemetryError)):
        return JSONResponse(
            status_code=503,
            content={
                "error": type(exc).__name__,
                "message": "A required service dependency is temporarily unavailable.",
                "request_id": request_id,
            },
        )
    if isinstance(exc, AsteroidPipelineError):
        return JSONResponse(
            status_code=400,
            content={
                "error": type(exc).__name__,
                "message": "Prediction request could not be processed.",
                "request_id": request_id,
            },
        )
    return JSONResponse(
        status_code=500,
        content={
            "error": "InternalServerError",
            "message": "An unexpected internal error occurred.",
            "request_id": request_id,
        },
    )


app.include_router(router)
app.include_router(dashboard_router, prefix="/dashboard")


@app.get("/health", tags=["ops"])
async def health_check():
    """Zero-I/O liveness probe for load balancers."""
    return {"status": "ok", "service": "NEO-Sentinel"}


@app.get("/ready", response_model=ReadinessResponse, tags=["ops"])
def readiness_check(request: Request):
    """Readiness probe attesting the actual in-memory loaded model and telemetry DB state."""
    predictor = getattr(request.app.state, "predictor", None)
    start_time = getattr(request.app.state, "start_time", time.monotonic())
    uptime = round(max(0.0, time.monotonic() - start_time), 2)

    db_status = DependencyStatus(**check_db_health())
    model_loaded = predictor is not None and getattr(predictor, "model", None) is not None

    model_info = LoadedModelInfo(
        model_uri=getattr(predictor, "model_uri", None) if predictor else None,
        model_alias="champion",
        model_version=getattr(predictor, "model_version", None) if predictor else None,
        run_id=getattr(predictor, "run_id", None) if predictor else None,
        loaded=model_loaded,
        anomaly_detector_loaded=bool(predictor and getattr(predictor, "anomaly_detector", None) is not None),
        shap_explainer_loaded=bool(predictor and getattr(predictor, "explainer", None) is not None),
    )

    if not model_loaded:
        overall = "unavailable"
        status_code = 503
    elif not db_status.healthy or db_status.user_id_column_present is False:
        overall = "degraded"
        status_code = 200
    else:
        overall = "ready"
        status_code = 200

    payload = ReadinessResponse(
        status=overall,
        service="NEO-Sentinel",
        uptime_seconds=uptime,
        loaded_model=model_info,
        dependencies={"database": db_status},
    )
    return JSONResponse(status_code=status_code, content=payload.model_dump())


@app.get("/health/dependencies", response_model=DependencyHealthResponse, tags=["ops"])
def dependency_health():
    """Active dependency health check returning HTTP 503 when DB or MLflow is degraded."""
    db_status = DependencyStatus(**check_db_health())
    mlflow_status = _check_mlflow_health()
    all_healthy = db_status.healthy and mlflow_status.healthy
    payload = DependencyHealthResponse(
        status="healthy" if all_healthy else "degraded",
        timestamp_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),
        dependencies={"database": db_status, "mlflow": mlflow_status},
    )
    return JSONResponse(status_code=200 if all_healthy else 503, content=payload.model_dump())


@app.get("/", include_in_schema=False)
async def root():
    return RedirectResponse(url="/docs")
