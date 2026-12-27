from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import datetime
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
import numpy as np
import pytest

from asteroid_classifier.api.auth import (
    CONTACT_RATE_LIMIT_STATE,
    RATE_LIMIT_STATE,
    get_current_user,
    get_optional_user,
)
from asteroid_classifier.api.dashboard_routes import _mlflow_cache
from asteroid_classifier.api.main import app, get_allowed_cors_origins
from asteroid_classifier.core.exceptions import DatabaseTelemetryError
from asteroid_classifier.models.predictor import AsteroidPredictor, PredictionResult


DUMMY_FEATURES = {
    "absolute_magnitude_h": 20.5,
    "estimated_diameter_min_km": 0.25,
    "estimated_diameter_max_km": 0.56,
    "relative_velocity_kmph": 38000.0,
    "miss_distance_km": 3200000.0,
    "orbiting_body": "Earth",
}


class _InMemoryPredDB:
    """Thread-safe simulated predictions table including legacy unattributed rows."""

    def __init__(self, has_user_id: bool = True):
        self.has_user_id = has_user_id
        self.rows = [
            {
                "created_at": datetime.datetime(2026, 9, 25, 12, 0, tzinfo=datetime.timezone.utc),
                "absolute_magnitude_h": 21.0,
                "estimated_diameter_min_km": 0.2,
                "estimated_diameter_max_km": 0.4,
                "relative_velocity_kmph": 30000.0,
                "miss_distance_km": 2000000.0,
                "orbiting_body": "Earth",
                "is_hazardous": True,
                "confidence": 0.91,
                "is_anomaly": False,
                "anomaly_score": 0.12,
                "model_run_id": "run_legacy",
                "user_id": None,  # Legacy unattributed row: MUST NOT be leaked to any user
            },
            {
                "created_at": datetime.datetime(2026, 12, 20, 10, 0, tzinfo=datetime.timezone.utc),
                "absolute_magnitude_h": 24.5,
                "estimated_diameter_min_km": 0.03,
                "estimated_diameter_max_km": 0.07,
                "relative_velocity_kmph": 19000.0,
                "miss_distance_km": 9000000.0,
                "orbiting_body": "Earth",
                "is_hazardous": False,
                "confidence": 0.97,
                "is_anomaly": False,
                "anomaly_score": 0.20,
                "model_run_id": "run_v18",
                "user_id": "user-a",
            },
            {
                "created_at": datetime.datetime(2026, 12, 20, 11, 0, tzinfo=datetime.timezone.utc),
                "absolute_magnitude_h": 18.2,
                "estimated_diameter_min_km": 0.6,
                "estimated_diameter_max_km": 1.3,
                "relative_velocity_kmph": 64000.0,
                "miss_distance_km": 1200000.0,
                "orbiting_body": "Earth",
                "is_hazardous": True,
                "confidence": 0.89,
                "is_anomaly": True,
                "anomaly_score": -0.05,
                "model_run_id": "run_v18",
                "user_id": "user-b",
            },
        ]


@pytest.fixture(autouse=True)
def reset_globals():
    RATE_LIMIT_STATE.clear()
    CONTACT_RATE_LIMIT_STATE.clear()
    _mlflow_cache.clear()
    app.dependency_overrides.clear()
    app.state.release = None
    app.state.start_time = 0.0
    yield
    app.dependency_overrides.clear()
    _mlflow_cache.clear()


def _make_fake_predictor():
    pred = MagicMock()
    pred.model = MagicMock()
    pred.model_uri = "models:/asteroid-hazard-classifier@champion"
    pred.model_version = "18"
    pred.run_id = "run_v18"
    pred.anomaly_detector = MagicMock()
    pred.explainer = MagicMock()
    pred.predict.return_value = PredictionResult(
        is_hazardous=False, confidence=0.84, is_anomaly=False, anomaly_score=0.14
    )
    pred.predict_and_explain.return_value = PredictionResult(
        is_hazardous=False,
        confidence=0.84,
        is_anomaly=False,
        anomaly_score=0.14,
        base_value=-0.31,
        output_space="log_odds",
        explanations=[
            {
                "feature_name": "num__absolute_magnitude_h",
                "feature_value": 20.5,
                "shap_contribution": -0.52,
            }
        ],
    )
    return pred


