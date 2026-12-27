import datetime
import threading
import time
from typing import Any, List

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import JSONResponse
from mlflow.tracking import MlflowClient

from asteroid_classifier.api.auth import (
    get_current_user,
    is_platform_dashboard_auth_required,
    require_platform_dashboard_user,
)
from asteroid_classifier.api.schemas import (
    ChampionMetricsResponse,
    DashboardSummaryResponse,
    LeaderboardRun,
    PersonalSummaryResponse,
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

    def __init__(
        self,
        maxsize: int = 32,
        ttl_seconds: float = 300.0,
        max_stale_seconds: float = 3600.0,
        min_refresh_interval: float = 15.0,
    ):
        self._maxsize = maxsize
        self._ttl = ttl_seconds
        self._max_stale = max_stale_seconds
        self._min_refresh_interval = min_refresh_interval
        self._lock = threading.Lock()
        self._store: dict[str, tuple[float, str, Any]] = {}
        self._refreshing: set[str] = set()
        self._retry_at: dict[str, float] = {}

    def fetch(self, key: str, load, force_refresh: bool = False) -> tuple[Any, bool]:
        value, stale, _ = self.fetch_with_meta(key, load, force_refresh=force_refresh)
        return value, stale

    def fetch_with_meta(self, key: str, load, force_refresh: bool = False) -> tuple[Any, bool, str]:
        now = time.monotonic()
        with self._lock:
            entry = self._store.get(key)
            ts, updated_at, value = entry if entry is not None else (0.0, "", None)
            if value is not None:
                age = now - ts
                if not force_refresh and age <= self._ttl:
                    return value, False, updated_at
                if force_refresh and age < self._min_refresh_interval:
                    return value, False, updated_at
            if key in self._refreshing or (not force_refresh and now < self._retry_at.get(key, 0.0)):
                if value is not None and now - ts <= self._max_stale:
                    return value, True, updated_at
                raise RuntimeError("MLflow refresh unavailable")
            self._refreshing.add(key)

        try:
            result = load()
        except Exception as exc:
            logger.warning(f"MLflow {key} refresh failed ({type(exc).__name__})")
            with self._lock:
                self._retry_at[key] = time.monotonic() + self._min_refresh_interval
            if value is not None and time.monotonic() - ts <= self._max_stale:
                return value, True, updated_at
            raise RuntimeError("MLflow query unavailable") from None
        else:
            updated = self.set(key, result)
            return result, False, updated
        finally:
            with self._lock:
                self._refreshing.discard(key)

    def set(self, key: str, value: Any) -> str:
        updated_at = datetime.datetime.now(datetime.timezone.utc).isoformat()
        with self._lock:
            if len(self._store) >= self._maxsize and key not in self._store:
                oldest = min(self._store, key=lambda name: self._store[name][0])
                del self._store[oldest]
            self._store[key] = (time.monotonic(), updated_at, value)
            self._retry_at.pop(key, None)
        return updated_at

    def clear(self) -> None:
        global _cached_experiment_id
        with self._lock:
            self._store.clear()
            self._retry_at.clear()
        with _metadata_lock:
            _cached_experiment_id = None


_mlflow_cache = _BoundedTTLCache(maxsize=32, ttl_seconds=300.0, max_stale_seconds=3600.0, min_refresh_interval=15.0)
_metadata_lock = threading.Lock()
_cached_experiment_id: str | None = None


def _resolve_experiment_id(client: MlflowClient) -> str | None:
    global _cached_experiment_id
    with _metadata_lock:
        if _cached_experiment_id:
            return _cached_experiment_id
    experiment = client.get_experiment_by_name("asteroid-hazard-classification")
    if experiment:
        with _metadata_lock:
            _cached_experiment_id = experiment.experiment_id
        return experiment.experiment_id
    return None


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
    experiment_id = _resolve_experiment_id(client)
    if experiment_id:
        recent_runs = client.search_runs(
            experiment_ids=[experiment_id],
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
        # Reuse cached champion run_id if already fresh in _mlflow_cache to save a DagsHub call
        with _mlflow_cache._lock:
            champ_entry = _mlflow_cache._store.get("champion")
        if champ_entry is not None and (time.monotonic() - champ_entry[0]) <= _mlflow_cache._ttl:
            champion_run_id = getattr(champ_entry[2], "run_id", "") or ""
        else:
            mv = client.get_model_version_by_alias(name=MODEL_NAME, alias=CHAMPION_ALIAS)
            champion_run_id = mv.run_id
    except Exception:
        pass

    experiment_id = _resolve_experiment_id(client)
    if not experiment_id:
        return []

    runs = client.search_runs(
        experiment_ids=[experiment_id],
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
def get_champion_metrics(
    request: Request,
    response: Response,
    refresh: bool = Query(default=False, description="Request a bounded upstream refresh"),
    _current_user: dict | None = Depends(require_platform_dashboard_user),
):
    if is_platform_dashboard_auth_required():
        response.headers["Cache-Control"] = "private, no-store"
    predictor = getattr(request.app.state, "predictor", None)
    loaded_run_id = getattr(predictor, "run_id", None) if predictor else None
    loaded_version = getattr(predictor, "model_version", None) if predictor else None

    try:
        cached, stale, updated_at = _mlflow_cache.fetch_with_meta(
            "champion", _fetch_champion_from_mlflow, force_refresh=refresh
        )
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
    response.headers["X-Telemetry-Updated-At"] = updated_at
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
def get_leaderboard(
    response: Response,
    refresh: bool = Query(default=False, description="Request a bounded upstream refresh"),
    _current_user: dict | None = Depends(require_platform_dashboard_user),
):
    if is_platform_dashboard_auth_required():
        response.headers["Cache-Control"] = "private, no-store"
    try:
        results, stale, updated_at = _mlflow_cache.fetch_with_meta(
            "leaderboard", _fetch_leaderboard_from_mlflow, force_refresh=refresh
        )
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
    response.headers["X-Telemetry-Updated-At"] = updated_at
    return results


@router.get("/summary", response_model=DashboardSummaryResponse)
def get_summary(
    request: Request,
    response: Response,
    _current_user: dict | None = Depends(require_platform_dashboard_user),
):
    """Aggregate summary across all predictions (authenticated by default)."""
    if is_platform_dashboard_auth_required():
        response.headers["Cache-Control"] = "private, no-store"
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
def get_trends(
    response: Response,
    days: int = Query(default=30, ge=1, le=365),
    _current_user: dict | None = Depends(require_platform_dashboard_user),
):
    """Aggregate daily trend series (authenticated by default)."""
    if is_platform_dashboard_auth_required():
        response.headers["Cache-Control"] = "private, no-store"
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


@router.get("/my/summary", response_model=PersonalSummaryResponse)
def get_personal_summary(
    request: Request,
    response: Response,
    current_user: dict = Depends(get_current_user),
):
    """Ownership-scoped aggregate summary for the authenticated user's own predictions."""
    response.headers["Cache-Control"] = "private, no-store"
    user_id = current_user.get("user_id")
    if not user_id:
        return JSONResponse(status_code=401, content={"detail": "User ID missing in token."})

    try:
        with get_db_connection() as conn:
            if not is_user_id_column_present(conn):
                return _degraded_response(
                    "privacy_migration_required",
                    "Per-user prediction analytics require database migration 0002.",
                )
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        COUNT(*),
                        SUM(CASE WHEN is_hazardous = true THEN 1 ELSE 0 END),
                        SUM(CASE WHEN is_anomaly = true THEN 1 ELSE 0 END),
                        SUM(CASE WHEN is_anomaly IS NOT NULL THEN 1 ELSE 0 END),
                        MAX(created_at)
                    FROM public.predictions
                    WHERE user_id = %s
                    """,
                    (user_id,),
                )
                row = cur.fetchone()
    except DatabaseTelemetryError as exc:
        logger.error(f"Failed to fetch personal summary: {type(exc).__name__}")
        return _degraded_response(
            "telemetry_unavailable",
            "Telemetry database is currently unavailable.",
        )

    total = int(row[0] or 0) if row else 0
    hazards = int(row[1] or 0) if row else 0
    anomalies = int(row[2] or 0) if row else 0
    anomaly_total = int(row[3] or 0) if row else 0
    last_prediction_at = row[4].isoformat() if (row and row[4]) else None
    current_model_run_id = getattr(getattr(request.app.state, "predictor", None), "run_id", None)

    return PersonalSummaryResponse(
        total_predictions=total,
        predicted_pha_count=hazards,
        hazard_rate=(hazards / total) if total > 0 else 0.0,
        anomaly_count=anomalies,
        anomaly_rate=(anomalies / anomaly_total) if anomaly_total > 0 else 0.0,
        last_prediction_at=last_prediction_at,
        current_model_run_id=current_model_run_id,
    )


@router.get("/my/trends", response_model=List[TrendPoint])
def get_personal_trends(
    response: Response,
    days: int = Query(default=30, ge=1, le=365),
    current_user: dict = Depends(get_current_user),
):
    """Ownership-scoped daily prediction trend series for the authenticated user."""
    response.headers["Cache-Control"] = "private, no-store"
    user_id = current_user.get("user_id")
    if not user_id:
        return JSONResponse(status_code=401, content={"detail": "User ID missing in token."})

    try:
        with get_db_connection() as conn:
            if not is_user_id_column_present(conn):
                return _degraded_response(
                    "privacy_migration_required",
                    "Per-user prediction trends require database migration 0002.",
                )
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        date_trunc('day', created_at AT TIME ZONE 'UTC') AS day,
                        COUNT(*) AS total,
                        SUM(CASE WHEN is_hazardous = true THEN 1 ELSE 0 END) AS hazardous,
                        SUM(CASE WHEN is_anomaly = true THEN 1 ELSE 0 END) AS anomalies
                    FROM public.predictions
                    WHERE user_id = %s
                      AND created_at >= (date_trunc('day', now() AT TIME ZONE 'UTC')
                        - make_interval(days => %s - 1)) AT TIME ZONE 'UTC'
                    GROUP BY day
                    ORDER BY day ASC
                    """,
                    (user_id, days),
                )
                rows = cur.fetchall()
    except DatabaseTelemetryError as exc:
        logger.error(f"Failed to fetch personal trends: {type(exc).__name__}")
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
