import datetime
import threading
import time
from typing import Any, List

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import JSONResponse
from mlflow.tracking import MlflowClient

from asteroid_classifier.api.auth import get_current_user
from asteroid_classifier.api.schemas import (
    ChampionMetricsResponse,
    DashboardSummaryResponse,
    LeaderboardRun,
    RecentPrediction,
    TrendPoint,
)
from asteroid_classifier.core.exceptions import DatabaseTelemetryError
from asteroid_classifier.core.logging import get_logger
from asteroid_classifier.data.prediction_logger import (
    get_db_connection,
    is_user_id_column_present,
)

router = APIRouter()
logger = get_logger()

MODEL_NAME = "asteroid-hazard-classifier"
CHAMPION_ALIAS = "champion"


class _BoundedTTLCache:
    """Thread-safe bounded TTL cache for MLflow Registry/Experiment queries."""

    def __init__(self, maxsize: int = 32, ttl_seconds: float = 90.0):
        self._maxsize = maxsize
        self._ttl = ttl_seconds
        self._lock = threading.Lock()
        self._store: dict[str, tuple[float, Any]] = {}
        self._refreshing: set[str] = set()
        self._retry_at: dict[str, float] = {}

    def fetch(self, key: str, load) -> tuple[Any, bool]:
        now = time.monotonic()
        with self._lock:
            ts, value = self._store.get(key, (0, None))
            if value is not None and now - ts <= self._ttl:
                return value, False
            if key in self._refreshing or now < self._retry_at.get(key, 0):
                if value is not None and now - ts <= 900:
                    return value, True
                raise RuntimeError("MLflow refresh unavailable")
            self._refreshing.add(key)

        try:
            result = load()
        except Exception as exc:
            logger.warning(f"MLflow {key} refresh failed ({type(exc).__name__})")
            with self._lock:
                self._retry_at[key] = time.monotonic() + 15
            if value is not None and time.monotonic() - ts <= 900:
                return value, True
            raise RuntimeError("MLflow query unavailable") from None
        else:
            self.set(key, result)
            return result, False
        finally:
            with self._lock:
                self._refreshing.discard(key)

    def set(self, key: str, value: Any) -> None:
        with self._lock:
            if len(self._store) >= self._maxsize and key not in self._store:
                oldest = min(self._store, key=lambda name: self._store[name][0])
                del self._store[oldest]
            self._store[key] = (time.monotonic(), value)
            self._retry_at.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._store.clear()
            self._retry_at.clear()


_mlflow_cache = _BoundedTTLCache(maxsize=32, ttl_seconds=90.0)


def _degraded_response(error_code: str, message: str, status_code: int = 503) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        headers={"Cache-Control": "no-store"},
        content={
            "status": "degraded",
            "error": error_code,
            "message": message,
            "db_healthy": False,
        },
    )


def _fetch_champion_from_mlflow() -> ChampionMetricsResponse:
    client = MlflowClient()
    mv = client.get_model_version_by_alias(name=MODEL_NAME, alias=CHAMPION_ALIAS)
    run = client.get_run(mv.run_id)
    metrics = run.data.metrics
    params = run.data.params

    now = datetime.datetime.now(datetime.timezone.utc)
    trained_date = None
    days_since_trained = None
    if run.info.start_time:
        ts = datetime.datetime.fromtimestamp(run.info.start_time / 1000.0, tz=datetime.timezone.utc)
        trained_date = ts.isoformat()
        days_since_trained = (now - ts).days

    last_challenged_date = None
    days_since_last_challenge = None
    experiment = client.get_experiment_by_name("asteroid-hazard-classification")
    if experiment:
        recent_runs = client.search_runs(
            experiment_ids=[experiment.experiment_id],
            order_by=["start_time DESC"],
            max_results=1,
        )
        if recent_runs and recent_runs[0].info.start_time:
            recent_ts = datetime.datetime.fromtimestamp(
                recent_runs[0].info.start_time / 1000.0, tz=datetime.timezone.utc
            )
            last_challenged_date = recent_ts.isoformat()
            days_since_last_challenge = (now - recent_ts).days

    return ChampionMetricsResponse(
        version=str(mv.version),
        run_id=mv.run_id,
        recall=metrics.get("test_recall", metrics.get("recall")),
        f1=metrics.get("test_f1", metrics.get("f1")),
        roc_auc=metrics.get("test_roc_auc", metrics.get("roc_auc")),
        dvc_hash=params.get("data_dvc_hash", "—"),
        model_name=MODEL_NAME,
        run_name=run.info.run_name,
        trained_date=trained_date,
        days_since_trained=days_since_trained,
        last_challenged_date=last_challenged_date,
        days_since_last_challenge=days_since_last_challenge,
    )