def test_liveness_readiness_and_degraded_dependencies():
    app.state.predictor = _make_fake_predictor()
    client = TestClient(app)

    r_live = client.get("/health")
    assert r_live.status_code == 200
    assert r_live.json() == {"status": "ok", "service": "NEO-Sentinel"}

    from asteroid_classifier.api.schemas import DependencyStatus

    with patch(
        "asteroid_classifier.api.main.check_db_health",
        return_value={"healthy": False, "configured": True, "latency_ms": None, "error_type": "OperationalError", "user_id_column_present": None},
    ), patch(
        "asteroid_classifier.api.main._check_mlflow_health",
        return_value=DependencyStatus(healthy=True, configured=True, latency_ms=12.0),
    ):
        r_ready = client.get("/ready")
        assert r_ready.status_code == 200
        body = r_ready.json()
        assert body["status"] == "degraded"
        assert body["loaded_model"]["model_version"] == "18"
        assert body["loaded_model"]["run_id"] == "run_v18"

        r_dep = client.get("/health/dependencies")
        assert r_dep.status_code == 503
        assert r_dep.json()["status"] == "degraded"

    # When predictor failed to load -> /ready returns 503 unavailable while /health stays 200
    app.state.predictor = None
    with patch(
        "asteroid_classifier.api.main.check_db_health",
        return_value={"healthy": True, "configured": True, "latency_ms": 2.0, "error_type": None, "user_id_column_present": True},
    ):
        assert client.get("/health").status_code == 200
        assert client.get("/ready").status_code == 503


def test_dashboard_summary_trends_never_mask_db_outage_as_zero():
    app.state.predictor = _make_fake_predictor()
    app.dependency_overrides[get_current_user] = lambda: {"user_id": "user-a"}
    client = TestClient(app)

    @contextmanager
    def failing_conn():
        raise DatabaseTelemetryError("db down")
        yield

    with patch("asteroid_classifier.api.dashboard_routes.get_db_connection", failing_conn):
        for ep in ("/dashboard/summary", "/dashboard/trends"):
            resp = client.get(ep)
            assert resp.status_code == 503
            data = resp.json()
            assert data["status"] == "degraded"
            assert data["db_healthy"] is False


def test_platform_dashboard_endpoints_require_auth_by_default_and_support_temp_compat(monkeypatch):
    app.state.predictor = _make_fake_predictor()
    client = TestClient(app)

    # Default (fail-closed): all shared platform dashboard endpoints require auth
    monkeypatch.delenv("REQUIRE_AUTH_FOR_PLATFORM_DASHBOARD", raising=False)
    for ep in ("/dashboard/summary", "/dashboard/trends", "/dashboard/champion", "/dashboard/leaderboard"):
        assert client.get(ep).status_code == 401

    # Operational health endpoints remain independently accessible without auth
    assert client.get("/health").status_code == 200

    # Temporary compatibility mode allows unauthenticated platform endpoints while keeping personal endpoints locked
    monkeypatch.setenv("REQUIRE_AUTH_FOR_PLATFORM_DASHBOARD", "false")
    assert client.get("/dashboard/my/summary").status_code == 401
    assert client.get("/dashboard/my/trends").status_code == 401
    assert client.get("/dashboard/recent").status_code == 401

    @contextmanager
    def fake_summary_conn():
        conn = MagicMock()
        cur = MagicMock()
        cur.fetchone.return_value = (12, 3, 2, 12)
        conn.cursor.return_value.__enter__.return_value = cur
        yield conn

    with patch("asteroid_classifier.api.dashboard_routes.get_db_connection", fake_summary_conn):
        r_compat = client.get("/dashboard/summary")
        assert r_compat.status_code == 200
        assert r_compat.json()["total_predictions"] == 12


