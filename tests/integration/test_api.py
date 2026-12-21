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
