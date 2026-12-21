import asyncio
import datetime
import json
import os
import re
import sys
import time
import uuid
from contextlib import asynccontextmanager, suppress
from pathlib import Path

import mlflow
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse

# Retain support for installations with both multipart namespaces.
try:
    import python_multipart.multipart

    sys.modules["multipart.multipart"] = python_multipart.multipart
except ImportError:
    pass

from asteroid_classifier.api.dashboard_routes import _mlflow_cache, router as dashboard_router  # noqa: E402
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
from asteroid_classifier.data.prediction_logger import check_db_health, close_db_pool, init_db_pool  # noqa: E402
from asteroid_classifier.models.predictor import AsteroidPredictor  # noqa: E402

logger = get_logger()
RETRY_MODEL_SECONDS = 15
RELEASE_FILE = Path(__file__).resolve().parents[3] / "docker" / "release.json"


def get_allowed_cors_origins() -> list[str]:
    raw = os.getenv("CORS_ALLOWED_ORIGINS", "")
    origins = [part.strip().rstrip("/") for part in raw.split(",")]
    origins = [origin for origin in origins if origin and "*" not in origin]
    return origins or ["http://localhost:5173", "http://127.0.0.1:5173", "http://localhost:3000"]


def _configure_mlflow() -> None:
    tracking_uri = os.getenv("MLFLOW_TRACKING_URI")
    if not tracking_uri:
        raise RuntimeError("MLflow tracking URI is missing")
    owner = os.getenv("DAGSHUB_REPO_OWNER")
    token = os.getenv("DAGSHUB_TOKEN")
    if owner and token:
        os.environ["MLFLOW_TRACKING_USERNAME"] = owner
        os.environ["MLFLOW_TRACKING_PASSWORD"] = token
    os.environ.setdefault("MLFLOW_HTTP_REQUEST_TIMEOUT", "15")
    os.environ.setdefault("MLFLOW_HTTP_REQUEST_MAX_RETRIES", "2")
    os.environ.setdefault("MLFLOW_HTTP_REQUEST_BACKOFF_FACTOR", "1")
    os.environ.setdefault("MLFLOW_ARTIFACT_UPLOAD_DOWNLOAD_TIMEOUT", "30")
    mlflow.set_tracking_uri(tracking_uri)


def _check_mlflow_health() -> DependencyStatus:
    if not os.getenv("MLFLOW_TRACKING_URI"):
        return DependencyStatus(healthy=False, configured=False, error_type="MissingTrackingUri")
    try:
        _, stale = _mlflow_cache.fetch(
            "mlflow_probe",
            lambda: mlflow.MlflowClient().get_model_version_by_alias("asteroid-hazard-classifier", "champion"),
        )
        return DependencyStatus(healthy=not stale, configured=True, error_type="StaleProbe" if stale else None)
    except RuntimeError:
        return DependencyStatus(healthy=False, configured=True, error_type="RegistryUnavailable")


def _load_predictor() -> tuple[AsteroidPredictor, str | None]:
    _configure_mlflow()
    release = json.loads(RELEASE_FILE.read_text(encoding="utf-8")) if RELEASE_FILE.exists() else {}
    if release:
        source_sha, version, run_id = (release[key] for key in ("source_sha", "model_version", "run_id"))
        if not (re.fullmatch(r"[0-9a-f]{40}", source_sha) and re.fullmatch(r"[1-9]\d*", version)
                and re.fullmatch(r"[0-9a-f]{32}", run_id)):
            raise ModelNotLoadedError("Invalid build release metadata")
        predictor = AsteroidPredictor(f"models:/asteroid-hazard-classifier/{version}")
        if (predictor.model_version, predictor.run_id) != (version, run_id):
            raise ModelNotLoadedError("Loaded model identity differs from build metadata")
        return predictor, source_sha
    uri = get_config().get("api", {}).get("model", {}).get(
        "registry_uri", "models:/asteroid-hazard-classifier@champion"
    )
    return AsteroidPredictor(model_uri=uri), None


async def _load_until_ready(app: FastAPI) -> None:
    while True:
        try:
            predictor, source_sha = await asyncio.to_thread(_load_predictor)
        except Exception as exc:
            logger.warning(f"Model load failed ({type(exc).__name__}); retrying in {RETRY_MODEL_SECONDS}s")
            await asyncio.sleep(RETRY_MODEL_SECONDS)
        else:
            app.state.release = (predictor, source_sha)
            app.state.predictor = predictor
            logger.info("Model initialized")
            return


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.start_time = time.monotonic()
    app.state.predictor = None
    app.state.release = None
    _mlflow_cache.clear()
    init_db_pool(os.getenv("DATABASE_URL"))
    loader = asyncio.create_task(_load_until_ready(app))
    try:
        yield
    finally:
        loader.cancel()
        with suppress(asyncio.CancelledError):
            await loader
        close_db_pool()