def test_cross_user_isolation_and_legacy_row_protection():
    db = _InMemoryPredDB(has_user_id=True)
    app.state.predictor = _make_fake_predictor()
    client = TestClient(app)

    # 1. Unauthenticated caller must receive 401/403
    assert client.get("/dashboard/recent").status_code in (401, 403)

    @contextmanager
    def fake_conn():
        conn = MagicMock()
        cur = MagicMock()

        def exec_sql(sql, params=None):
            s = " ".join(sql.split())
            if "WHERE user_id = %s" in s:
                uid, lim = params
                matched = [r for r in db.rows if r["user_id"] == uid][:lim]
                cur.fetchall.return_value = [
                    (
                        r["created_at"],
                        r["absolute_magnitude_h"],
                        r["estimated_diameter_min_km"],
                        r["estimated_diameter_max_km"],
                        r["relative_velocity_kmph"],
                        r["miss_distance_km"],
                        r["orbiting_body"],
                        r["is_hazardous"],
                        r["confidence"],
                        r["is_anomaly"],
                        r["anomaly_score"],
                        r["model_run_id"],
                    )
                    for r in matched
                ]
            elif "FROM public.predictions" in s and "COUNT(*)" in s:
                cur.fetchone.return_value = (len(db.rows), 2, 1, len(db.rows), "run_v18")

        cur.execute.side_effect = exec_sql
        conn.cursor.return_value.__enter__.return_value = cur
        yield conn

    with patch("asteroid_classifier.api.dashboard_routes.get_db_connection", fake_conn), patch(
        "asteroid_classifier.api.dashboard_routes.is_user_id_column_present",
        side_effect=lambda conn: db.has_user_id,
    ):
        # User A sees ONLY User A's row (never User B's or legacy NULL row)
        app.dependency_overrides[get_current_user] = lambda: {"user_id": "user-a"}
        r_a = client.get("/dashboard/recent")
        assert r_a.status_code == 200
        rows_a = r_a.json()
        assert len(rows_a) == 1
        assert rows_a[0]["absolute_magnitude_h"] == 24.5

        # User B sees ONLY User B's row
        app.dependency_overrides[get_current_user] = lambda: {"user_id": "user-b"}
        r_b = client.get("/dashboard/recent")
        assert r_b.status_code == 200
        rows_b = r_b.json()
        assert len(rows_b) == 1
        assert rows_b[0]["absolute_magnitude_h"] == 18.2

        # Public summary remains aggregate-only and includes all 3 rows safely
        r_sum = client.get("/dashboard/summary")
        assert r_sum.status_code == 200
        assert r_sum.json()["total_predictions"] == 3
        assert "user-a" not in r_sum.text

        # Migration 0002 missing -> fail closed (503) rather than exposing legacy rows
        db.has_user_id = False
        r_closed = client.get("/dashboard/recent")
        assert r_closed.status_code == 503
        assert r_closed.json()["error"] == "privacy_migration_required"


def test_consolidated_predict_and_explain_single_inference_plus_concurrency():
    # Test real AsteroidPredictor thread safety + raw feature_value extraction
    pred = AsteroidPredictor.__new__(AsteroidPredictor)
    pred.logger = MagicMock()
    pred.model_uri = "models:/test@champion"
    pred.run_id = "run_test"
    pred.model_version = "18"
    pred.anomaly_detector = None
    pred.output_space = "log_odds"
    import threading

    pred._inference_lock = threading.Lock()

    pre = MagicMock()
    pre.transform.return_value = np.array([[-1.5, -0.4, -0.3, 0.2, 0.1, 1.0]])
    pre.get_feature_names_out.return_value = [
        "num__absolute_magnitude_h",
        "num__estimated_diameter_min_km",
        "num__estimated_diameter_max_km",
        "num__relative_velocity_kmph",
        "num__miss_distance_km",
        "cat__orbiting_body_Earth",
    ]
    pipeline = MagicMock()
    pipeline.named_steps = {"preprocessor": pre, "classifier": MagicMock()}
    pipeline.predict_proba.return_value = np.array([[0.82, 0.18]])
    model = MagicMock()
    model.predict.return_value = np.array([0])
    model._model_impl = MagicMock(sklearn_model=pipeline)
    pred.model = model

    explainer = MagicMock()
    explainer.expected_value = np.array([-0.5])
    explainer.shap_values.return_value = np.array([[-0.9, -0.1, -0.1, 0.05, 0.02, 0.0]])
    pred.explainer = explainer

    app.state.predictor = pred
    app.dependency_overrides[get_current_user] = lambda: {"user_id": "conc-user"}

    client = TestClient(app)
    with patch("asteroid_classifier.api.routes.log_prediction", return_value=True):
        # Test single call with include_explanation=true
        resp = client.post("/predict?include_explanation=true", json=DUMMY_FEATURES)
        assert resp.status_code == 200
        body = resp.json()
        assert body["model_version"] == "18"
        assert body["output_space"] == "log_odds"
        assert body["base_value"] == -0.5
        assert body["pha_probability"] == pytest.approx(0.18)
        assert body["confidence"] == pytest.approx(0.82)
        by_name = {x["feature_name"]: x["feature_value"] for x in body["explanations"]}
        # Raw feature values must be returned, NOT scaled Z-scores (-1.5)
        assert by_name["num__absolute_magnitude_h"] == DUMMY_FEATURES["absolute_magnitude_h"]
        assert by_name["cat__orbiting_body_Earth"] == 1.0

        # Concurrent execution safety (5 workers hitting /predict + /health simultaneously)
        RATE_LIMIT_STATE.clear()
        with ThreadPoolExecutor(max_workers=5) as ex:
            futs = [ex.submit(client.post, "/predict?include_explanation=true", json=DUMMY_FEATURES) for _ in range(5)]
            results = [f.result() for f in futs]
        assert all(r.status_code == 200 for r in results)