def _fetch_leaderboard_from_mlflow() -> List[LeaderboardRun]:
    client = MlflowClient()
    champion_run_id = ""
    try:
        mv = client.get_model_version_by_alias(name=MODEL_NAME, alias=CHAMPION_ALIAS)
        champion_run_id = mv.run_id
    except Exception:
        pass

    experiment = client.get_experiment_by_name("asteroid-hazard-classification")
    if not experiment:
        return []

    runs = client.search_runs(
        experiment_ids=[experiment.experiment_id],
        filter_string="tags.run_type = 'child' and tags.run_environment = 'github-actions'",
        order_by=["start_time DESC"],
        max_results=20,
    )

    results = []
    for run in runs:
        m = run.data.metrics
        ts = run.info.start_time
        run_date = (
            datetime.datetime.fromtimestamp(ts / 1000.0, tz=datetime.timezone.utc).strftime(
                "%Y-%m-%d %H:%M:%S"
            )
            if ts
            else "—"
        )
        results.append(
            LeaderboardRun(
                run_id=run.info.run_id,
                display_name=run.info.run_name,
                recall=m.get("test_recall", m.get("recall")),
                precision=m.get("test_precision", m.get("precision")),
                f1=m.get("test_f1", m.get("f1")),
                roc_auc=m.get("test_roc_auc", m.get("roc_auc")),
                run_date=run_date,
                is_champion=(run.info.run_id == champion_run_id),
            )
        )
    return results


@router.get("/champion", response_model=ChampionMetricsResponse)
def get_champion_metrics(request: Request, response: Response):
    predictor = getattr(request.app.state, "predictor", None)
    loaded_run_id = getattr(predictor, "run_id", None) if predictor else None
    loaded_version = getattr(predictor, "model_version", None) if predictor else None

    try:
        cached, stale = _mlflow_cache.fetch("champion", _fetch_champion_from_mlflow)
    except RuntimeError:
        return JSONResponse(
            status_code=503,
            content={
                "status": "degraded",
                "error": "mlflow_unavailable",
                "message": "MLflow registry metrics are temporarily unavailable.",
                "loaded_run_id": loaded_run_id,
                "loaded_version": loaded_version,
            },
        )
    response.headers["X-Telemetry-Stale"] = str(stale).lower()
    resp = cached.model_copy()

    resp.loaded_run_id = loaded_run_id
    resp.loaded_version = loaded_version
    resp.serving_matches_registry = (
        (loaded_run_id, loaded_version) == (resp.run_id, resp.version)
        if not stale and loaded_run_id is not None and loaded_version is not None
        else None
    )
    return resp


@router.get("/leaderboard", response_model=List[LeaderboardRun])
def get_leaderboard(response: Response):
    try:
        results, stale = _mlflow_cache.fetch("leaderboard", _fetch_leaderboard_from_mlflow)
    except RuntimeError:
        return JSONResponse(
            status_code=503,
            content={
                "status": "degraded",
                "error": "mlflow_unavailable",
                "message": "MLflow experiment leaderboard is temporarily unavailable.",
            },
        )
    response.headers["X-Telemetry-Stale"] = str(stale).lower()
    return results