app = FastAPI(title="Asteroid Hazard Classifier", lifespan=lifespan)


@app.middleware("http")
async def log_requests(request: Request, call_next):
    request_id = uuid.uuid4().hex[:12]
    started = time.monotonic()
    try:
        response = await call_next(request)
    except Exception as exc:
        response = _sanitized_error(request_id, exc)
    response.headers["X-Request-ID"] = request_id
    route = getattr(request.scope.get("route"), "path", "<unmatched>")
    if route in {
        "/predict",
        "/explain",
        "/dashboard/recent",
        "/dashboard/my/summary",
        "/dashboard/my/trends",
        "/ready",
        "/health/dependencies",
    }:
        response.headers.setdefault("Cache-Control", "no-store")
    logger.info(f"[{request_id}] {route} {time.monotonic() - started:.4f}s -> {response.status_code}")
    return response


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    detail = [{key: error[key] for key in ("loc", "msg", "type")} for error in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": detail})


def _sanitized_error(request_id: str, exc: Exception) -> JSONResponse:
    logger.error(f"[{request_id}] Request failed ({type(exc).__name__})")
    if isinstance(exc, (ModelNotLoadedError, DatabaseTelemetryError)):
        code, message = 503, "A required service dependency is temporarily unavailable."
    elif isinstance(exc, AsteroidPipelineError):
        code, message = 400, "Prediction request could not be processed."
    else:
        code, message = 500, "An unexpected internal error occurred."
    error = type(exc).__name__ if code != 500 else "InternalServerError"
    return JSONResponse(status_code=code, content={"error": error, "message": message, "request_id": request_id})


app.add_middleware(
    CORSMiddleware,
    allow_origins=get_allowed_cors_origins(),
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
    expose_headers=["X-Request-ID", "X-Telemetry-Stale", "X-Telemetry-Updated-At"],
)

app.include_router(router)
app.include_router(dashboard_router, prefix="/dashboard")


@app.get("/health", tags=["ops"])
async def health_check():
    return {"status": "ok", "service": "NEO-Sentinel"}


@app.get("/ready", response_model=ReadinessResponse, tags=["ops"])
def readiness_check(request: Request):
    release = getattr(request.app.state, "release", None)
    predictor, source_sha = release or (getattr(request.app.state, "predictor", None), None)
    start_time = getattr(request.app.state, "start_time", time.monotonic())
    db_status = DependencyStatus(**check_db_health())
    model_loaded = predictor is not None and getattr(predictor, "model", None) is not None
    version = getattr(predictor, "model_version", None)
    model_info = LoadedModelInfo(
        model_uri=f"models:/asteroid-hazard-classifier/{version}" if version else None,
        model_version=version,
        run_id=getattr(predictor, "run_id", None),
        loaded=model_loaded,
        anomaly_detector_loaded=getattr(predictor, "anomaly_detector", None) is not None,
        shap_explainer_loaded=getattr(predictor, "explainer", None) is not None,
    )
    if not model_loaded:
        overall, status_code = "unavailable", 503
    elif not (
        db_status.healthy and db_status.user_id_column_present is True and model_info.shap_explainer_loaded
    ):
        overall, status_code = "degraded", 200
    else:
        overall, status_code = "ready", 200
    payload = ReadinessResponse(
        status=overall,
        source_sha=source_sha,
        uptime_seconds=round(max(0.0, time.monotonic() - start_time), 2),
        loaded_model=model_info,
        dependencies={"database": db_status},
    )
    return JSONResponse(status_code=status_code, content=payload.model_dump())


@app.get("/health/dependencies", response_model=DependencyHealthResponse, tags=["ops"])
def dependency_health():
    db_status = DependencyStatus(**check_db_health())
    mlflow_status = _check_mlflow_health()
    all_healthy = db_status.healthy and db_status.user_id_column_present is True and mlflow_status.healthy
    payload = DependencyHealthResponse(
        status="healthy" if all_healthy else "degraded",
        timestamp_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),
        dependencies={"database": db_status, "mlflow": mlflow_status},
    )
    return JSONResponse(status_code=200 if all_healthy else 503, content=payload.model_dump())


@app.get("/", include_in_schema=False)
async def root():
    return RedirectResponse(url="/docs")