def test_contact_html_escaping(monkeypatch):
    monkeypatch.setenv("RESEND_API_KEY", "fake_resend")
    monkeypatch.setenv("CONTACT_DESTINATION_EMAIL", "owner@example.com")
    app.dependency_overrides[get_optional_user] = lambda: None
    client = TestClient(app)

    sent_payloads = []
    with patch("asteroid_classifier.api.routes.resend.Emails.send", side_effect=lambda p: sent_payloads.append(p)):
        resp = client.post(
            "/contact",
            json={
                "name": "<script>alert(1)</script>",
                "email": "attacker@example.com",
                "subject": "<b>XSS</b>",
                "message": '<img src=x onerror="steal()">',
            },
        )
    assert resp.status_code == 200
    assert len(sent_payloads) == 1
    html_body = sent_payloads[0]["html"]
    assert "<script>" not in html_body
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_body
    assert "&lt;img src=x onerror=&quot;steal()&quot;&gt;" in html_body


def test_bounded_mlflow_cache_and_degraded_503():
    app.dependency_overrides[get_current_user] = lambda: {"user_id": "user-a"}
    client = TestClient(app)
    app.state.predictor = _make_fake_predictor()

    with patch("asteroid_classifier.api.dashboard_routes.MlflowClient") as mock_cls:
        inst = mock_cls.return_value
        mv = MagicMock(version="18", run_id="run_v18")
        inst.get_model_version_by_alias.return_value = mv
        inst.get_run.return_value = MagicMock(
            info=MagicMock(run_name="RF-v18", start_time=1700000000000),
            data=MagicMock(metrics={"test_recall": 1.0, "test_f1": 1.0, "test_roc_auc": 1.0}, params={"data_dvc_hash": "abc"}),
        )
        inst.get_experiment_by_name.return_value = None

        r1 = client.get("/dashboard/champion")
        r2 = client.get("/dashboard/champion")
        assert r1.status_code == 200 and r2.status_code == 200
        # Second call served from cache without hitting MlflowClient again
        assert inst.get_model_version_by_alias.call_count == 1

    # Fresh uncached failure -> 503 degraded (not fake empty 200)
    _mlflow_cache.clear()
    with patch("asteroid_classifier.api.dashboard_routes.MlflowClient", side_effect=RuntimeError("dagshub down")):
        r_fail = client.get("/dashboard/champion")
        assert r_fail.status_code == 503
        assert r_fail.json()["error"] == "mlflow_unavailable"


def test_cors_allowlist_parser(monkeypatch):
    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", "https://neo.vercel.app, *, http://localhost:5173/")
    origins = get_allowed_cors_origins()
    assert origins == ["https://neo.vercel.app", "http://localhost:5173"]
    assert "*" not in origins