@router.get("/summary", response_model=DashboardSummaryResponse)
def get_summary(request: Request):
    """Public privacy-safe aggregate summary across all predictions."""
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        COUNT(*),
                        SUM(CASE WHEN is_hazardous = true THEN 1 ELSE 0 END),
                        SUM(CASE WHEN is_anomaly = true THEN 1 ELSE 0 END),
                        SUM(CASE WHEN is_anomaly IS NOT NULL THEN 1 ELSE 0 END)
                    FROM public.predictions
                    """
                )
                row = cur.fetchone()
    except DatabaseTelemetryError as exc:
        logger.error(f"Failed to fetch dashboard summary: {type(exc).__name__}")
        return _degraded_response(
            "telemetry_unavailable",
            "Telemetry database is currently unavailable.",
        )

    total = int(row[0] or 0) if row else 0
    hazards = int(row[1] or 0) if row else 0
    anomalies = int(row[2] or 0) if row else 0
    anomaly_total = int(row[3] or 0) if row else 0
    current_model_run_id = getattr(getattr(request.app.state, "predictor", None), "run_id", None)

    return DashboardSummaryResponse(
        total_predictions=total,
        hazard_rate=(hazards / total) if total > 0 else 0.0,
        anomaly_rate=(anomalies / anomaly_total) if anomaly_total > 0 else 0.0,
        current_model_run_id=current_model_run_id,
    )


@router.get("/recent", response_model=List[RecentPrediction])
def get_recent(
    response: Response,
    limit: int = Query(default=20, ge=1, le=50),
    current_user: dict = Depends(get_current_user),
):
    """
    Private per-user prediction history.
    Requires valid authentication and enforces `user_id = current_user['user_id']`
    server-side. Fails closed with 503 if migration 0002 (user_id column) is not
    yet applied so unattributed legacy records can never be exposed to users.
    """
    response.headers["Cache-Control"] = "private, no-store"
    user_id = current_user.get("user_id")
    if not user_id:
        return JSONResponse(status_code=401, content={"detail": "User ID missing in token."})

    try:
        with get_db_connection() as conn:
            has_uid = is_user_id_column_present(conn)
            if not has_uid:
                return _degraded_response(
                    "privacy_migration_required",
                    "Per-user prediction history requires database migration 0002.",
                )

            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        created_at,
                        absolute_magnitude_h,
                        estimated_diameter_min_km,
                        estimated_diameter_max_km,
                        relative_velocity_kmph,
                        miss_distance_km,
                        orbiting_body,
                        is_hazardous,
                        confidence,
                        is_anomaly,
                        anomaly_score,
                        model_run_id
                    FROM public.predictions
                    WHERE user_id = %s
                    ORDER BY created_at DESC
                    LIMIT %s
                    """,
                    (user_id, limit),
                )
                rows = cur.fetchall()
    except DatabaseTelemetryError as exc:
        logger.error(f"Failed to fetch recent predictions: {type(exc).__name__}")
        return _degraded_response(
            "telemetry_unavailable",
            "Telemetry database is currently unavailable.",
        )

    return [
        RecentPrediction(
            timestamp=r[0].isoformat() if r[0] else "",
            absolute_magnitude_h=r[1],
            estimated_diameter_min_km=r[2],
            estimated_diameter_max_km=r[3],
            relative_velocity_kmph=r[4],
            miss_distance_km=r[5],
            orbiting_body=r[6],
            is_hazardous=r[7],
            confidence=r[8],
            is_anomaly=r[9],
            anomaly_score=r[10],
            model_run_id=r[11],
        )
        for r in rows
    ]


@router.get("/trends", response_model=List[TrendPoint])
def get_trends(days: int = Query(default=30, ge=1, le=365)):
    """Public privacy-safe aggregate daily trend series."""
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        date_trunc('day', created_at AT TIME ZONE 'UTC') AS day,
                        COUNT(*) AS total,
                        SUM(CASE WHEN is_hazardous = true THEN 1 ELSE 0 END) AS hazardous,
                        SUM(CASE WHEN is_anomaly = true THEN 1 ELSE 0 END) AS anomalies
                    FROM public.predictions
                    WHERE created_at >= (date_trunc('day', now() AT TIME ZONE 'UTC')
                        - make_interval(days => %s - 1)) AT TIME ZONE 'UTC'
                    GROUP BY day
                    ORDER BY day ASC
                    """,
                    (days,),
                )
                rows = cur.fetchall()
    except DatabaseTelemetryError as exc:
        logger.error(f"Failed to fetch dashboard trends: {type(exc).__name__}")
        return _degraded_response(
            "telemetry_unavailable",
            "Telemetry database is currently unavailable.",
        )

    return [
        TrendPoint(
            date=r[0].strftime("%Y-%m-%d") if r[0] else "",
            total=int(r[1]) if r[1] else 0,
            hazardous=int(r[2]) if r[2] else 0,
            anomalies=int(r[3]) if r[3] else 0,
        )
        for r in rows
    ]