def test_personal_summary_and_trends_ownership_isolation():
    db = _InMemoryPredDB(has_user_id=True)
    app.state.predictor = _make_fake_predictor()
    client = TestClient(app)

    # Unauthenticated requests rejected
    assert client.get("/dashboard/my/summary").status_code in (401, 403)
    assert client.get("/dashboard/my/trends?days=30").status_code in (401, 403)

    @contextmanager
    def fake_conn():
        conn = MagicMock()
        cur = MagicMock()

        def exec_sql(sql, params=None):
            s = " ".join(sql.split())
            if "MAX(created_at)" in s and "WHERE user_id = %s" in s:
                (uid,) = params
                matched = [r for r in db.rows if r["user_id"] == uid]
                total = len(matched)
                hazards = sum(1 for r in matched if r["is_hazardous"])
                anoms = sum(1 for r in matched if r["is_anomaly"])
                anom_total = sum(1 for r in matched if r["is_anomaly"] is not None)
                last_ts = max((r["created_at"] for r in matched), default=None)
                cur.fetchone.return_value = (total, hazards, anoms, anom_total, last_ts)
            elif "date_trunc('day'" in s and "WHERE user_id = %s" in s:
                uid, _days = params
                matched = [r for r in db.rows if r["user_id"] == uid]
                by_day = {}
                for r in matched:
                    day = r["created_at"].replace(hour=0, minute=0, second=0, microsecond=0)
                    bucket = by_day.setdefault(day, [0, 0, 0])
                    bucket[0] += 1
                    bucket[1] += int(bool(r["is_hazardous"]))
                    bucket[2] += int(bool(r["is_anomaly"]))
                cur.fetchall.return_value = [
                    (day, counts[0], counts[1], counts[2])
                    for day, counts in sorted(by_day.items())
                ]

        cur.execute.side_effect = exec_sql
        conn.cursor.return_value.__enter__.return_value = cur
        yield conn

    with patch("asteroid_classifier.api.dashboard_routes.get_db_connection", fake_conn), patch(
        "asteroid_classifier.api.dashboard_routes.is_user_id_column_present",
        side_effect=lambda conn: db.has_user_id,
    ):
        # User A gets only User A's 1 non-PHA, non-anomaly prediction (never User B or legacy NULL)
        app.dependency_overrides[get_current_user] = lambda: {"user_id": "user-a"}
        s_a = client.get("/dashboard/my/summary")
        assert s_a.status_code == 200
        assert "private" in s_a.headers.get("cache-control", "")
        body_a = s_a.json()
        assert body_a["total_predictions"] == 1
        assert body_a["predicted_pha_count"] == 0
        assert body_a["hazard_rate"] == 0.0
        assert body_a["anomaly_count"] == 0

        t_a = client.get("/dashboard/my/trends?days=30")
        assert t_a.status_code == 200
        assert t_a.json() == [{"date": "2026-12-20", "total": 1, "hazardous": 0, "anomalies": 0}]

        # User B gets only User B's 1 PHA, anomaly prediction
        app.dependency_overrides[get_current_user] = lambda: {"user_id": "user-b"}
        s_b = client.get("/dashboard/my/summary")
        assert s_b.status_code == 200
        body_b = s_b.json()
        assert body_b["total_predictions"] == 1
        assert body_b["predicted_pha_count"] == 1
        assert body_b["hazard_rate"] == 1.0
        assert body_b["anomaly_count"] == 1

        # New user C with zero predictions gets valid empty personal analytics (NOT legacy rows)
        app.dependency_overrides[get_current_user] = lambda: {"user_id": "user-c"}
        s_c = client.get("/dashboard/my/summary")
        assert s_c.status_code == 200
        assert s_c.json()["total_predictions"] == 0
        assert client.get("/dashboard/my/trends?days=7").json() == []

        # Missing migration 0002 -> fail closed 503
        db.has_user_id = False
        assert client.get("/dashboard/my/summary").status_code == 503
        assert client.get("/dashboard/my/trends?days=30").status_code == 503


def test_mlflow_cache_updated_at_stale_fallback_and_bounded_refresh():
    app.dependency_overrides[get_current_user] = lambda: {"user_id": "user-a"}
    client = TestClient(app)
    app.state.predictor = _make_fake_predictor()

    with patch("asteroid_classifier.api.dashboard_routes.MlflowClient") as mock_cls:
        inst = mock_cls.return_value
        mv = MagicMock(version="18", run_id="run_v18")
        inst.get_model_version_by_alias.return_value = mv
        inst.get_run.return_value = MagicMock(
            info=MagicMock(run_name="RF-v18", start_time=1700000000000),
            data=MagicMock(metrics={"test_recall": 1.0, "test_f1": 1.0, "test_roc_auc": 1.0}, params={"data_dvc_hash": "abc"}),
        )
        inst.get_experiment_by_name.return_value = None

        r1 = client.get("/dashboard/champion")
        assert r1.status_code == 200
        assert r1.headers.get("x-telemetry-stale") == "false"
        assert r1.headers.get("x-telemetry-updated-at")

        # Rapid ?refresh=true within cooldown must NOT hammer MLflow
        r2 = client.get("/dashboard/champion?refresh=true")
        assert r2.status_code == 200
        assert inst.get_model_version_by_alias.call_count == 1

    # Age cache beyond TTL and simulate upstream failure -> returns stale cached value with header
    with _mlflow_cache._lock:
        ts, updated_at, val = _mlflow_cache._store["champion"]
        _mlflow_cache._store["champion"] = (ts - 400.0, updated_at, val)

    with patch("asteroid_classifier.api.dashboard_routes.MlflowClient", side_effect=RuntimeError("dagshub timeout")):
        r_stale = client.get("/dashboard/champion")
        assert r_stale.status_code == 200
        assert r_stale.headers.get("x-telemetry-stale") == "true"
        assert r_stale.headers.get("x-telemetry-updated-at") == updated_at
        assert r_stale.json()["serving_matches_registry"] is None


def test_rf_shap_probability_additivity():
    """Verify RandomForest probability-space SHAP contributions reconstruct exact P(PHA)."""
    from sklearn.compose import ColumnTransformer
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import OneHotEncoder, StandardScaler
    import shap
    import threading

    rng = np.random.default_rng(42)
    X_rows = []
    y = []
    for i in range(40):
        is_pha = int(i % 4 == 0)
        X_rows.append(
            {
                "absolute_magnitude_h": 19.0 + rng.normal(0, 0.5) if is_pha else 24.0 + rng.normal(0, 0.5),
                "estimated_diameter_min_km": 0.4 if is_pha else 0.04,
                "estimated_diameter_max_km": 0.8 if is_pha else 0.09,
                "relative_velocity_kmph": 45000.0 if is_pha else 20000.0,
                "miss_distance_km": 2000000.0 if is_pha else 15000000.0,
                "orbiting_body": "Earth",
            }
        )
        y.append(is_pha)
    import pandas as pd

    df = pd.DataFrame(X_rows)
    pre = ColumnTransformer(
        [
            (
                "num",
                StandardScaler(),
                [
                    "absolute_magnitude_h",
                    "estimated_diameter_min_km",
                    "estimated_diameter_max_km",
                    "relative_velocity_kmph",
                    "miss_distance_km",
                ],
            ),
            ("cat", OneHotEncoder(handle_unknown="ignore"), ["orbiting_body"]),
        ]
    )
    clf = RandomForestClassifier(n_estimators=10, random_state=42)
    pipe = Pipeline([("preprocessor", pre), ("classifier", clf)]).fit(df, y)

    pred = AsteroidPredictor.__new__(AsteroidPredictor)
    pred.logger = MagicMock()
    pred.model_uri = "models:/test@champion"
    pred.run_id = "run_rf"
    pred.model_version = "18"
    pred.anomaly_detector = None
    pred.output_space = "probability"
    pred._inference_lock = threading.Lock()
    pred.model = MagicMock(_model_impl=MagicMock(sklearn_model=pipe))
    pred.explainer = shap.TreeExplainer(clf)

    res = pred.predict_and_explain(DUMMY_FEATURES)
    assert res.pha_probability is not None
    assert res.base_value is not None
    assert res.explanations is not None
    reconstructed = res.base_value + sum(item["shap_contribution"] for item in res.explanations)
    assert reconstructed == pytest.approx(res.pha_probability, abs=1e-5)
